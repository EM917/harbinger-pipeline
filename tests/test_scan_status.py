"""The status of a week: a gap is never hidden, and it goes away once it is closed."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import init_funnel_log
import run_weekly_scan
from conftest import Response, search_answer
from harbinger.cli import main as harbinger

README = run_weekly_scan.REPO_ROOT / "README.md"
WEEK = "2026-W40"  # Monday 2026-09-28 to Sunday 2026-10-04
MONDAY, WEDNESDAY, THURSDAY, FRIDAY, SUNDAY = "2026-09-28", "2026-09-30", "2026-10-01", "2026-10-02", "2026-10-04"
HEADER = "Item 1.01 Entry into a Material Definitive Agreement. The Company entered into a "
FIRST, SECOND, THIRD = (f"0000000001-26-00000{n}" for n in (1, 2, 3))


def rows(db_path, sql):
    with sqlite3.connect(db_path) as conn:
        return conn.execute(sql).fetchall()


def status(db_path):
    return rows(db_path, "SELECT scan_status FROM weekly_scans WHERE scan_week = '2026-W40'")[0][0]


def days(start, end):
    return "--start-date", start, "--end-date", end


def folder(accession):
    return accession.replace("-", "")


@pytest.fixture
def three_filings(edgar):
    for accession in (FIRST, SECOND, THIRD):
        edgar.add_filing(accession, HEADER + "Supply Agreement.")
    return edgar


def filing_index(*documents):
    lines = [f"<tr><td>1</td><td>x</td><td>{name}</td><td>{kind}</td><td>9</td></tr>" for name, kind in documents]
    return Response(body=f"<table>{''.join(lines)}</table>")


def outage(params):
    return Response(503)


def over_the_cap(params):
    hits = [{"_id": str(n), "_source": {"adsh": str(n), "items": ["1.01"], "sics": ["9999"], "file_date": MONDAY}}
            for n in range(params["from"], params["from"] + 100)]
    return search_answer(1500, hits)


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


def test_a_run_that_was_stopped_while_it_made_the_database_can_be_repeated(edgar, scan, tmp_path, monkeypatch):
    schema = init_funnel_log.SCHEMA_PATH
    half = tmp_path / "half.sql"
    half.write_text(schema.read_text().partition("CREATE TABLE scan_runs")[0] + "stopped here;")
    monkeypatch.setattr(init_funnel_log, "SCHEMA_PATH", half)
    with pytest.raises(SystemExit):
        scan("--week", WEEK)
    monkeypatch.setattr(init_funnel_log, "SCHEMA_PATH", schema)
    code, db_path = scan("--week", WEEK)
    assert (code, status(db_path)) == (0, "success")
    assert {p.name for p in tmp_path.iterdir()} == {"half.sql", "logs", "scan.db"}


def test_two_runs_that_start_at_the_same_moment_make_one_database(edgar, scan, monkeypatch):
    schema = init_funnel_log.SCHEMA_PATH

    def another_run_is_faster(**kwargs):
        monkeypatch.setattr(init_funnel_log, "SCHEMA_PATH", schema)
        assert scan("--week", WEEK)[0] == 0
        return schema.read_text(**kwargs)

    monkeypatch.setattr(init_funnel_log, "SCHEMA_PATH", SimpleNamespace(read_text=another_run_is_faster))
    code, db_path = scan("--week", "2026-W39")
    assert code == 0
    assert rows(db_path, "SELECT scan_week, scan_status FROM weekly_scans ORDER BY 1") == [
        ("2026-W39", "success"), (WEEK, "success")]


def test_a_new_database_on_a_disk_without_hard_links(edgar, scan, monkeypatch, tmp_path):
    def no_links(source, target):
        raise OSError(45, "Operation not supported")

    monkeypatch.setattr("os.link", no_links)
    code, db_path = scan("--week", WEEK)
    assert (code, rows(db_path, "SELECT scan_status FROM weekly_scans")) == (0, [("success",)])
    assert {p.name for p in tmp_path.iterdir()} == {"logs", "scan.db"}
    with pytest.raises(FileExistsError):
        init_funnel_log.create_database(db_path)


def test_a_new_database_does_not_replace_another_file(edgar, scan, tmp_path):
    trial = tmp_path / "_tmp_scan.db"
    trial.write_text("another scan")
    scan("--week", WEEK)
    assert trial.read_text() == "another scan"
    assert {p.name for p in tmp_path.iterdir()} == {"_tmp_scan.db", "logs", "scan.db"}


@pytest.fixture
def cut_off_database(edgar, scan, tmp_path):
    """What a power cut in the middle of a write leaves behind, after a failed scan."""
    edgar.search = outage
    _, db_path = scan("--week", WEEK)
    edgar.search = edgar.normal_search
    left_behind = tmp_path / "left_behind"
    left_behind.mkdir()
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA cache_size = 1")  # so that a part of the write is in the file before the commit
    conn.executemany("INSERT INTO meta_unparseable_hits (scan_week, scan_date, accession_number) VALUES ('x', 'x', ?)",
                     [(f"{n:0500d}",) for n in range(200)])
    for name in ("scan.db", "scan.db-journal"):
        shutil.copy(tmp_path / name, left_behind)
    conn.close()
    return left_behind / "scan.db"


def test_a_power_cut_in_the_middle_of_a_write_does_not_block_the_next_run(scan, cut_off_database):
    assert scan("--week", WEEK, "--db-path", str(cut_off_database))[0] == 0
    assert status(cut_off_database) == "success"
    assert rows(cut_off_database, "SELECT COUNT(*) FROM meta_unparseable_hits") == [(0,)]


def test_a_dry_run_repairs_a_database_after_a_power_cut(edgar, cut_off_database, monkeypatch, capsys):
    assert harbinger(["export", str(cut_off_database)]) == 2
    err = capsys.readouterr().err
    assert "power cut" in err and "start scripts/run_weekly_scan.py once" in err
    searches = edgar.search_calls
    monkeypatch.setattr(sys, "argv", ["run_weekly_scan.py", "--week", WEEK, "--db-path", str(cut_off_database)])
    assert run_weekly_scan.main() == 0
    assert edgar.search_calls == searches
    assert harbinger(["export", str(cut_off_database)]) == 0
    assert "2026-W40 (failed)" in capsys.readouterr().err


def test_an_unexpected_error_is_stored_and_no_filing_is_stored_by_half(three_filings, scan, capsys, monkeypatch):
    monkeypatch.setattr(run_weekly_scan, "TRIAGE_METHOD", object())  # SQLite refuses it, after the row in raw_hits
    code, db_path = scan("--week", WEEK)
    assert code == 1
    assert "FAILED" in capsys.readouterr().err
    assert status(db_path) == "failed"
    [(error, raw_count)] = rows(db_path, "SELECT error, raw_count FROM scan_runs")
    assert "Error: " in error and raw_count is None
    assert rows(db_path, "SELECT COUNT(*) FROM raw_hits") == [(0,)]


# ---- SEC refuses ----

REFUSAL_PAGE = "<h1>Your Request Originates from an Undeclared Automated Tool</h1>"


@pytest.mark.parametrize("code, page", [(403, ""), (429, ""), (200, REFUSAL_PAGE)])
@pytest.mark.parametrize("refused_at", ["-index.htm", "body.htm"])
def test_the_scan_stops_when_sec_refuses(three_filings, scan, code, page, refused_at):
    three_filings.documents = lambda url: (
        Response(code, page) if folder(SECOND) in url and url.endswith(refused_at) else three_filings.normal_document(url))
    exit_code, db_path = scan("--week", WEEK)
    assert exit_code == 1
    assert status(db_path) == "failed"
    assert f"HTTP {code}" in rows(db_path, "SELECT error FROM scan_runs")[0][0]
    assert rows(db_path, "SELECT accession_number, body_text IS NOT NULL FROM raw_hits") == [(FIRST, 1)]
    assert not any(folder(THIRD) in url for url in three_filings.document_urls)


def test_a_refusal_at_a_press_release_does_not_lose_the_press_release(edgar, scan):
    edgar.add_filing(FIRST, HEADER + "Supply Agreement.")
    index = filing_index(("body.htm", "8-K"), ("press.htm", "EX-99.1"))
    normal = lambda url: index if url.endswith("-index.htm") else edgar.normal_document(url)  # noqa: E731
    edgar.documents = lambda url: Response(403) if url.endswith("press.htm") else normal(url)
    code, db_path = scan("--week", WEEK)
    assert code == 1
    assert rows(db_path, "SELECT COUNT(*) FROM raw_hits") == [(0,)]
    edgar.documents = normal
    assert scan("--week", WEEK)[0] == 0
    assert rows(db_path, "SELECT exhibit_99_text FROM raw_hits")[0][0].startswith("[EX-99.1 press.htm]")


@pytest.mark.parametrize("page", ["", "SEC.gov is down for scheduled maintenance", "This Form 8-K is not available",
                                  "<table><tr><th>Seq</th><th>Form 8-K</th><th>Document</th><th>Type</th>"])
def test_an_error_page_does_not_say_that_a_filing_has_no_press_release(edgar, scan, capsys, page):
    edgar.add_filing(FIRST, HEADER + "Supply Agreement.")
    maintenance = Response(body=page)
    # The first request for the index is for the 8-K, the second for the press releases.
    edgar.documents = lambda url: (
        maintenance if edgar.document_urls.count(url) == 2 and url.endswith("-index.htm") else edgar.normal_document(url))
    scan("--week", WEEK)
    assert "0 filings had none, not complete for 1 filings" in capsys.readouterr().out


@pytest.mark.parametrize("missing, stored, summary", [
    ((), "[EX-99.1 one.htm] News | [EX-99.2 two.htm] News", "fetched for 1 filings, 0 filings had none, not complete for 0"),
    (("one.htm",), "[EX-99.1 one.htm could not be fetched: doc fetch failed] | [EX-99.2 two.htm] News",
     "fetched for 0 filings, 0 filings had none, not complete for 1"),
    (("one.htm", "two.htm"), None, "fetched for 0 filings, 0 filings had none, not complete for 1"),
])
def test_a_press_release_that_could_not_be_fetched_is_named(edgar, scan, capsys, missing, stored, summary):
    edgar.add_filing(FIRST, HEADER + "Supply Agreement.")
    index = filing_index(("body.htm", "8-K"), ("one.htm", "EX-99.1"), ("two.htm", "EX-99.2"))
    edgar.documents = lambda url: (
        index if url.endswith("-index.htm") else edgar.normal_document(url) if url.endswith("body.htm")
        else Response(503) if url.endswith(missing) else Response(body="<p>News</p>"))
    _, db_path = scan("--week", WEEK)
    assert f"press releases:  {summary} filings (the log names them)" in capsys.readouterr().out
    assert rows(db_path, "SELECT replace(exhibit_99_text, char(10, 10), ' | '), is_candidate, scan_status FROM "
                         "raw_hits JOIN triage_decisions USING (accession_number) JOIN weekly_scans USING (scan_week)"
                ) == [(stored, 1, "success")]
    [(notes,)] = rows(db_path, "SELECT notes FROM weekly_scans")
    assert [name for name in ("one.htm", "two.htm") if name in notes] == list(missing)


@pytest.mark.parametrize("code", [404, 500])
def test_other_unreadable_filings_do_not_stop_the_scan(three_filings, scan, code):
    three_filings.documents = lambda url: (
        Response(code) if folder(FIRST) in url else three_filings.normal_document(url))
    exit_code, db_path = scan("--week", WEEK)
    assert exit_code == 0
    assert status(db_path) == "partial"
    assert rows(db_path, "SELECT run_status, error FROM scan_runs") == [("partial", None)]
    assert rows(db_path, "SELECT is_candidate, body_text IS NULL FROM raw_hits JOIN triage_decisions "
                         "USING (accession_number) ORDER BY accession_number") == [(1, 1), (1, 0), (1, 0)]


def test_an_error_page_is_not_the_text_of_the_filing(three_filings, scan):
    three_filings.documents = lambda url: (
        Response(200, "<h1>SEC.gov is undergoing maintenance</h1>") if folder(SECOND) in url and url.endswith("body.htm")
        else three_filings.normal_document(url))
    code, db_path = scan("--week", WEEK)
    assert code == 0
    assert status(db_path) == "partial"
    assert rows(db_path, "SELECT accession_number, fetch_status FROM raw_hits WHERE body_text IS NULL") == [(SECOND, "failed")]
    three_filings.documents = three_filings.normal_document
    scan("--week", WEEK, "--allow-rescan")
    assert status(db_path) == "success"


@pytest.mark.parametrize("header", ["ITEM 1.01.", "Item1.01", "Item</td><td>1.01", "Items 1.01 and 9.01", "Item No. 8.01",
                                    "<b>I</b>tem&nbsp;&nbsp;1.01"])
def test_a_document_with_any_item_number_is_the_filing(edgar, scan, header):
    edgar.add_filing(FIRST, f"<table><tr><td>{header}</td></tr></table> The Company entered into a Supply Agreement.")
    _, db_path = scan("--week", WEEK)
    assert status(db_path) == "success"


# ---- requests that would look like an empty week ----

TODAY = datetime.now(run_weekly_scan.NY_TZ).date()


@pytest.mark.parametrize("args, message", [
    (("--week", "2099-W10"), "is not over yet"),
    (days(TODAY.isoformat(), TODAY.isoformat()), "is not over yet"),
    (("--week", "2026-W99"), "Invalid week"),
    (("--week", WEEK + "\n"), "invalid week label"),
    (days(MONDAY, "2026-10-05"), "one week (Monday to Sunday) at a time"),
    (days("2026-09-27", MONDAY), "one week (Monday to Sunday) at a time"),
    (days(FRIDAY, MONDAY), "--start-date is after --end-date"),
    (days("09/28/2026", "10/02/2026"), "'09/28/2026'"),
    (("--week", WEEK, "--items", ","), "--items"),
    (("--week", WEEK, "--items", ""), "--items"),
    (("--week", WEEK, "--items", "1.01,1.1"), "--items: '1.1'"),
    (("--week", WEEK, "--sic", ""), "--sic"),
    (("--week", WEEK, "--sic", "3674;3841"), "--sic"),
    (("--week", WEEK, "--max-market-cap-mm", "nan"), "above 0"),
    (("--week", WEEK, "--max-market-cap-mm", "inf"), "above 0"),
    (("--week", WEEK, "--max-market-cap-mm", "0"), "above 0"),
    (("--week", WEEK, "--max-market-cap-mm", "-5"), "above 0"),
])
def test_a_bad_request_is_refused_before_anything_happens(edgar, scan, tmp_path, capsys, args, message):
    with pytest.raises(SystemExit) as stop:
        scan(*args)
    assert stop.value.code == 2
    assert message in capsys.readouterr().err
    assert edgar.search_calls == 0
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("codes, message", [("", "is not a code like 3674"), ("[3674, 0700]", "starts with 0 in quotes")])
def test_unusable_industry_codes_in_the_config_are_refused(edgar, scan, tmp_path, capsys, codes, message):
    config = tmp_path / "config.yaml"
    config.write_text(f"default_sic_codes: {codes}\nitems_to_monitor: ['1.01']\nitem_descriptions: {{}}\n")
    with pytest.raises(SystemExit) as stop:
        scan("--week", WEEK, "--config", str(config))
    assert stop.value.code == 2
    assert message in capsys.readouterr().err


def test_yesterday_can_be_scanned(edgar, scan):
    yesterday = (TODAY - timedelta(1)).isoformat()
    assert scan(*days(yesterday, yesterday))[0] == 0


# ---- the days of a week ----

def test_a_week_can_lie_in_two_years(edgar, scan):
    edgar.add_filing(FIRST, HEADER + "Supply Agreement.", file_date="2026-01-02")
    _, db_path = scan(*days("2025-12-29", "2026-01-04"))
    assert rows(db_path, "SELECT scan_week, scan_status, candidate_count FROM weekly_scans") == [("2026-W01", "success", 1)]


def test_a_week_is_complete_when_monday_to_friday_were_scanned(edgar, scan, capsys):
    _, db_path = scan(*days(MONDAY, WEDNESDAY))
    assert status(db_path) == "partial"
    assert "no complete scan with the same items and SIC codes on: 2026-10-01, 2026-10-02\n" in capsys.readouterr().out
    scan(*days(THURSDAY, FRIDAY), "--allow-rescan")
    assert status(db_path) == "success"


@pytest.mark.parametrize("other", [("--items", "5.02"), ("--sic", "3674")])
def test_days_scanned_for_something_else_do_not_count(edgar, scan, other):
    _, db_path = scan(*days(MONDAY, WEDNESDAY))
    scan(*days(THURSDAY, FRIDAY), "--allow-rescan", *other)
    assert status(db_path) == "partial"


@pytest.mark.parametrize("first, expected", [(outage, "failed"), (over_the_cap, "partial")])
def test_later_parts_can_cover_a_failed_or_cut_off_week_together(edgar, scan, first, expected):
    edgar.search = first
    _, db_path = scan("--week", WEEK)
    assert status(db_path) == expected
    edgar.search = edgar.normal_search
    scan(*days(MONDAY, WEDNESDAY), "--allow-rescan")
    assert status(db_path) == expected
    scan(*days(THURSDAY, SUNDAY), "--allow-rescan")
    assert status(db_path) == "success"


@pytest.mark.parametrize("other", [("--items", "5.02"), ("--sic", "3674")])
def test_a_run_for_something_else_does_not_cover_a_failed_one(edgar, scan, capsys, other):
    edgar.search = outage
    _, db_path = scan("--week", WEEK)
    edgar.search = edgar.normal_search
    scan("--week", WEEK, *other)
    assert status(db_path) == "failed"
    assert "no later run with the same items and SIC codes covers: 2026-09-28, " in capsys.readouterr().out
    scan("--week", WEEK, "--items", "1.01,5.02")
    assert status(db_path) == "success"


@pytest.mark.parametrize("second", [outage, over_the_cap])
def test_an_incomplete_run_does_not_cover_a_failed_one(edgar, scan, second):
    edgar.search = outage
    scan("--week", WEEK)
    edgar.search = second
    _, db_path = scan("--week", WEEK)
    assert status(db_path) == "failed"


# ---- filings with gaps ----

def test_a_missing_text_is_fetched_again_and_replaces_the_decision(three_filings, scan, capsys):
    three_filings.add_filing(SECOND, HEADER + "Credit Agreement.")
    three_filings.documents = lambda url: (
        Response(503) if folder(SECOND) in url else three_filings.normal_document(url))
    _, db_path = scan("--week", WEEK)
    assert "the text of 1 filings" in capsys.readouterr().out
    before = rows(db_path, "SELECT * FROM raw_hits JOIN triage_decisions USING (accession_number)")
    assert scan("--week", WEEK, "--allow-rescan")[0] == 0
    assert status(db_path) == "partial"
    assert rows(db_path, "SELECT * FROM raw_hits JOIN triage_decisions USING (accession_number)") == before

    three_filings.documents = three_filings.normal_document
    three_filings.document_urls.clear()
    scan("--week", WEEK, "--allow-rescan")
    assert status(db_path) == "success"
    assert all(folder(SECOND) in url for url in three_filings.document_urls)
    assert rows(db_path, "SELECT body_text, fetch_status, fetch_error, is_candidate, rejection_label, tag "
                         "FROM raw_hits JOIN triage_decisions USING (accession_number) "
                         f"JOIN agreement_tags USING (accession_number) WHERE accession_number = '{SECOND}'") == [
        (HEADER + "Credit Agreement.", "success", None, 0, "noise_only", "debt")]
    assert rows(db_path, "SELECT triaged_count, candidate_count FROM weekly_scans") == [(3, 2)]


def test_a_decision_changed_by_a_person_is_never_replaced(edgar, scan):
    edgar.add_filing(FIRST, HEADER + "Supply Agreement.")
    edgar.documents = lambda url: Response(503)
    _, db_path = scan("--week", WEEK)
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE triage_decisions SET is_candidate = 0, manual_override = 1, override_reason = 'read it'")
    before = rows(db_path, "SELECT * FROM raw_hits JOIN triage_decisions USING (accession_number)")
    edgar.documents = edgar.normal_document
    scan("--week", WEEK, "--allow-rescan")
    assert rows(db_path, "SELECT * FROM raw_hits JOIN triage_decisions USING (accession_number)") == before


def test_a_filing_that_a_person_decided_on_counts_as_read(three_filings, scan, capsys):
    three_filings.documents = lambda url: (
        three_filings.normal_document(url) if folder(THIRD) in url or url.endswith("-index.htm")
        else Response(body="Supply Agreement", content_type="text/plain"))
    _, db_path = scan("--week", WEEK)
    assert "the text of 2 filings" in capsys.readouterr().out

    [command] = re.findall(r'sqlite3 data/scans.db "(.*?)"', README.read_text(encoding="utf-8"), re.DOTALL)

    def decide(accession):
        with sqlite3.connect(db_path) as conn:
            conn.execute(command.replace("0000000000-26-000000", accession))
        scan("--week", WEEK, "--allow-rescan")

    decide(FIRST)
    assert status(db_path) == "partial"
    assert "the text of 1 filings" in capsys.readouterr().out
    decide(SECOND)
    assert status(db_path) == "success"
    assert "missing" not in capsys.readouterr().out
    assert harbinger(["export", str(db_path)]) == 0
    decisions = {r["accession"]: r["logged_decision"] for r in map(json.loads, capsys.readouterr().out.splitlines())}
    assert decisions == {
        FIRST: {"surfaced": True, "label": None, "method": "manual"},
        SECOND: {"surfaced": True, "label": None, "method": "manual"},
        THIRD: {"surfaced": True, "label": None, "method": run_weekly_scan.TRIAGE_METHOD},
    }


def test_a_hit_without_a_ticker_makes_the_week_partial_until_it_has_one(edgar, scan, capsys):
    edgar.add_filing(FIRST, HEADER + "Supply Agreement.", display_names=["Test Filer Inc.  (CIK 0000000001)"])
    code, db_path = scan("--week", WEEK)
    assert code == 0
    assert status(db_path) == "partial"
    assert "the ticker or CIK of 1 hits" in capsys.readouterr().out
    edgar.add_filing(FIRST, HEADER + "Supply Agreement.")
    scan("--week", WEEK, "--allow-rescan")
    assert status(db_path) == "success"
