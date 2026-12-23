"""The tagger: several agreement types per filing, each with its phrase and position."""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path

import pytest

from harbinger.rule_engine import COMMERCIAL_TAGS, NOISE_TAGS, find_tags, triage

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
SUPPLY_DEAL = "Item 1.01 Entry into a Material Definitive Agreement. The Company entered into a Supply Agreement with a customer."


def phrases(text: str) -> dict[str, str]:
    return {t.tag: t.phrase for t in find_tags(text)}


def committed_log() -> sqlite3.Connection:
    return sqlite3.connect(f"{(ROOT / 'data' / 'funnel_log.db').as_uri()}?mode=ro", uri=True)


# ---- several agreements in one filing ----

def test_license_supply_and_share_sale_in_one_filing():
    # The shape of Netlist's 8-K about Samsung (0001104659-26-090641), which the old
    # rules dropped as "financing". SEC refused an anonymous download, so the text is
    # synthetic and says so.
    text = (FIXTURES / "synthetic" / "three_agreements_in_one_filing.txt").read_text(encoding="utf-8")
    result = triage(text)
    assert {t.tag: t.phrase for t in result.tags} == {
        "license": "Patent Cross License Agreement",
        "supply": "Supply Agreement",
        "equity_financing": "Securities Purchase Agreement",
    }
    assert (result.surfaced, result.reason) == (True, "commercial_tag")


def test_the_real_netlist_excerpt_is_surfaced_now():
    with committed_log() as conn:
        excerpt, old_label = conn.execute(
            "SELECT body_excerpt, rejection_label FROM raw_hits JOIN triage_decisions USING (accession_number) "
            "WHERE accession_number = '0001104659-26-090641'"
        ).fetchone()
    assert old_label == "financing_marker"
    assert phrases(excerpt) == {"license": "Patent Cross License Agreement"}
    assert triage(excerpt).surfaced


@pytest.mark.parametrize("path", sorted(FIXTURES.rglob("*.txt")), ids=lambda p: p.stem)
def test_every_tag_points_at_its_exact_phrase(path):
    text = path.read_text(encoding="utf-8")
    tags = find_tags(text)
    assert tags
    assert all(text[t.start:t.end] == t.phrase for t in tags)
    assert list(tags) == sorted(tags, key=lambda t: t.start)


# ---- the decision ----

@pytest.mark.parametrize("mention", [
    "The Company's existing Credit Agreement, dated May 1, 2024, remains in effect.",
    "The Company is also party to a promissory note and an Office Lease.",
    "The Company may sell shares in a private placement.",
])
def test_a_side_mention_does_not_hide_a_supply_agreement(mention):
    result = triage(f"{SUPPLY_DEAL} {mention}")
    assert result.surfaced
    assert {t.group for t in result.tags} == {"commercial", "noise"}


def test_noise_alone_is_held_back():
    result = triage("On June 1, 2026, the Company entered into a Credit Agreement with a bank.")
    assert (result.surfaced, result.reason) == (False, "noise_only")


def test_an_unknown_agreement_goes_to_a_person():
    result = triage("On May 26, 2026, the Company entered into a Cooperation Agreement with a shareholder.")
    assert (result.surfaced, result.reason, result.tags) == (True, "no_tag", ())


def test_market_cap_is_ignored_unless_a_limit_is_given():
    assert triage(SUPPLY_DEAL, market_cap_mm=900_000).surfaced
    assert triage(SUPPLY_DEAL, market_cap_mm=900_000).cap_resolved is None


@pytest.mark.parametrize("cap, surfaced, reason, resolved", [
    (4_999, True, "commercial_tag", True),
    (5_000, False, "over_market_cap", True),
    (None, True, "commercial_tag", False),
])
def test_market_cap_limit(cap, surfaced, reason, resolved):
    result = triage(SUPPLY_DEAL, market_cap_mm=cap, max_market_cap_mm=5_000)
    assert (result.surfaced, result.reason, result.cap_resolved) == (surfaced, reason, resolved)


# ---- wording ----

