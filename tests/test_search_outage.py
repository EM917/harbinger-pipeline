"""A search that did not finish must never look like a week with no filings."""

from __future__ import annotations

import json
import logging
import sqlite3
import sys
from pathlib import Path

import pytest

import edgar_monitor
from conftest import Response, search_answer
from init_funnel_log import DEFAULT_DB_PATH

WEEK = "2026-W40"
FILING = "0000000001-26-000001"
BODY = "Item 1.01 Entry into a Material Definitive Agreement. The Company entered into a Supply Agreement."


def unavailable(params):
    return Response(503, "Service Unavailable")


def not_a_hit_list(params):
    return Response(200, "<html>down for maintenance</html>")


def transient_message(params):
    return Response(200, json.dumps({"message": "Internal server error"}))


def hits(first, last, **fields):
    """Search hits from an industry that is not watched, so that no filing is read."""
    source = {"items": ["1.01"], "sics": ["9999"], "file_date": "2026-09-28", **fields}
    return [{"_id": f"{n}:body.htm", "_source": {"adsh": f"x-{n}", **source}} for n in range(first, last)]


def empty_despite_total(params):
    return search_answer(12, [])


def second_page_fails(params):
    return Response(500, "error") if params["from"] else search_answer(150, hits(0, 100))


def fewer_hits_than_reported(params):
    return search_answer(150, hits(0, 60)[params["from"]:])


def second_page_repeats_the_first(params):
    return search_answer(200, hits(0, 100))


def later_page_reports_more(params):
    return search_answer(150, hits(0, 100)) if params["from"] == 0 else search_answer(160, hits(100, 150))


def later_page_reports_less(params):
    return search_answer(150, hits(0, 100)) if params["from"] == 0 else search_answer(100, [])


def repeated_hits_in_a_list_of_exactly_1000(params):
    return search_answer(1000, (hits(0, 5) + hits(0, 995))[params["from"]:params["from"] + 100])


def over_the_cap_but_the_pages_end_early(params):
    return search_answer(1500, hits(0, 300)[params["from"]:params["from"] + 100])


def total_is_missing(params):
    return Response(200, json.dumps({"hits": {"hits": []}}))


def total_is_a_plain_number(params):
    return Response(200, json.dumps({"hits": {"total": 0, "hits": []}}))


def total_is_not_a_count(params):
    return search_answer({"value": None}, [])


def total_is_negative(params):
    return search_answer(-1, [])


def search_timed_out(params):
    return search_answer(0, [], timed_out=True)


def part_of_the_index_failed(params):
    return search_answer(0, [], _shards={"total": 5, "successful": 2, "failed": 3})


def hit_without_an_accession(params):
    return search_answer(2, hits(0, 2, adsh=None))


def hits_of_another_week(params):
    return search_answer(2, hits(0, 1) + hits(1, 2, file_date="2026-09-22"))


def hit_without_a_date(params):
    return search_answer(2, hits(0, 2, file_date=None))


def hit_that_is_only_text(params):
    return search_answer(2, hits(0, 1) + ["0000000001-26-000001"])


def refusal_page(params):
    return Response(200, "<h1>Your Request Originates from an Undeclared Automated Tool</h1>")


OUTAGES = [
    unavailable, refusal_page, not_a_hit_list, transient_message, empty_despite_total, second_page_fails,
    fewer_hits_than_reported, second_page_repeats_the_first, later_page_reports_more, later_page_reports_less,
    repeated_hits_in_a_list_of_exactly_1000, over_the_cap_but_the_pages_end_early, total_is_missing,
    total_is_a_plain_number, total_is_not_a_count, total_is_negative, search_timed_out, part_of_the_index_failed,
    hit_without_an_accession, hits_of_another_week, hit_without_a_date, hit_that_is_only_text,
]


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


@pytest.mark.parametrize("outage, message", [
    (fewer_hits_than_reported, "reported 150 hits but gave only 60"),
    (second_page_repeats_the_first, "reported 200 hits but gave only 100"),
    (hit_without_an_accession, "a hit has no accession number"),
    (hits_of_another_week, "a hit has the date '2026-09-22', but the search was for 2026-09-28..2026-10-04"),
    (lambda params: Response(403), "SEC refused the request (HTTP 403)"),
    (refusal_page, "SEC refused the request (HTTP 200)"),
])
def test_the_reason_is_stored_with_the_run(edgar, scan, outage, message):
    edgar.search = outage
    _, db_path = scan("--week", WEEK)
    with sqlite3.connect(db_path) as conn:
        assert message in conn.execute("SELECT error FROM scan_runs").fetchone()[0]


@pytest.mark.parametrize("day", ["2026-09-28", "2026-10-04"])
def test_the_first_and_the_last_day_belong_to_the_week(edgar, scan, day):
    edgar.search = lambda params: search_answer(1, hits(0, 1, file_date=day))
    _, db_path = scan("--week", WEEK)
    assert week_row(db_path) == ("success", 1, 0)


