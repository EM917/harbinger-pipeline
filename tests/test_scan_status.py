"""The status of a week: a gap is never hidden."""

from __future__ import annotations

import sqlite3

import pytest

import run_weekly_scan
from harbinger.cli import main as harbinger

WEEK = "2026-W40"  # Monday 2026-09-28 to Sunday 2026-10-04
HEADER = "Item 1.01 Entry into a Material Definitive Agreement. The Company entered into a "
FIRST, SECOND, THIRD = (f"0000000001-26-00000{n}" for n in (1, 2, 3))


def rows(db_path, sql):
    with sqlite3.connect(db_path) as conn:
        return conn.execute(sql).fetchall()


def status(db_path):
    return rows(db_path, "SELECT scan_status FROM weekly_scans WHERE scan_week = '2026-W40'")[0][0]


def folder(accession):
    return accession.replace("-", "")


@pytest.fixture
def three_filings(edgar):
    for accession in (FIRST, SECOND, THIRD):
        edgar.add_filing(accession, HEADER + "Supply Agreement.")
    return edgar


# ---- a scan that is interrupted ----

def test_a_scan_that_is_going_on_is_stored_as_failed(three_filings, scan, tmp_path):
    """This is also what a power cut leaves behind."""
    seen = []

    def look_at_the_database(params):
        seen.append((status(tmp_path / "scan.db"), rows(tmp_path / "scan.db", "SELECT run_status, error FROM scan_runs")))
        return three_filings.normal_search(params)

    three_filings.search = look_at_the_database
    _, db_path = scan("--week", WEEK)
    assert seen == [("failed", [("failed", "did not finish")])]
    assert status(db_path) == "success"
    assert rows(db_path, "SELECT run_status, raw_count, error FROM scan_runs") == [("success", 3, None)]


def test_ctrl_c_leaves_a_failed_week_that_can_be_completed(three_filings, scan, capsys):
    def interrupted(url):
        if folder(SECOND) in url:
            raise KeyboardInterrupt
        return three_filings.normal_document(url)

    three_filings.documents = interrupted
    code, db_path = scan("--week", WEEK)
    assert code == 130
    err = capsys.readouterr().err
    assert err.startswith("STOPPED") and err.count("\n") == 1
    assert status(db_path) == "failed"
    assert rows(db_path, "SELECT accession_number FROM raw_hits") == [(FIRST,)]
    assert harbinger(["export", str(db_path)]) == 0
    assert "2026-W40 (failed)" in capsys.readouterr().err

    three_filings.documents = three_filings.normal_document
    code, _ = scan("--week", WEEK)
    assert code == 0
    assert status(db_path) == "success"
    assert rows(db_path, "SELECT COUNT(*) FROM raw_hits") == [(3,)]


def test_an_interrupted_rescan_does_not_keep_the_old_success(three_filings, scan):
    _, db_path = scan("--week", WEEK)
    assert status(db_path) == "success"

    def interrupted(params):
        raise KeyboardInterrupt

    three_filings.search = interrupted
    assert scan("--week", WEEK, "--allow-rescan")[0] == 130
    assert status(db_path) == "failed"


def test_an_unexpected_error_is_stored_and_no_filing_is_stored_by_half(three_filings, scan, capsys, monkeypatch):
    monkeypatch.setattr(run_weekly_scan, "TRIAGE_METHOD", object())  # SQLite refuses it, after the row in raw_hits
    code, db_path = scan("--week", WEEK)
    assert code == 1
    assert "FAILED" in capsys.readouterr().err
    assert status(db_path) == "failed"
    [(error, raw_count)] = rows(db_path, "SELECT error, raw_count FROM scan_runs")
    assert "Error: " in error and raw_count is None
    assert rows(db_path, "SELECT COUNT(*) FROM raw_hits") == [(0,)]
