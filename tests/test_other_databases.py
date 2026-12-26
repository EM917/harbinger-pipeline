"""A script that gets the wrong database says so and changes nothing."""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

import eval_tags
import fetch_market_cap
from harbinger.cli import main as harbinger
from init_funnel_log import SCHEMA_VERSION, create_database

COMMITTED_LOG = Path(__file__).resolve().parent.parent / "data" / "funnel_log.db"


@pytest.fixture
def backfill(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch_market_cap, "_fetch_yf_market_cap_mm", lambda ticker: (123.0, "test"))

    def run(db_path):
        monkeypatch.setattr(sys, "argv", ["fetch_market_cap.py", "--from-db", "--db-path", str(db_path),
                                          "--cache-path", str(tmp_path / "caps.json")])
        return fetch_market_cap.main()

    return run


@pytest.fixture(params=["committed log", "version 1", "version 2", "other tables", "text file", "empty file"])
def wrong_database(request, tmp_path):
    path = tmp_path / "wrong.db"
    if request.param == "committed log":
        shutil.copy(COMMITTED_LOG, path)
    elif request.param.startswith("version"):  # the same tables; the schema says what is different
        create_database(path)
        with sqlite3.connect(path) as conn:
            conn.execute(f"PRAGMA user_version = {0 if request.param == 'version 1' else 2}")
    elif request.param == "other tables":
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE other (x)")
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    else:
        path.write_text("These are only words. " * 100 if request.param == "text file" else "")
    return path


def test_the_weekly_scan_refuses_other_databases(edgar, scan, wrong_database, capsys):
    before = wrong_database.read_bytes()
    with pytest.raises(SystemExit) as stop:
        scan("--week", "2026-W40", "--db-path", str(wrong_database))
    assert stop.value.code == 2
    assert "nothing was changed" in capsys.readouterr().err
    assert edgar.search_calls == 0
    assert wrong_database.read_bytes() == before


def test_the_market_cap_backfill_refuses_other_databases(backfill, wrong_database, capsys):
    before = wrong_database.read_bytes()
    assert backfill(wrong_database) == 1
    assert "nothing was changed" in capsys.readouterr().err
    assert wrong_database.read_bytes() == before


@pytest.fixture
def damaged_database(tmp_path):
    path = tmp_path / "damaged.db"
    create_database(path)
    content = path.read_bytes()
    path.write_bytes(content[:100] + b"\xff" * 3000 + content[3100:])  # the header is good
    return path


def test_other_problems_with_a_database_have_their_own_text(edgar, scan, backfill, damaged_database, capsys):
    before = damaged_database.read_bytes()
    with pytest.raises(SystemExit) as stop:
        scan("--week", "2026-W40", "--db-path", str(damaged_database))
    assert stop.value.code == 2
    assert backfill(damaged_database) == 1
    assert harbinger(["export", str(damaged_database)]) == 2
    err = capsys.readouterr().err
    assert err.count("cannot be read: database disk image is malformed") == 3
    assert "not made by this version" not in err and "not a scan database" not in err
    assert damaged_database.read_bytes() == before


def test_a_database_that_cannot_be_written_stops_the_scan_before_any_request(edgar, scan, tmp_path, capsys):
    path = tmp_path / "locked.db"
    create_database(path)
    path.chmod(0o444)
    if os.access(path, os.W_OK):
        pytest.skip("this user can write every file")
    with pytest.raises(SystemExit) as stop:
        scan("--week", "2026-W40", "--db-path", str(path))
    assert stop.value.code == 2
    assert f"{path} cannot be written: attempt to write a readonly database" in capsys.readouterr().err
    assert edgar.search_calls == 0


def test_a_new_database_in_a_folder_that_cannot_be_written_stops_the_scan(edgar, scan, tmp_path, capsys):
    folder = tmp_path / "locked"
    folder.mkdir(mode=0o555)
    if os.access(folder, os.W_OK):
        pytest.skip("this user can write every folder")
    with pytest.raises(SystemExit) as stop:
        scan("--week", "2026-W40", "--db-path", str(folder / "scan.db"))
    assert stop.value.code == 2
    assert "scan.db cannot be written: " in capsys.readouterr().err
    assert edgar.search_calls == 0


def test_the_market_cap_backfill_fills_a_scan_database(backfill, tmp_path):
    path = tmp_path / "scan.db"
    create_database(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO raw_hits (scan_week, scan_date, accession_number, cik, ticker, company_name, "
                     "filing_type, filed_date, items, fetch_status) VALUES ('2026-W40', '2026-10-05', 'x', '1', 'T', "
                     "'Test', '8-K', '2026-09-29', '[]', 'success')")
    assert backfill(path) == 0
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT market_cap_millions FROM raw_hits").fetchall() == [(123.0,)]


@pytest.mark.parametrize("command", ["build", "score"])
@pytest.mark.parametrize("name, content", [("missing.db", None), ("text.db", "These are only words. " * 100)])
def test_the_label_sheet_needs_a_readable_database(monkeypatch, tmp_path, capsys, command, name, content):
    if content:
        (tmp_path / name).write_text(content)
    labels = tmp_path / "labels.csv"
    if command == "score":
        labels.write_text("accession,confirmed_tags,confirmed_by\nx,supply,Ann\n")
    monkeypatch.setattr(sys, "argv", ["eval_tags.py", command, "--db", str(tmp_path / name), "--labels", str(labels)])
    assert eval_tags.main() == 1
    assert name in capsys.readouterr().err
    assert labels.exists() == (command == "score")