def test_every_page_of_the_search_is_read(edgar, scan):
    for n in range(250):
        edgar.add_filing(f"0000000001-26-{n:06d}", BODY, sics=["9999"])
    _, db_path = scan("--week", WEEK)
    assert week_row(db_path) == ("success", 250, 0)
    assert edgar.search_calls == 3


def test_short_pages_are_read_to_the_end(edgar, scan):
    edgar.search = lambda params: search_answer(150, hits(params["from"], min(params["from"] + 60, 150)))
    _, db_path = scan("--week", WEEK)
    assert week_row(db_path) == ("success", 150, 0)


def test_a_hit_that_moved_to_another_page_is_found_on_the_next_pass(edgar, scan):
    def order_shifts(params):
        page = hits(0, 100) if params["from"] == 0 else hits(100, 150)
        if edgar.search_calls == 2:  # hit 100 moved to the page before and hit 99 to this one
            page[0] = hits(99, 100)[0]
        return search_answer(150, page)

    edgar.search = order_shifts
    _, db_path = scan("--week", WEEK)
    assert week_row(db_path) == ("success", 150, 0)
    assert edgar.search_calls == 4


def test_a_filing_listed_once_for_each_document_is_stored_once(edgar, scan):
    edgar.add_filing(FILING, BODY)
    source = edgar.filings[FILING][0]
    edgar.search = lambda params: search_answer(
        3, [{"_id": f"{FILING}:{name}", "_source": source} for name in ("body.htm", "ex10.htm", "ex99.htm")])
    code, db_path = scan("--week", WEEK)
    assert code == 0
    assert week_row(db_path) == ("success", 1, 1)


def test_hits_without_an_id_are_told_apart_by_accession(edgar, scan):
    edgar.search = lambda params: search_answer(3, [{"_source": hit["_source"]} for hit in hits(0, 3)])
    _, db_path = scan("--week", WEEK)
    assert week_row(db_path) == ("success", 3, 0)


@pytest.mark.parametrize("unusable", [unavailable, not_a_hit_list, transient_message, search_timed_out,
                                      hits_of_another_week])
def test_an_unusable_answer_is_asked_for_again(edgar, scan, unusable):
    edgar.add_filing(FILING, BODY)
    edgar.search = lambda params: unusable(params) if edgar.search_calls < 3 else edgar.normal_search(params)
    _, db_path = scan("--week", WEEK)
    assert week_row(db_path) == ("success", 1, 1)
    assert edgar.search_calls == 3


@pytest.mark.parametrize("total", [1500, {"value": 1000, "relation": "gte"}, {"value": 3, "relation": "gte"}])
def test_a_search_with_more_hits_than_the_cap_is_partial(edgar, scan, total):
    reported = total if isinstance(total, int) else total["value"]
    edgar.search = lambda params: search_answer(total, hits(params["from"], min(params["from"] + 100, reported)))
    code, db_path = scan("--week", WEEK)
    assert code == 0
    assert week_row(db_path) == ("partial", min(reported, 1000), 0)


def test_a_total_that_is_only_a_lower_bound_does_not_end_the_search(edgar, scan):
    edgar.search = lambda params: search_answer(
        {"value": 100, "relation": "gte"}, hits(params["from"], min(params["from"] + 100, 250)))
    _, db_path = scan("--week", WEEK)
    assert week_row(db_path) == ("partial", 250, 0)


def test_repeated_hits_in_a_search_over_the_cap_do_not_lose_the_filings(edgar, scan, capsys):
    edgar.add_filing(FILING, BODY)
    watched = {"_id": "watched", "_source": edgar.filings[FILING][0]}
    listed = [watched, *hits(0, 5), *hits(0, 1494)]  # five hits are listed twice, in every pass
    edgar.search = lambda params: search_answer(1500, listed[params["from"]:params["from"] + 100])
    code, db_path = scan("--week", WEEK)
    assert code == 0
    assert week_row(db_path) == ("partial", 995, 1)
    assert edgar.search_calls == 10
    assert "scan fewer days at a time" in capsys.readouterr().out


def test_a_week_with_no_filings_is_still_a_success(edgar, scan):
    code, db_path = scan("--week", WEEK)
    assert code == 0
    assert week_row(db_path) == ("success", 0, 0)


def test_a_failed_week_can_be_run_again_and_then_counts_as_done(edgar, scan, capsys):
    edgar.search = unavailable
    scan("--week", WEEK)
    edgar.search = edgar.normal_search
    edgar.add_filing(FILING, BODY)
    code, db_path = scan("--week", WEEK)
    assert code == 0
    assert week_row(db_path) == ("success", 1, 1)
    searches, before = edgar.search_calls, db_path.read_bytes()
    with pytest.raises(SystemExit) as stop:  # a finished week still needs --allow-rescan
        scan("--week", WEEK)
    assert stop.value.code == 2
    assert "pass --allow-rescan" in capsys.readouterr().err
    assert edgar.search_calls == searches
    assert db_path.read_bytes() == before


