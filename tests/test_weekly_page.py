"""The page of the harbinger week command, and where the command writes it."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import pytest

from harbinger.cli import main
from harbinger.records import Agreement, SearchResult
from harbinger.rule_engine import Tag
from harbinger.sec import EdgarSearchError
from harbinger.signings import Amount, Name, Signing
from harbinger.weekly_page import START, last_full_week, page

MADE = date(2026, 12, 24)


class Page(HTMLParser):
    """What a reader sees: the text, the links, and which text stands inside which tag."""

    def __init__(self, html: str):
        super().__init__()
        self.tags: set[str] = set()
        self.links: list[str] = []
        self.inside: dict[str, list[str]] = {}
        self.open: list[str] = []
        self.feed(html)
        self.text = " ".join(" ".join(self.inside["body"]).split())

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        self.links += [value for name, value in attrs if name in ("href", "src")]
        if tag != "meta":  # the only one here without an end
            self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open.pop() == tag

    def handle_data(self, data):
        for tag in set(self.open):
            self.inside.setdefault(tag, []).append(data)


def signing(sentence: str, contract: str, *names: str, tags=("supply",), status="signed", amounts=()) -> Signing:
    start = 1000  # the sentence stands somewhere in a longer text
    found = tuple(Name(n, start + sentence.index(n), start + sentence.index(n) + len(n), None) for n in names)
    money = tuple(Amount(a, 5000, 5000 + len(a)) for a in amounts)
    return Signing(contract, tags, status, found, money, sentence, start, start + len(sentence))


SUPPLY = signing("On December 14, 2026, the Company entered into a Supply Agreement with Beta Wafers, Ltd.",
                 "Supply Agreement", "Beta Wafers, Ltd.", amounts=["$335 million", "RMB 173,000,000"])


def filing(number: int, *signings: Signing, pile="worth_reading", why="Signed: Supply Agreement", **more) -> Agreement:
    accession = f"0000000001-26-{number:06}"
    fields = {
        "schema_version": 2, "pile": pile, "why": why, "reason": "", "tags": (), "signings": signings, "rules": "",
        "accession": accession, "company": f"ACME {number} INC", "ticker": "ACME", "cik": "1", "form": "8-K",
        "filed_date": "2026-12-17", "url": f"https://www.sec.gov/{accession}-index.htm", "text_scope": "full_text",
        "items": ("1.01",), **more}
    return Agreement(**fields)


def result(*filings: Agreement, unread: int = 0) -> SearchResult:
    return SearchResult(
        schema_version=2, start_date="2026-12-14", end_date="2026-12-18", filings_found=len(filings), filings_read=len(filings),
        filings_unread=unread, noise=sum(f.pile == "noise" for f in filings), next_skip=None, agreements=filings)


def read(*filings: Agreement, **more) -> Page:
    return Page(page(result(*filings, **more), MADE))


# ---- the page ----

def test_a_reader_sees_who_signed_what_with_whom():
    seen = read(filing(1, SUPPLY))
    assert "ACME 1 INC with Beta Wafers, Ltd. Supply Agreement" in seen.text
    assert "First money amounts in the text about this contract: $335 million" in seen.text and "RMB 173,000,000" in seen.text
    assert "If a contract has several parties, some names can be missing." in seen.text
    assert "".join(seen.inside["blockquote"]) == SUPPLY.sentence
    assert seen.inside["mark"] == ["Beta Wafers, Ltd."]
    assert "ACME \u00b7 filed 17 December 2026" in seen.text
    assert "https://www.sec.gov/0000000001-26-000001-index.htm" in seen.links


def test_a_missing_name_is_said_and_not_guessed():
    seen = read(filing(1, signing("The Company entered into a Supply Agreement with Beta.", "Supply Agreement")))
    assert seen.text.count("other side: no name found") == 2  # in the short list and on the card
    assert "mark" not in seen.tags


def test_only_a_new_business_contract_has_its_other_side_on_a_card():
    loan = signing("The Company entered into a Credit Agreement with First Bank, N.A.", "Credit Agreement", "First Bank, N.A.",
                   tags=("debt",))
    old = signing("The Company previously entered into a License Agreement with Gamma LLC.", "License Agreement", "Gamma LLC",
                  tags=("license",), status="earlier")
    tags = (Tag("debt", "noise", "Credit Agreement", 0, 16), Tag("supply", "commercial", "Supply Agreement", 0, 16),
            Tag("license", "commercial", "License Agreement", 0, 17))
    seen = read(filing(1, loan, SUPPLY, old, tags=tags))
    assert "Also in this filing: a loan or notes (Credit Agreement); License Agreement ACME" in seen.text
    assert "First Bank" not in seen.text and "Gamma" not in seen.text


@pytest.mark.parametrize("status, note", [
    ("changed", "Supply Agreement (changed or renewed)"),
    ("letter_of_intent", "Supply Agreement (letter of intent or similar)"),
])
def test_a_contract_that_is_not_new_or_not_final_says_so(status, note):
    sentence = "The Company entered into a Supply Agreement with Beta Corp."
    seen = read(filing(1, signing(sentence, "Supply Agreement", "Beta Corp.", status=status)))
    assert seen.text.count(note) == 2


def test_a_name_behind_the_cut_of_a_long_sentence_is_not_marked():
    start = "The Company entered into a Supply Agreement with Beta Wafers, Ltd., " + "a maker of wafers, " * 20
    seen = read(filing(1, signing(start + "and Gamma LLC.", "Supply Agreement", "Beta Wafers, Ltd.", "Gamma LLC")))
    assert "".join(seen.inside["blockquote"]).endswith(" ...")
    assert seen.inside["mark"] == ["Beta Wafers, Ltd."]


def test_the_three_piles():
    seen = read(
        filing(1, SUPPLY),
        filing(2, pile="unsure", why="The text could not be read", ticker=None, form="8-K/A"),
        filing(3, pile="noise", why="Only a loan and a share sale"),
        filing(4, pile="noise", why="Only a property lease"),
        unread=1,
    )
    assert "4 filings found, 4 read (1 of them without a readable text). 1 worth reading, 1 unsure, 2 noise." in seen.text
    assert "ACME 2 INC filed 17 December 2026 \u00b7 an amended filing The text could not be read" in seen.text
    folded = " ".join(seen.inside["details"])
    assert "ACME 3 INC" in folded and "Only a loan and a share sale" in folded and "ACME 4 INC" in folded
    assert "ACME 1 INC" not in folded and "ACME 2 INC" not in folded


def test_the_folded_noise_says_if_a_contract_with_an_unknown_name_is_in_it():
    pledge = signing("The Company entered into a Pledge Agreement with Beta Corp.", "Pledge Agreement", "Beta Corp.", tags=())
    summary = "Loans, share sales, mergers and the like."
    assert read(filing(1, pile="noise")).inside["summary"] == [summary]
    assert read(filing(1, pile="noise"), filing(2, pledge, pile="noise")).inside["summary"] == [
        f"{summary} In 1 of these filings the company also signed a contract whose name the rules do not know."]


def test_an_unsure_filing_shows_its_other_contracts():
    framework = signing("The Company entered into a Framework Agreement with Beta Corp.", "Framework Agreement", "Beta Corp.", tags=())
    seen = read(filing(1, framework, pile="unsure", why="Names a contract", reason="commercial_tag"))
    assert ("Names a contract Also in this filing: signed, but the rules do not know the name: Framework Agreement with Beta Corp."
            in seen.text)


def test_every_filing_has_one_link_to_sec_and_the_page_loads_nothing():
    filings = [filing(1, SUPPLY, SUPPLY), filing(2, pile="unsure"), filing(3, pile="noise")]
    html = page(result(*filings), MADE)
    seen = Page(html)
    assert sorted(link for link in seen.links if not link.startswith("#")) == [f.url for f in filings]
    assert seen.tags.isdisjoint({"script", "img", "link", "iframe"})
    assert "default-src 'none'" in html


def test_the_short_list_leads_to_the_cards():
    html = page(result(filing(1, SUPPLY), filing(2, SUPPLY)), MADE)
    targets = [link[1:] for link in Page(html).links if link.startswith("#")]
    assert targets == ["0000000001-26-000001", "0000000001-26-000002"]
    assert all(f'id="{target}"' in html for target in targets)


def test_words_from_a_filing_cannot_change_the_page():
    bad = '<img src=x onerror="alert(1)">&amp;'
    contract = signing(f"The Company {bad} entered into a {bad} with {bad} Ltd. {bad}", bad, f"{bad} Ltd.", amounts=[bad])
    other = signing(bad, f"{bad} Loan", tags=("debt",))
    fields = {"company": bad, "ticker": bad, "why": bad, "url": f"https://www.sec.gov/{bad}"}
    filings = [filing(1, contract, other, **fields), *(filing(2, pile=pile, **fields) for pile in ("unsure", "noise"))]
    plain = [filing(1, SUPPLY, other), filing(2, pile="unsure"), filing(2, pile="noise")]
    seen = read(*filings)
    assert seen.tags == read(*plain).tags
    assert seen.inside["mark"] == [f"{bad} Ltd."]  # shown as it stands in the filing


def test_words_from_a_filing_cannot_turn_the_text_around():
    turned = signing("The Company signed a \u202eSupply Agreement\u2066 with Beta Corp.", "\u202eSupply Agreement", "Beta Corp.")
    html = page(result(filing(1, turned)), MADE)
    assert "Supply Agreement" in html and not {"\u202e", "\u2066"} & set(html)


def test_a_very_long_word_can_break():
    html = page(result(filing(1, SUPPLY)), MADE)  # else it pushes the page sideways on a phone
    assert "overflow-wrap: anywhere" in html and "nowrap" not in html


@pytest.mark.parametrize("made, over", [(date(2026, 12, 18), False), (date(2026, 12, 19), True)])
def test_the_page_says_if_its_days_are_not_over(made, over):
    assert ("These days are not over yet, so filings can still be added." in page(result(), made)) is not over


def test_a_week_without_filings():
    assert read().text.count("None in these days.") == 3


def test_the_page_says_what_it_does_not_cover():
    seen = read(filing(1, SUPPLY))
    assert "This list covers Item 1.01 only. Contracts that a company announced only in a press release are not here." in seen.text
    assert "Fixed rules made this list. No person has checked it. Open the filing before you rely on a line." in seen.text
    assert "Filed from 14 December 2026 to 18 December 2026." in seen.text
    assert "on 24 December 2026." in seen.text


@pytest.mark.parametrize("today, monday", [
    (date(2026, 12, 24), date(2026, 12, 14)),  # a Thursday
    (date(2026, 12, 25), date(2026, 12, 14)),  # a Friday is not over
    (date(2026, 12, 26), date(2026, 12, 21)),
    (date(2026, 12, 28), date(2026, 12, 21)),  # a Monday
])
def test_the_last_full_week(today, monday):
    assert last_full_week(today) == (monday, date.fromordinal(monday.toordinal() + 4))


# ---- harbinger week ----

@pytest.fixture
def searches(monkeypatch, tmp_path):
    """Runs the command in an empty folder, with one filing in place of the search. Returns what was asked for."""
    asked = []

    def find_agreements(start, end, **options):
        asked.append((start, end, options))
        return result(filing(1, SUPPLY))
    monkeypatch.setattr("harbinger.edgar_search.find_agreements", find_agreements)
    monkeypatch.chdir(tmp_path)
    return asked


def test_week_writes_the_page_of_the_last_full_week(searches, tmp_path, capsys):
    assert main(["week"]) == 0
    [(start, end, options)] = searches
    assert (start.weekday(), end.weekday(), (end - start).days) == (0, 4, 4)
    assert options == {"include_noise": True}
    path = tmp_path / f"new-contracts-{start}.html"
    out, err = capsys.readouterr()
    assert Path(out.strip()).samefile(path)
    assert "Beta Wafers, Ltd." in path.read_text(encoding="utf-8")
    assert "1 worth reading" in err


def test_week_with_the_real_search_and_the_real_rules(sec, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    sec.add_filing("0000000001-26-000001", "Item 1.01 The Company entered into a Supply Agreement with Beta Wafers, Ltd.")
    sec.add_filing("0000000001-26-000002", "Item 1.01 The Company entered into a Credit Agreement.")
    sec.add_filing("0000000001-26-000003", "")
    assert main(["week", "--from", "2026-08-03", "--to", "2026-08-07"]) == 0
    seen = Page((tmp_path / "new-contracts-2026-08-03.html").read_text(encoding="utf-8"))
    assert "NETLIST INC with Beta Wafers, Ltd. Supply Agreement" in seen.text
    assert "Only a loan or notes" in " ".join(seen.inside["details"])
    line = "3 filings found, 3 read (1 of them without a readable text). 1 worth reading, 1 unsure, 1 noise."
    err = capsys.readouterr().err
    assert line in seen.text and line in err and "not over yet" not in err


def test_the_last_full_week_goes_by_the_time_in_new_york(searches, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):  # Saturday morning in Asia, Friday evening in New York
            return datetime(2026, 12, 19, 9, tzinfo=timezone(timedelta(hours=8))).astimezone(tz)
    monkeypatch.setattr("harbinger.cli.datetime", Clock)
    assert main(["week"]) == 0
    assert searches[0][:2] == (date(2026, 12, 7), date(2026, 12, 11))


def test_week_says_if_the_days_are_not_over(searches, capsys):
    assert main(["week", "--from", "2026-12-01", "--to", "9999-12-31"]) == 0
    assert "These days are not over yet, so filings can still be added." in capsys.readouterr().err


def test_week_with_other_days_and_another_file(searches, tmp_path):
    assert main(["week", "--from", "2026-12-01", "--to", "2026-12-02", "--out", "page.html"]) == 0
    assert searches[0][:2] == (date(2026, 12, 1), date(2026, 12, 2))
    assert [path.name for path in tmp_path.iterdir()] == ["page.html"]


@pytest.mark.parametrize("notes", ["<!doctype html><title>My notes</title>", f"A page starts with:\n{START}"])
def test_week_replaces_its_own_page_but_no_other_file(searches, tmp_path, capsys, notes):
    path = tmp_path / "page.html"
    path.write_text(notes)
    assert main(["week", "--out", "page.html"]) == 2
    assert "was not made by harbinger week" in capsys.readouterr().err
    assert path.read_text() == notes
    assert searches == []  # it says so before it reads for minutes
    path.write_text(page(result(), MADE), encoding="utf-8")
    assert main(["week", "--out", "page.html"]) == 0
    assert "Beta Wafers, Ltd." in path.read_text(encoding="utf-8")


def test_week_does_not_replace_a_file_that_appears_while_it_reads(tmp_path, monkeypatch, searches):
    path = tmp_path / "page.html"

    def find_agreements(*days, **options):
        path.write_text("My notes")
        return result()
    monkeypatch.setattr("harbinger.edgar_search.find_agreements", find_agreements)
    assert main(["week", "--out", "page.html"]) == 2
    assert path.read_text() == "My notes"


@pytest.mark.parametrize("own_page", [False, True])
def test_week_refuses_a_place_without_permission_before_it_searches(searches, tmp_path, capsys, own_page):
    folder = tmp_path / "locked"
    folder.mkdir()
    if own_page:
        (folder / "page.html").write_text(page(result(), MADE), encoding="utf-8")
        (folder / "page.html").chmod(0o444)
    folder.chmod(0o555)
    if os.access(folder, os.W_OK):
        pytest.skip("this user can write everywhere")
    assert main(["week", "--out", "locked/page.html"]) == 2
    folder.chmod(0o755)  # so that pytest can clean up
    assert "cannot be written" in capsys.readouterr().err
    assert searches == []


@pytest.mark.parametrize("arguments, message", [
    (["--from", "2026-12-14"], "give both --from and --to"),
    (["--to", "2026-12-18"], "give both --from and --to"),
    (["--out", "missing/page.html"], "there is no folder missing"),
    (["--out", "."], "cannot be read"),
])
def test_week_refuses_before_it_searches(searches, capsys, arguments, message):
    assert main(["week", *arguments]) == 2
    out, err = capsys.readouterr()
    assert (out, searches) == ("", [])
    assert message in err


def test_week_writes_nothing_after_an_outage(searches, tmp_path, monkeypatch, capsys):
    def find_agreements(*days, **options):
        raise EdgarSearchError("SEC answered with HTTP 500")
    monkeypatch.setattr("harbinger.edgar_search.find_agreements", find_agreements)
    assert main(["week"]) == 1
    out, err = capsys.readouterr()
    assert (out, list(tmp_path.iterdir())) == ("", [])
    assert "FAILED, this is not an empty result" in err
