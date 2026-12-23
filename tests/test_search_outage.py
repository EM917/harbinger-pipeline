"""A search that did not finish must never look like a week with no filings."""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

import edgar_monitor
from conftest import Response

WEEK = "2026-W40"
FILING = "0000000001-26-000001"
BODY = "Item 1.01 Entry into a Material Definitive Agreement. The Company entered into a Supply Agreement."


def unavailable(params):
    return Response(503, "Service Unavailable")


def not_a_hit_list(params):
    return Response(200, "<html>down for maintenance</html>")


def transient_message(params):
    return Response(200, json.dumps({"message": "Internal server error"}))


def empty_despite_total(params):
    return Response(200, json.dumps({"hits": {"total": {"value": 12}, "hits": []}}))


def second_page_fails(params):
    if params["from"] > 0:
        return Response(500, "error")
    hits = [{"_source": {"adsh": f"x-{i}", "items": ["1.01"], "sics": ["3674"]}} for i in range(100)]
    return Response(200, json.dumps({"hits": {"total": {"value": 150}, "hits": hits}}))


OUTAGES = [unavailable, not_a_hit_list, transient_message, empty_despite_total, second_page_fails]


def week_row(db_path):
    with sqlite3.connect(db_path) as conn:
        return conn.execute(
            "SELECT scan_status, raw_count, triaged_count FROM weekly_scans WHERE scan_week = ?", (WEEK,)
        ).fetchone()


@pytest.mark.parametrize("outage", OUTAGES)
def test_an_outage_is_recorded_as_failed(edgar, scan, capsys, outage):
    edgar.search = outage
    code, db_path = scan("--week", WEEK)
    assert code == 1
    assert week_row(db_path) == ("failed", 0, 0)
    assert "not an empty week" in capsys.readouterr().err
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT run_status, raw_count FROM scan_runs").fetchall() == [("failed", None)]


def test_a_week_with_no_filings_is_still_a_success(edgar, scan):
    code, db_path = scan("--week", WEEK)
    assert code == 0
    assert week_row(db_path) == ("success", 0, 0)


def test_a_failed_week_can_be_run_again_and_then_counts_as_done(edgar, scan):
    edgar.search = unavailable
    scan("--week", WEEK)
    edgar.search = edgar.normal_search
    edgar.add_filing(FILING, BODY)
    code, db_path = scan("--week", WEEK)
    assert code == 0
    assert week_row(db_path) == ("success", 1, 1)
    assert scan("--week", WEEK)[0] == 1, "a finished week still needs --allow-rescan"


def test_a_later_run_for_other_days_does_not_hide_the_failure(edgar, scan):
    edgar.search = unavailable
    scan("--start-date", "2026-09-28", "--end-date", "2026-09-30")
    edgar.search = edgar.normal_search
    _, db_path = scan("--start-date", "2026-10-01", "--end-date", "2026-10-04")
    assert week_row(db_path)[0] == "failed"
    _, db_path = scan("--start-date", "2026-09-28", "--end-date", "2026-09-30")
    assert week_row(db_path)[0] == "success"


def test_the_digest_command_writes_nothing_after_an_outage(edgar, monkeypatch, tmp_path):
    edgar.search = unavailable
    monkeypatch.setattr(edgar_monitor, "REPO_ROOT", tmp_path)
    config = Path(__file__).resolve().parent.parent / "config" / "sic_filters.yaml"
    digest = tmp_path / "digest.md"
    monkeypatch.setattr(sys, "argv", ["edgar_monitor.py", "--config", str(config), "--execute", "--output", str(digest)])
    assert edgar_monitor.main() == 1
    assert not digest.exists()


@pytest.mark.parametrize("status", [500, 502, 503])
def test_a_server_error_on_a_direct_get_is_retried(edgar, status):
    answers = [Response(status), Response(status), Response(200, "ok")]

    class Session:
        def get(self, *args, **kwargs):
            return answers.pop(0)

    got = edgar_monitor._http_get_with_retries(Session(), "https://www.sec.gov/x", None, logging.getLogger("t"))
    assert got.text == "ok"


def test_the_runner_refuses_to_write_to_the_committed_log(edgar, scan, tmp_path):
    committed = Path(__file__).resolve().parent.parent / "data" / "funnel_log.db"
    copy = tmp_path / "scan.db"
    shutil.copy(committed, copy)
    code, _ = scan("--week", WEEK)
    assert code == 1
    assert edgar.search_calls == 0
    assert copy.read_bytes() == committed.read_bytes()