def test_a_later_run_for_other_days_does_not_hide_the_failure(edgar, scan):
    edgar.search = unavailable
    scan("--start-date", "2026-09-28", "--end-date", "2026-09-30")
    edgar.search = edgar.normal_search
    _, db_path = scan("--start-date", "2026-10-01", "--end-date", "2026-10-04")
    assert week_row(db_path)[0] == "failed"
    _, db_path = scan("--start-date", "2026-09-28", "--end-date", "2026-09-30")
    assert week_row(db_path)[0] == "success"


CONFIG = Path(__file__).resolve().parent.parent / "config" / "sic_filters.yaml"


@pytest.fixture
def digest(monkeypatch, tmp_path):
    """Run edgar_monitor.py. Returns (exit code, path of the digest)."""
    monkeypatch.setattr(edgar_monitor, "REPO_ROOT", tmp_path)
    path = tmp_path / "digest.md"

    def run(*args, dates=("--start-date", "2026-09-28", "--end-date", "2026-10-02"), config=CONFIG):
        monkeypatch.setattr(sys, "argv", ["edgar_monitor.py", "--config", str(config), "--execute", "--output",
                                          str(path), *dates, *args])
        return edgar_monitor.main(), path

    return run


def test_the_digest_command_writes_nothing_after_an_outage(edgar, digest):
    edgar.search = unavailable
    code, path = digest()
    assert code == 1
    assert not path.exists()


def test_the_digest_command_stops_when_sec_refuses(edgar, digest):
    edgar.add_filing(FILING, BODY)
    edgar.add_filing("0000000001-26-000002", BODY)
    edgar.documents = lambda url: Response(403)
    code, path = digest("--items", "1.01")
    assert code == 1
    assert not path.exists()
    assert len(set(edgar.document_urls)) == 1


def test_the_digest_command_writes_the_filings(edgar, digest):
    edgar.add_filing(FILING, BODY)
    code, path = digest("--items", "1.01")
    assert code == 0
    assert "Item 1.01 excerpt:** Entry into a Material Definitive Agreement. The Company" in path.read_text()


@pytest.mark.parametrize("args, message", [
    (("--items", ","), "--items"),
    (("--start-date", "2026-10-03"), "--start-date is after --end-date"),
    (("--start-date", "09/28/2026"), "'09/28/2026'"),
    (("--start-date", ""), "''"),
    (("--start-date", "2099-01-01", "--end-date", "2099-01-02"), "in the future"),
])
def test_the_digest_command_refuses_a_request_that_matches_nothing(edgar, digest, capsys, args, message):
    with pytest.raises(SystemExit) as stop:
        digest(*args)
    assert stop.value.code == 2
    assert message in capsys.readouterr().err
    assert edgar.search_calls == 0


@pytest.mark.parametrize("dates, message", [
    (("--lookback-days", "-3"), "0 or more, not -3"),
    (("--start-date", "2026-09-28"), "must be given together"),
])
def test_the_digest_command_refuses_days_that_do_not_exist(edgar, digest, capsys, dates, message):
    with pytest.raises(SystemExit) as stop:
        digest(dates=dates)
    assert stop.value.code == 2
    assert message in capsys.readouterr().err
    assert edgar.search_calls == 0


@pytest.mark.parametrize("items", ["", "[]", "[1.1]"])
def test_the_digest_command_checks_the_items_in_the_config(edgar, digest, capsys, tmp_path, items):
    config = tmp_path / "config.yaml"
    config.write_text(f"default_sic_codes: [3674]\nitems_to_monitor: {items}\nitem_descriptions: {{}}\n")
    with pytest.raises(SystemExit) as stop:
        digest(config=config)
    assert stop.value.code == 2
    assert "items_to_monitor in the config" in capsys.readouterr().err
    assert edgar.search_calls == 0


def test_the_digest_command_looks_back_from_today(edgar, digest):
    assert digest(dates=("--lookback-days", "0"))[0] == 0


@pytest.mark.parametrize("status", [500, 502, 503])
def test_a_server_error_on_a_direct_get_is_retried(edgar, status):
    answers = [Response(status), Response(status), Response(200, "ok")]

    class Session:
        def get(self, *args, **kwargs):
            return answers.pop(0)

    got = edgar_monitor._http_get_with_retries(Session(), "https://www.sec.gov/x", None, logging.getLogger("t"))
    assert got.text == "ok"


def test_new_scans_do_not_go_to_the_committed_log():
    assert DEFAULT_DB_PATH.name == "scans.db"
