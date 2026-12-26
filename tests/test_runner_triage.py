"""What the runner stores for each filing, end to end against the offline EDGAR."""

from __future__ import annotations

import json
import sqlite3

import pytest

import run_weekly_scan
from conftest import Response, search_answer
from harbinger.edgar_search import read_filing

WEEK = "2026-W40"
HEADER = "Item 1.01 Entry into a Material Definitive Agreement. On September 29, 2026, "
SUPPLY_AND_LOAN = "0000000001-26-000001"
LOAN = "0000000001-26-000002"
UNREADABLE = "0000000001-26-000003"


def rows(db_path, sql):
    with sqlite3.connect(db_path) as conn:
        return conn.execute(sql).fetchall()


def test_tags_and_text_are_stored_with_the_decision(edgar, scan):
    edgar.add_filing(SUPPLY_AND_LOAN, HEADER + "the Company entered into a Supply Agreement. Its Credit Agreement is unchanged.")
    edgar.add_filing(LOAN, HEADER + "the Company entered into a Credit Agreement with a bank.")
    code, db_path = scan("--week", WEEK)

    assert code == 0
    assert rows(db_path, "SELECT accession_number, is_candidate, rejection_label, cap_resolved FROM triage_decisions "
                         "ORDER BY 1") == [(SUPPLY_AND_LOAN, 1, None, None), (LOAN, 0, "noise_only", None)]
    tags = rows(db_path, "SELECT accession_number, tag, tag_group, phrase, "
                         "substr(body_text, start_char + 1, end_char - start_char) "
                         "FROM agreement_tags JOIN raw_hits USING (accession_number) ORDER BY 1, 2")
    assert tags == [
        (SUPPLY_AND_LOAN, "debt", "noise", "Credit Agreement", "Credit Agreement"),
        (SUPPLY_AND_LOAN, "supply", "commercial", "Supply Agreement", "Supply Agreement"),
        (LOAN, "debt", "noise", "Credit Agreement", "Credit Agreement"),
    ]


def test_both_commands_read_the_same_text(edgar, scan, sec):
    html = (HEADER + "the Company amended its <b>C</b>redit Agreement and entered into a Supply</p>"
            "<p style='text-align:center'>2</p><hr style='page-break-after:always'><p>Agreement with R&amp;D Corp.</p>"
            "<table><tr><td>10.1</td><td>Agreement&nbsp;of Acme</td></tr></table><p>")
    edgar.add_filing(SUPPLY_AND_LOAN, html)
    sec.add_filing(SUPPLY_AND_LOAN, html)
    record, text = read_filing(SUPPLY_AND_LOAN)
    _, db_path = scan("--week", WEEK)
    assert rows(db_path, "SELECT body_text, is_candidate FROM raw_hits JOIN triage_decisions USING (accession_number)") == [
        (text, 1)]
    assert rows(db_path, "SELECT tag, phrase, start_char, end_char FROM agreement_tags ORDER BY start_char") == [
        (t.tag, t.phrase, t.start, t.end) for t in record.tags]
    assert [t.phrase for t in record.tags] == ["Credit Agreement", "Supply\n2\nAgreement"]


def test_a_filing_that_cannot_be_read_is_surfaced(edgar, scan, monkeypatch):
    edgar.add_filing(UNREADABLE, "")
    get = edgar.get
    monkeypatch.setattr(edgar, "get", lambda url, **kw: Response(503) if "/data/" in url else get(url, **kw))
    code, db_path = scan("--week", WEEK)
    assert code == 0
    assert rows(db_path, "SELECT is_candidate, triage_evidence FROM triage_decisions") == [
        (1, "body_unavailable: index: index fetch failed")]
    assert rows(db_path, "SELECT scan_status FROM weekly_scans") == [("partial",)]


def test_market_cap_limit_is_applied_only_on_request(edgar, scan, monkeypatch):
    edgar.add_filing(SUPPLY_AND_LOAN, HEADER + "the Company entered into a Supply Agreement.")
    monkeypatch.setattr(run_weekly_scan, "get_market_cap_mm", lambda *args, **kwargs: 6_000.0)
    _, db_path = scan("--week", WEEK, "--max-market-cap-mm", "5000")
    assert rows(db_path, "SELECT is_candidate, rejection_label, cap_resolved FROM triage_decisions") == [
        (0, "over_market_cap", 1)]
    assert rows(db_path, "SELECT triaged_count, cap_match_count FROM weekly_scans") == [(1, 0)]


