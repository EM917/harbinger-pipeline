"""The harbinger command: what it prints, where, and how it exits."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path

import httpx2
import pytest

from harbinger.cli import main
from init_funnel_log import create_database

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "data" / "funnel_log.db"
NEXALIN = ROOT / "tests" / "fixtures" / "week1_bodies" / "0001829126-26-005453.txt"
SUPPLY = "0000000001-26-000001"
LOAN = "0000000001-26-000002"
WEEK = ["recent", "--from", "2026-08-03", "--to", "2026-08-07"]

# The public JSON format. A change here breaks the programs that read it: adding a
# field is fine, anything else needs a new SCHEMA_VERSION.
CLASSIFICATION = {"schema_version", "surfaced", "reason", "tags", "rules"}
AGREEMENT = CLASSIFICATION | {
    "accession", "company", "ticker", "cik", "form", "filed_date", "url", "text_scope", "logged_decision"}
TAG = {"tag", "group", "phrase", "start", "end"}
SEARCH = {"schema_version", "start_date", "end_date", "filings_found", "filings_read", "filings_unread",
          "held_back", "next_skip", "agreements"}


@pytest.fixture
def filings(sec):
    sec.add_filing(SUPPLY, "Item 1.01 The Company entered into a Supply Agreement. Its Credit Agreement is unchanged.")
    sec.add_filing(LOAN, "Item 1.01 The Company entered into a Credit Agreement.")
    return sec


# ---- recent ----

def test_recent_as_text(filings, capsys):
    assert main(WEEK) == 0
    out, err = capsys.readouterr()
    assert out == (
        "2026-08-05  NLST  NETLIST INC  8-K\n"
        "surfaced: yes (commercial_tag)\n"
        "  commercial supply             'Supply Agreement' at 37-53\n"
        "  noise      debt               'Credit Agreement' at 59-75\n"
        f"  https://www.sec.gov/Archives/edgar/data/1282631/000000000126000001/{SUPPLY}-index.htm\n\n"
    )
    assert "from 2026-08-03 to 2026-08-07: 2. Read: 2. Surfaced: 1. Held back: 1." in err


def test_recent_as_json(filings, capsys):
    assert main([*WEEK, "--format", "json", "--limit", "1", "--all"]) == 0
    out, err = capsys.readouterr()
    result = json.loads(out)
    assert set(result) == SEARCH
    assert (result["schema_version"], result["filings_found"], result["next_skip"]) == (1, 2, 1)
    [record] = result["agreements"]
    assert set(record) == AGREEMENT
    assert (record["accession"], record["surfaced"]) == (LOAN, False)
    assert err.endswith("start again without --skip to see it.\nTo continue, add: --skip 1\n")


def test_recent_as_jsonl(filings, capsys):
    assert main([*WEEK, "--format", "jsonl", "--all"]) == 0
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(r["schema_version"], r["accession"], r["surfaced"]) for r in records] == [(1, LOAN, False), (1, SUPPLY, True)]
    assert all(set(r) == AGREEMENT and set(t) == TAG for r in records for t in r["tags"])


def test_recent_for_one_company_from_the_second_filing_on(filings, capsys):
    assert main([*WEEK, "--cik", "1282631", "--skip", "1", "--format", "jsonl"]) == 0
    assert [json.loads(line)["accession"] for line in capsys.readouterr().out.splitlines()] == [SUPPLY]
    assert [s["ciks"] for s in filings.searches] == ["0001282631"]


NOTHING_FOUND = ("This does not mean that the company signed nothing. It does not have to report a contract that is part "
                 "of its normal business. Many foreign companies use form 6-K, which harbinger does not read.\n")
HELD_BACK = ("Run the same command with --all to see what was held back. It can still be a commercial contract, for "
             "example under a name that the rules do not know.\n")


@pytest.mark.parametrize("company", [["--ticker", "NLST"], ["--cik", "1282631"]])
@pytest.mark.parametrize("filed, arguments, hints", [
    ([], [], [NOTHING_FOUND]),
    ([], ["--all"], [NOTHING_FOUND]),
    (["Credit Agreement"], [], [HELD_BACK]),
    (["Credit Agreement"], ["--all"], []),
    (["Credit Agreement", "Supply Agreement"], [], []),
    (["Supply Agreement", "Credit Agreement"], ["--limit", "1"], [HELD_BACK]),  # the newest comes last here
    (["Credit Agreement", "Supply Agreement"], ["--skip", "1"], [HELD_BACK]),
    (["Credit Agreement", "Supply Agreement"], ["--limit", "1"], []),
    (["Settlement Agreement"], [], []),
])
def test_no_contract_for_one_company_is_not_the_last_word(sec, capsys, company, filed, arguments, hints):
    for i, name in enumerate(filed):
        sec.add_filing(f"0000000001-26-00001{i}", f"Item 1.01 The Company entered into a {name}.")
    assert main([*WEEK, *company, *arguments, "--format", "jsonl"]) == 0
    out, err = capsys.readouterr()
    assert all(json.loads(line) for line in out.splitlines())  # the hint is not part of the result
    assert [hint for hint in (NOTHING_FOUND, HELD_BACK) if hint in err] == hints


def test_a_search_of_every_company_gives_no_hint_about_one(sec, capsys):
    assert main(WEEK) == 0
    assert capsys.readouterr().err == (
        "Item 1.01 filings from 2026-08-03 to 2026-08-07: 0. Read: 0. Surfaced: 0. Held back: 0.\n")


def test_an_unread_filing_is_announced(filings, capsys):
    del filings.bodies[LOAN]
    assert main(WEEK) == 0
    out, err = capsys.readouterr()
    assert "surfaced: yes (text_unavailable)" in out
    assert "The text of 1 could not be read" in err


@pytest.mark.parametrize("output", ["text", "json", "jsonl"])
def test_a_search_outage_fails_and_prints_no_result(sec, capsys, output):
    sec.answer = lambda request: httpx2.Response(503)
    assert main([*WEEK, "--format", output]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert "FAILED, this is not an empty result" in err


def test_a_short_outage_is_announced_and_the_result_is_complete(filings, capsys, caplog):
    answers = [httpx2.Response(500)]
    filings.answer = lambda request: answers.pop() if answers else filings.normal_answer(request)
    assert main([*WEEK, "--format", "jsonl"]) == 0
    assert [json.loads(line)["accession"] for line in capsys.readouterr().out.splitlines()] == [SUPPLY]
    assert caplog.messages[0] == (
        "SEC answered with HTTP 500 to https://efts.sec.gov/LATEST/search-index. Asking again in 2 seconds")


@pytest.mark.parametrize("status", [403, 429, 503])
def test_a_ticker_that_cannot_be_looked_up_fails(sec, capsys, status):
    sec.answer = lambda r: httpx2.Response(status) if "company_tickers" in r.url.path else sec.normal_answer(r)
    assert main([*WEEK, "--ticker", "NLST"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert f"HTTP {status}" in err


@pytest.mark.parametrize("contact", [None, "", "Your Name you@your-domain", "${EDGAR_USER_AGENT}"])
@pytest.mark.parametrize("command", [WEEK, ["classify", SUPPLY]], ids=["recent", "classify"])
def test_network_commands_stop_without_a_contact(sec, monkeypatch, capsys, command, contact):
    if contact is None:
        monkeypatch.delenv("EDGAR_USER_AGENT")
    else:
        monkeypatch.setenv("EDGAR_USER_AGENT", contact)
    assert main(command) == 2
    out, err = capsys.readouterr()
    assert (out, sec.requests) == ("", [])
    assert "EDGAR_USER_AGENT is not set to a real contact" in err


@pytest.mark.parametrize("name", ["\u6d4b\u8bd5", "T\u00e9st Client"])
def test_a_contact_that_cannot_be_sent_is_explained(sec, monkeypatch, capsys, name):
    monkeypatch.setenv("EDGAR_USER_AGENT", f"{name} contact@test.invalid")
    assert main(WEEK) == 2
    out, err = capsys.readouterr()
    assert (out, sec.requests) == ("", [])
    assert "Write your name in Latin letters" in err


@pytest.mark.parametrize("arguments, message", [
    (["--ticker", ""], "the ticker is empty"), (["--cik", ""], "the CIK is empty"), (["--skip", "2"], "there are only 2"),
    (["--from", "9999-12-31"], "in the future"),
])
def test_a_request_that_has_to_change_prints_no_result(filings, capsys, arguments, message):
    assert main(["recent", "--from", "2026-08-03", *arguments]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert message in err


def test_no_command_in_the_readme_has_a_comment_behind_it():
    # zsh, the shell of macOS, passes it on as arguments when the line is pasted.
    blocks = re.findall(r"^```\w*\n(.*?)^```$", (ROOT / "README.md").read_text(encoding="utf-8"), re.S | re.M)
    commands = [line for block in blocks for line in block.splitlines() if re.match("harbinger |python |pip ", line)]
    assert len(commands) > 5
    assert [line for line in commands if " #" in line] == []


def test_the_loop_in_the_readme_names_the_company_that_failed(tmp_path):
    [loop] = re.findall(r"^for t in .*?^done.*?$", (ROOT / "README.md").read_text(encoding="utf-8"), re.S | re.M)
    fake = tmp_path / "harbinger"
    fake.write_text('#!/bin/sh\ncase "$*" in *KRMD*) echo "harbinger: FAILED" >&2; exit 1;; esac\necho "$5"\n')
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(["sh", "-c", loop], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert (tmp_path / "agreements.jsonl").read_text() == "AXTI\nOM\n"
    assert done.stderr == "harbinger: FAILED\nKRMD FAILED\n"


# ---- classify ----

def test_classify_a_text_file_without_network(sec, capsys):
    assert main(["classify", str(NEXALIN), "--format", "json"]) == 0
    record = json.loads(capsys.readouterr().out)
    text = NEXALIN.read_text(encoding="utf-8")
    assert set(record) == CLASSIFICATION
    assert [t["tag"] for t in record["tags"]] == ["merger_acquisition", "collaboration", "license"]
    assert all(text[t["start"]:t["end"]] == t["phrase"] for t in record["tags"])
    assert sec.requests == []


def test_classify_a_filing_by_number(filings, capsys):
    assert main(["classify", LOAN, "--format", "json"]) == 0
    record = json.loads(capsys.readouterr().out)
    assert set(record) == AGREEMENT
    assert (record["surfaced"], record["reason"]) == (False, "noise_only")


@pytest.mark.parametrize("name", ["Supply&#160;Agreement", "Supply&nbsp;Agreement", "<b>Supply</b> Agreement", "Sup&#173;ply Agreement"])
def test_classify_a_saved_web_page(tmp_path, capsys, name):
    page = tmp_path / "filing.htm"
    page.write_text(f"<html><body><p>The Company signed a {name} with Beta Inc.</p><p>It has a Credit Agreement.</p></body></html>")
    assert main(["classify", str(page), "--format", "json"]) == 0
    record = json.loads(capsys.readouterr().out)
    assert (record["surfaced"], [tag["tag"] for tag in record["tags"]]) == (True, ["supply", "debt"])


@pytest.mark.parametrize("content, message", [
    (None, "not a file, and not an accession number"),
    (b"\xff\xfe\x00", "not a UTF-8 text file"),
    (b" \n", "no text to classify"),
])
def test_classify_refuses_what_it_cannot_read(tmp_path, capsys, content, message):
    path = tmp_path / "filing.txt"
    if content is not None:
        path.write_bytes(content)
    assert main(["classify", str(path)]) == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("command", ["classify", "export"])
def test_a_file_without_permission_is_named(tmp_path, capsys, command):
    path = tmp_path / "locked"
    path.write_text("a Supply Agreement")
    path.chmod(0)
    if os.access(path, os.R_OK):
        pytest.skip("this user can read every file")
    assert main([command, str(path)]) == 2
    assert f"{path} cannot be read" in capsys.readouterr().err


# ---- export ----

def test_export_the_committed_log(capsys):
    before = LOG.read_bytes()
    assert main(["export", str(LOG)]) == 0
    out, err = capsys.readouterr()
    records = [json.loads(line) for line in out.splitlines()]
    assert len(records) == 260
    assert all(set(r) == AGREEMENT for r in records)
    assert Counter(r["text_scope"] for r in records) == {"opening_lines": 258, "none": 2}
    assert sum(r["logged_decision"]["surfaced"] for r in records) == 68
    [netlist] = [r for r in records if r["accession"] == "0001104659-26-090641"]
    assert netlist["logged_decision"] == {"surfaced": False, "label": "financing_marker", "method": "rule_engine_v1"}
    assert netlist["surfaced"]
    assert "2026-W23 (partial)" in err
    assert LOG.read_bytes() == before


def test_export_opens_the_database_read_only(tmp_path, monkeypatch, capsys):
    path = tmp_path / "scans.db"
    create_database(path)
    connect, opened = sqlite3.connect, []

    def open_and_note(*arguments, **options):
        opened.append((arguments, options))
        return connect(*arguments, **options)
    monkeypatch.setattr(sqlite3, "connect", open_and_note)
    assert main(["export", str(path)]) == 0
    [(arguments, options)] = opened
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        connect(*arguments, **options).execute("DELETE FROM raw_hits")


def test_export_uses_the_full_text_of_new_scans_and_names_failed_weeks(tmp_path, capsys):
    path = tmp_path / "scans.db"
    create_database(path)
    with sqlite3.connect(path) as conn:
        for accession, body, excerpt in [(SUPPLY, "x" * 400 + " a Supply Agreement", "x" * 300),
                                         (LOAN, None, "[body unavailable: index]")]:
            conn.execute(
                "INSERT INTO raw_hits (scan_week, scan_date, accession_number, cik, ticker, company_name, filing_type, "
                "filed_date, items, body_text, body_excerpt, fetch_status) VALUES ('2026-W40', '2026-10-05', ?, '1', "
                "'T', 'Test', '8-K', '2026-09-29', '[\"1.01\"]', ?, ?, 'success')", (accession, body, excerpt))
        conn.execute("INSERT INTO weekly_scans VALUES ('2026-W41', '2026-10-12', 0, 0, 0, 0, 0, 0, NULL, 'failed', 1, NULL)")
    assert main(["export", str(path)]) == 0
    out, err = capsys.readouterr()
    assert [(r["reason"], r["text_scope"], r["logged_decision"]) for r in map(json.loads, out.splitlines())] == [
        ("commercial_tag", "full_text", None), ("text_unavailable", "none", None)]
    assert "2026-W41 (failed)" in err


def test_export_refuses_other_files(tmp_path, capsys):
    assert main(["export", str(tmp_path / "missing.db")]) == 2
    assert not (tmp_path / "missing.db").exists()
    assert main(["export", str(NEXALIN)]) == 2
    assert "not a scan database" in capsys.readouterr().err


@pytest.mark.parametrize("damage, column", [
    ("UPDATE raw_hits SET cik = 'abc' WHERE id = 5", "cik"),
    ("UPDATE raw_hits SET cik = x'31' WHERE id = 5", "cik"),
    ("UPDATE raw_hits SET body_excerpt = x'fffe' WHERE id = 5", "body_excerpt"),
    ("UPDATE raw_hits SET company_name = x'41' WHERE id = 5", "company_name"),
    ("UPDATE triage_decisions SET rejection_label = x'41'", "rejection_label"),
    ("ALTER TABLE raw_hits RENAME COLUMN ticker TO symbol", "ticker"),
])
def test_export_names_the_damage_in_a_database(tmp_path, capsys, damage, column):
    path = tmp_path / "damaged.db"
    path.write_bytes(LOG.read_bytes())
    with sqlite3.connect(path) as conn:
        conn.execute(damage)
    assert main(["export", str(path)]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert str(path) in err and column in err


def test_a_reader_may_stop_early():
    with subprocess.Popen([sys.executable, "-c", "import sys; from harbinger.cli import main; sys.exit(main())",
                           "export", str(LOG)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        assert json.loads(process.stdout.readline())["schema_version"] == 1
        process.stdout.close()
        assert process.stderr.read() == ""
    assert process.returncode == 0
