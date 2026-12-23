"""What the runner stores for each filing, end to end against the offline EDGAR."""

from __future__ import annotations

import sqlite3

import run_weekly_scan
from conftest import Response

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
