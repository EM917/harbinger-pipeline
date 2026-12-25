"""The pile of a filing, the reason that people read, and the order of the list."""

from __future__ import annotations

from dataclasses import replace

import pytest

from harbinger.piles import KINDS, choose_pile, contract_name, main_signings, other_names, place, quote
from harbinger.records import agreement
from harbinger.rule_engine import COMMERCIAL_TAGS, NOISE_TAGS, Tag
from harbinger.signings import Name, Signing


def named(**phrases: str) -> list[Tag]:
    """The tags of a filing: named(supply="Supply Agreement")."""
    return [Tag(tag, "commercial" if tag in COMMERCIAL_TAGS else "noise", phrase, 0, len(phrase))
            for tag, phrase in phrases.items()]


def signed(contract: str, *tags: str, status: str = "signed") -> Signing:
    return Signing(contract, tags, status, names=(), amounts=(), sentence="", start=0, end=0)


SUPPLY = named(supply="Supply Agreement")
LOAN = named(debt="Credit Agreement")


@pytest.mark.parametrize("signings, why", [
    ([signed("Supply Agreement", "supply")], "Signed: Supply Agreement"),
    ([signed("Credit Agreement", "debt"), signed("Supply Agreement", "supply")], "Signed: Supply Agreement"),
    ([signed("Amendment No. 2 to the Supply Agreement", "supply", status="changed")],
     "Changed or renewed: Amendment No. 2 to the Supply Agreement"),
    ([signed("term sheet for a Supply Agreement", "supply", status="letter_of_intent")],
     "Letter of intent or similar: term sheet for a Supply Agreement"),
    ([signed("Supply Agreement", "supply", status="changed"), signed("License Agreement", "license"),
      signed("License Agreement", "license"), signed("Supply Agreement", "supply", status="earlier")],
     "Signed: License Agreement. Changed or renewed: Supply Agreement"),
])
def test_a_new_business_contract_is_worth_reading_next_to_anything(signings, why):
    assert choose_pile("commercial_tag", SUPPLY + LOAN, signings) == ("worth_reading", why)


@pytest.mark.parametrize("signings", [
    [], [signed("Supply Agreement", "supply", status="earlier")], [signed("Credit Agreement", "debt")],
    [signed("Pledge Agreement")],
])
def test_a_business_contract_that_nobody_signs_now_is_unsure(signings):
    assert choose_pile("commercial_tag", SUPPLY + LOAN, signings) == (
        "unsure", "Names a contract, but the rules found no sentence under Item 1.01 that says the company signed it now: "
                  "Supply Agreement")


@pytest.mark.parametrize("signings, why", [
    ([signed("Co-Promotion Agreement")], "Signed a contract, but the rules do not know its name: Co-Promotion Agreement"),
    ([signed("letter of intent", status="letter_of_intent")], "Letter of intent or similar: letter of intent"),
    ([signed("Co-Promotion Agreement", status="earlier")], "No contract name that the rules know"),
    ([], "No contract name that the rules know"),
])
def test_a_filing_without_a_known_name_is_unsure(signings, why):
    assert choose_pile("no_tag", (), signings) == ("unsure", why)


@pytest.mark.parametrize("phrases, why", [
    ({"debt": "Credit Agreement"}, "Only a loan or notes"),
    ({"debt": "Credit Agreement", "equity_financing": "Underwriting Agreement"}, "Only a loan or notes and a share sale"),
    ({"debt": "Credit Agreement", "lease": "Office Lease", "employment": "Employment Agreement"},
     "Only a loan or notes, a property lease and employment"),
])
def test_noise_says_what_it_is(phrases, why):
    assert choose_pile("noise_only", named(**phrases), [signed("Credit Agreement", "debt")]) == ("noise", why)


def test_an_unknown_name_next_to_a_loan_is_noise_and_named_in_the_reason():
    assert choose_pile("noise_only", LOAN, [signed("Credit Agreement", "debt"), signed("Pledge Agreement")]) == (
        "noise", "Only a loan or notes. Also signed, but the rules do not know the name: Pledge Agreement")


def test_every_noise_tag_has_a_word_that_a_reader_knows():
    assert set(KINDS) == set(NOISE_TAGS)


def test_the_name_of_a_contract_has_no_brackets_and_is_short():
    assert contract_name('Amendment (the "Amendment") to the\nSupply Agreement') == "Amendment to the Supply Agreement"
    assert len(contract_name("deal about " + "many things and " * 100 + "a Supply Agreement")) <= 150


# ---- one filing ----