@pytest.mark.parametrize("args, decision", [
    ((), (1, None, None)),
    (("--max-market-cap-mm", "7000"), (1, None, 1)),
    (("--max-market-cap-mm", "5000"), (0, "over_market_cap", 1)),
])
def test_a_filing_held_back_by_the_limit_is_decided_again(edgar, scan, monkeypatch, args, decision):
    edgar.add_filing(SUPPLY_AND_LOAN, HEADER + "the Company entered into a Supply Agreement.")
    edgar.add_filing(LOAN, HEADER + "the Company entered into a Credit Agreement with a bank.")
    monkeypatch.setattr(run_weekly_scan, "get_market_cap_mm", lambda *args, **kwargs: 6_000.0)
    scan("--week", WEEK, "--max-market-cap-mm", "5000")
    edgar.documents = lambda url: Response(503)  # the stored text is enough
    _, db_path = scan("--week", WEEK, "--allow-rescan", *args)
    assert rows(db_path, "SELECT is_candidate, rejection_label, cap_resolved FROM triage_decisions ORDER BY accession_number") == [
        decision, (0, "noise_only", None)]
    assert rows(db_path, "SELECT scan_status, candidate_count FROM weekly_scans") == [("success", decision[0])]
    assert rows(db_path, "SELECT accession_number, tag FROM agreement_tags ORDER BY 1") == [
        (SUPPLY_AND_LOAN, "supply"), (LOAN, "debt")]


def test_a_persons_decision_on_a_filing_held_back_by_the_limit_stays(edgar, scan, monkeypatch):
    edgar.add_filing(SUPPLY_AND_LOAN, HEADER + "the Company entered into a Supply Agreement.")
    monkeypatch.setattr(run_weekly_scan, "get_market_cap_mm", lambda *args, **kwargs: 6_000.0)
    _, db_path = scan("--week", WEEK, "--max-market-cap-mm", "5000")
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE triage_decisions SET is_candidate = 0, manual_override = 1, triage_method = 'manual'")
    before = rows(db_path, "SELECT * FROM raw_hits JOIN triage_decisions USING (accession_number)")
    scan("--week", WEEK, "--allow-rescan")
    assert rows(db_path, "SELECT * FROM raw_hits JOIN triage_decisions USING (accession_number)") == before


@pytest.mark.parametrize("held_back", [True, False])
@pytest.mark.parametrize("names", [["Test Filer Inc.  (CIK 0000000001)"], []])
def test_a_stored_filing_is_decided_again_when_edgar_no_longer_gives_a_ticker(edgar, scan, monkeypatch, held_back, names):
    edgar.add_filing(SUPPLY_AND_LOAN, HEADER + "the Company entered into a Supply Agreement.")
    monkeypatch.setattr(run_weekly_scan, "get_market_cap_mm", lambda *args, **kwargs: 6_000.0)
    if held_back:
        scan("--week", WEEK, "--max-market-cap-mm", "5000")
    else:
        edgar.documents = lambda url: Response(503)
        scan("--week", WEEK)
    edgar.documents = edgar.normal_document
    edgar.filings[SUPPLY_AND_LOAN][0]["display_names"] = names
    _, db_path = scan("--week", WEEK, "--allow-rescan")
    assert rows(db_path, "SELECT ticker, company_name, cik, is_candidate, rejection_label, body_text IS NULL "
                         "FROM raw_hits JOIN triage_decisions USING (accession_number)") == [
        ("TEST", "Test Filer Inc.", "0000000001", 1, None, 0)]
    assert rows(db_path, "SELECT scan_status, (SELECT COUNT(*) FROM meta_unparseable_hits) FROM weekly_scans") == [("success", 0)]


@pytest.mark.parametrize("number", ["1.\u200b01", "1\u200b.01", "\u200b1.01"])
def test_a_zero_width_space_in_the_item_number_changes_nothing(edgar, scan, number):
    edgar.add_filing(SUPPLY_AND_LOAN, f"Item {number} The Company entered into a Supply Agreement for wafers with Example Digital.")
    _, db_path = scan("--week", WEEK)
    assert rows(db_path, "SELECT body_excerpt, scan_status FROM raw_hits, weekly_scans") == [
        ("The Company entered into a Supply Agreement for wafers with Example Digital.", "success")]


def test_companies_that_file_together_need_one_ticker_between_them(edgar, scan):
    edgar.add_filing(SUPPLY_AND_LOAN, HEADER + "the Company entered into a Supply Agreement.", ciks=["0000000777", "0000000001"],
                     display_names=["Example Sub LLC  (CIK 0000000777)", "Test Filer Inc.  (TEST)  (CIK 0000000001)"],
                     sics=["", "3674"])
    _, db_path = scan("--week", WEEK)
    assert rows(db_path, "SELECT ticker, company_name, cik, sic_code, is_candidate, scan_status FROM raw_hits "
                         "JOIN triage_decisions USING (accession_number), weekly_scans") == [
        ("TEST", "Test Filer Inc.", "0000000001", "3674", 1, "success")]