@pytest.mark.parametrize("text, tag, phrase", [
    ("a long-term supply agreement", "supply", "supply agreement"),
    ("a Master Supplier Agreement", "supply", "Supplier Agreement"),
    ("a Capacity Reservation Agreement", "supply", "Capacity Reservation Agreement"),
    ("a Technology Exchange and Crosslicense Agreement", "license", "Crosslicense Agreement"),
    ("a five-year cross-license", "license", "cross-license"),
    ("a License and Release Agreement", "license", "License and Release Agreement"),
    ("two Distributorship Agreements", "distribution", "Distributorship Agreements"),
    ("a Master Strategic Agreement", "collaboration", "Strategic Agreement"),
    ("a supply and distribution agreement", "supply", "supply and distribution agreement"),
    ("the Purchasing Agreement with a hospital group", "customer_services", "Purchasing Agreement"),
    ("a Product Sales Agreement", "customer_services", "Product Sales Agreement"),
    ("an agreement and statement of work", "customer_services", "statement of work"),
    ("a Manufacturing and Supply Agreement", "manufacturing", "Manufacturing and Supply Agreement"),
    ("a Material Definitive AgreementSupply Agreement", "supply", "Supply Agreement"),
    ("a Second Amendment to Credit Agreement", "debt", "Credit Agreement"),
    ("a Common Stock Purchase Agreement", "equity_financing", "Common Stock Purchase Agreement"),
    ("a Stock Purchase Agreement", "merger_acquisition", "Stock Purchase Agreement"),
    ("the Third Amendment to Lease", "lease", "Amendment to Lease"),
    ("an employment agreement", "employment", "employment agreement"),
    ("a warrant inducement offer letter", "warrant_exchange", "warrant inducement"),
    ("the Sponsor Letter Agreement", "spac", "Sponsor Letter Agreement"),
])
def test_wording(text, tag, phrase):
    assert phrases(text).get(tag) == phrase


@pytest.mark.parametrize("text, tags", [
    # A share sale program, not a distribution deal, also under its short name.
    ("an Equity Distribution Agreement (the “Distribution Agreement”). The Distribution Agreement ends in 2027.",
     {"equity_financing"}),
    ("a Sales Agreement for shares under its Registration Statement on Form S-3", {"equity_financing"}),
    ("a transition services agreement after closing the Merger Agreement", {"merger_acquisition"}),
    ("a License and Release Agreement", {"license"}),  # not a lease
    ("a Share Exchange Agreement (the “Exchange Agreement”)", {"merger_acquisition"}),
    ("an Equity Line of Credit Agreement", {"equity_financing"}),
    ("a warrant inducement offer letter", {"warrant_exchange"}),  # not employment
    ("capital needed to perform customer contracts", set()),
    ("the Company purchased a Distribution Agreement and an Equity Distribution Agreement",
     {"distribution", "equity_financing"}),
])
def test_lookalikes(text, tags):
    assert set(phrases(text)) == tags


# ---- time ----

@pytest.mark.parametrize("start, repeated", [
    ("Supply", " "), ("Supply", ","), ("Supply, ", "and "), ("Supply, ", "Aa Bb "), ("Supply, ", "A&"),
    ("", "Equity Distribution Agreement (the “Distribution Agreement” "), ("the", " "), ("", "“"),
    ("", "exchange agreement "), ("purchase and sale agreement all", "-"), ("purchase and sale agreement all ", "a"),
])
def test_a_long_run_of_the_same_words_takes_no_longer_than_other_text(start, repeated):
    # Each takes well under a second. A pattern that tries every split of the run would take minutes.
    began = time.perf_counter()
    find_tags(start + repeated * (100_000 // len(repeated)))
    assert time.perf_counter() - began < 20


# ---- RULES.md ----

RULES = (ROOT / "RULES.md").read_text(encoding="utf-8")
LISTED = [(tag, wording) for tag, wordings in re.findall(r"^\| `(\w+)` \| (.+?) \| [A-Z]+ `", RULES, re.MULTILINE)
          for wording in wordings.split(", ")]


def test_rules_md_lists_every_tag():
    assert {tag for tag, _ in LISTED} == {*COMMERCIAL_TAGS, *NOISE_TAGS}


@pytest.mark.parametrize("tag, wording", LISTED)
def test_every_wording_in_rules_md_gets_its_tag(tag, wording):
    assert phrases(f"The Company signed the {wording}.")[tag].lower() == wording.lower()


def test_rules_md_says_which_wordings_were_not_seen_in_a_filing():
    def flat(text):
        return re.sub(r"[\s\-\u2010-\u2015]+", " ", text).lower()

    with committed_log() as conn:
        texts = [flat(text) for (text,) in conn.execute("SELECT body_excerpt FROM raw_hits WHERE body_excerpt != ''")]
    texts += [flat(p.read_text(encoding="utf-8")) for p in (FIXTURES / "week1_bodies").glob("*.txt")]
    unseen = [flat(wording) for _, wording in LISTED if not any(flat(wording) in text for text in texts)]
    [listed] = re.findall(r"tried on made-up sentences:\n(.+?)\.\n", RULES, re.DOTALL)
    assert flat(listed).split(", ") == unseen