def filing(text: str | None, items=("1.01",)):
    return agreement(text, "full_text", "1", "0000000001-26-000001", company="Example Chips, Inc.", ticker=None,
                     form="8-K", filed_date="2026-08-05", items=items)


NOTHING = "Item 1.01 The Company opened a new office."
MENTIONED = "Item 1.01 The Company opened a new office. Its Supply Agreement is unchanged."
SIGNED = "Item 1.01 The Company entered into a Supply Agreement with Sample Wafers, Inc."
CHANGED = "Item 1.01 The Company entered into an amendment to the Supply Agreement."
BORROWED = "Item 1.01 The Company entered into a Credit Agreement with Sample Bank, N.A."
NOISE_ITEMS = ("1.01", "2.01", "2.03", "3.02", "3.03", "5.01")


def test_the_order_of_the_list():
    expected = [
        filing(SIGNED, items=NOISE_ITEMS), filing(CHANGED), filing(MENTIONED, items=NOISE_ITEMS), filing(NOTHING, items=()),
        filing(None, items=("1.01", "2.03")), filing(BORROWED),
    ]
    assert [r.pile for r in expected] == ["worth_reading"] * 2 + ["unsure"] * 3 + ["noise"]
    assert sorted(reversed(expected), key=place) == expected


@pytest.mark.parametrize("text", [SIGNED, MENTIONED, NOTHING, BORROWED])
def test_item_codes_do_not_choose_the_pile(text):
    assert filing(text, items=NOISE_ITEMS).pile == filing(text).pile


def test_a_filing_without_a_text_is_unsure():
    for text in (None, " \n"):
        record = filing(text)
        assert (record.pile, record.why, record.reason, record.text_scope) == (
            "unsure", "The text could not be read", "text_unavailable", "none")


@pytest.mark.parametrize("text, contracts", [
    (f"{SIGNED} The Company entered into a Credit Agreement.", ["Supply Agreement"]),
    ("Item 1.01 The Company entered into a Co-Promotion Agreement.", ["Co-Promotion Agreement"]),
    (f"{MENTIONED} The Company entered into a Pledge Agreement.", []),
    (f"{BORROWED} The Company entered into a Pledge Agreement.", []),
])
def test_only_the_contracts_that_explain_the_pile_are_shown(text, contracts):
    assert [contract_name(s.contract) for s in main_signings(filing(text))] == contracts


def test_an_old_business_contract_is_shown_if_there_is_no_new_one():
    old = signed("Supply Agreement", "supply", status="earlier")
    assert main_signings(replace(filing(MENTIONED), signings=(old, signed("Pledge Agreement")))) == [old]


@pytest.mark.parametrize("text, names", [
    (f"{SIGNED} It has a Credit Agreement and an Office Lease.", "a loan or notes (Credit Agreement); a property lease (Office Lease)"),
    (f"{SIGNED} Its License Agreement is unchanged.", "License Agreement"),
    (f"{MENTIONED} It has a Credit Agreement.", "a loan or notes (Credit Agreement)"),  # the reason has the Supply Agreement
    (BORROWED, "a loan or notes (Credit Agreement)"),
    (f"{MENTIONED} The Company entered into a Framework Agreement with Sample Air, Inc.",
     "signed, but the rules do not know the name: Framework Agreement with Sample Air, Inc."),
    (f"{SIGNED} The Company signed a Framework Agreement and a Pledge Agreement. It has a Credit Agreement.",
     "a loan or notes (Credit Agreement); signed, but the rules do not know the name: Framework Agreement and a Pledge Agreement"),
    ("Item 1.01 The Company entered into a Framework Agreement with Sample Air, Inc.", ""),  # the reason has it
])
def test_the_other_names_in_a_filing(text, names):
    assert other_names(filing(text)) == names


def test_a_long_sentence_is_cut_at_a_word_but_not_in_front_of_the_name():
    def quoted(sentence: str, name: str) -> str:
        start = 1000 + sentence.index(name)  # the sentence stands somewhere in a longer text
        return quote(replace(signed("Supply Agreement"), sentence=sentence, start=1000,
                             names=(Name(name, start, start + len(name), None),)))
    assert quoted("The Company signed with Beta Ltd. today.", "Beta Ltd.") == "The Company signed with Beta Ltd. today."
    long = quoted("The Company signed with Beta Ltd. " + "something " * 100, "Beta Ltd.")
    assert 300 <= len(long) < 320 and long.endswith(" something ...")
    late = "The Company, " + "a maker of wafers, " * 20 + "signed with Beta Ltd."
    assert quoted(late + " and others today.", "Beta Ltd.") == late + " ..."