@pytest.mark.parametrize("fields, form", [
    ({"form": "8-K/A", "file_type": "EX-10.1", "root_forms": ["8-K"]}, "8-K/A"),
    ({"form": None, "file_type": "EX-10.1", "root_forms": ["8-K"]}, "8-K"),
])
@pytest.mark.parametrize("ticker, table", [("  (TEST)", "raw_hits"), ("", "meta_unparseable_hits")])
def test_the_form_is_that_of_the_filing_and_not_of_the_document_that_matched(edgar, scan, fields, form, ticker, table):
    edgar.add_filing(LOAN, HEADER, display_names=[f"Test Filer Inc.{ticker}  (CIK 0000000001)"], **fields)
    _, db_path = scan("--week", WEEK)
    assert rows(db_path, f"SELECT filing_type FROM {table}") == [(form,)]


def test_the_whole_text_is_tagged_and_not_only_its_opening(edgar, scan):
    edgar.add_filing(SUPPLY_AND_LOAN, HEADER + "the Company entered into a Credit Agreement. " + "More words. " * 200
                     + "It also signed a Supply Agreement.")
    _, db_path = scan("--week", WEEK)
    assert rows(db_path, "SELECT is_candidate, LENGTH(body_excerpt) < 310, LENGTH(body_text) > 2400 "
                         "FROM raw_hits JOIN triage_decisions USING (accession_number)") == [(1, 1, 1)]


@pytest.mark.parametrize("items", [None, [], ["Item 1.01"], "2.02"])
def test_a_hit_without_a_usable_item_list_is_read(edgar, scan, items):
    edgar.add_filing(SUPPLY_AND_LOAN, HEADER + "the Company entered into a Supply Agreement.", items=items or ())
    edgar.filings[SUPPLY_AND_LOAN][0]["items"] = items
    _, db_path = scan("--week", WEEK)
    assert rows(db_path, "SELECT items, is_candidate FROM raw_hits JOIN triage_decisions USING (accession_number)") == [
        (json.dumps(items or []), 1)]


def test_a_hit_that_lists_other_items_is_left_out(edgar, scan):
    edgar.add_filing(LOAN, HEADER + "This text only mentions the item.", items=("8.01",))
    _, db_path = scan("--week", WEEK)
    assert rows(db_path, "SELECT COUNT(*) FROM raw_hits") == [(0,)]


@pytest.mark.parametrize("sics", [None, [], [None]])
def test_the_summary_counts_filings_without_an_industry_code(edgar, scan, sics, capsys):
    edgar.add_filing(LOAN, HEADER, sics=sics)
    edgar.add_filing(UNREADABLE, HEADER, sics=["9999"])
    _, db_path = scan("--week", WEEK)
    out = capsys.readouterr().out
    assert "no SIC code:     1 (" in out
    assert f"no industry code (SIC) for 1 filings. They are left out: {LOAN}\n" in out
    assert rows(db_path, "SELECT scan_status, (SELECT COUNT(*) FROM raw_hits) FROM weekly_scans") == [("success", 0)]


@pytest.mark.parametrize("sics", [[3674], "3674", ["9999", "3674 "]])
def test_an_industry_code_can_have_another_form(edgar, scan, sics):
    edgar.add_filing(LOAN, HEADER, sics=sics)
    _, db_path = scan("--week", WEEK)
    assert rows(db_path, "SELECT COUNT(*) FROM raw_hits") == [(1,)]


@pytest.mark.parametrize("sics", ["0700", "700", 700])
@pytest.mark.parametrize("watched", ["0700", "700"])
def test_an_industry_code_that_starts_with_zero_is_found(edgar, scan, sics, watched):
    edgar.add_filing(LOAN, HEADER, sics=[sics])
    _, db_path = scan("--week", WEEK, "--sic", watched)
    assert rows(db_path, "SELECT sic_code FROM raw_hits") == [("0700",)]


def test_the_industry_codes_of_all_hits_of_a_filing_count(edgar, scan):
    edgar.add_filing(LOAN, HEADER, sics=["3674"])
    source = edgar.filings[LOAN][0]
    edgar.search = lambda params: search_answer(3, [
        {"_id": f"{LOAN}:{n}", "_source": {**source, "sics": sics}} for n, sics in enumerate(([], ["9999"], ["3674"]))])
    _, db_path = scan("--week", WEEK)
    assert rows(db_path, "SELECT accession_number, sic_code FROM raw_hits") == [(LOAN, "9999")]


def test_press_releases_are_fetched_only_for_surfaced_filings(edgar, scan):
    edgar.add_filing(LOAN, HEADER + "the Company entered into a Credit Agreement with a bank.")
    scan("--week", WEEK)
    assert len(edgar.document_urls) == 2, "the index and the 8-K"
    edgar.add_filing(SUPPLY_AND_LOAN, HEADER + "the Company entered into a Supply Agreement.")
    scan("--week", WEEK, "--allow-rescan")
    assert len(edgar.document_urls) == 5, "the index, the 8-K, and the index again for press releases"
