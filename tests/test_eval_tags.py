"""The label sheet and the score: only rows confirmed by a named person count."""

from __future__ import annotations

import csv
import sqlite3

import pytest

import eval_tags
from harbinger.rule_engine import find_tags
from init_funnel_log import create_database

BODIES = {
    "0000000001-26-000001": "The Company entered into a Supply Agreement and a License Agreement.",
    "0000000001-26-000002": "The Company entered into a Credit Agreement.",
    "0000000001-26-000003": "The Company entered into a Supply Agreement. It has a Credit Agreement.",
}


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "scan.db"
    create_database(path)
    with sqlite3.connect(path) as conn:
        for accession, body in BODIES.items():
            conn.execute(
                "INSERT INTO raw_hits (scan_week, scan_date, accession_number, cik, ticker, company_name, filing_type, "
                "filed_date, items, body_text, fetch_status) VALUES ('2026-W40', '2026-10-05', ?, '1', 'T', 'Test', "
                "'8-K', '2026-09-29', '[\"1.01\"]', ?, 'success')", (accession, body))
    return path


def confirm(sheet, labels):
    rows = eval_tags.read_labels(sheet)
    for r in rows:
        r["confirmed_tags"], r["confirmed_by"] = labels.get(r["accession"], ("", ""))
    with sheet.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, eval_tags.COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def test_suggestions_are_marked_as_machine_made_and_unconfirmed(db, tmp_path):
    sheet = tmp_path / "labels.csv"
    assert eval_tags.build(db, sheet) == 0
    rows = {r["accession"]: r for r in eval_tags.read_labels(sheet)}
    assert set(rows) == set(BODIES)
    first = rows["0000000001-26-000001"]
    assert first["suggested_tags"] == "supply; license"
    assert first["evidence"] == "[supply, license] " + BODIES["0000000001-26-000001"]
    assert all(r["suggested_by"].startswith("machine") for r in rows.values())
    assert all(r["confirmed_tags"] == r["confirmed_by"] == "" for r in rows.values())


def test_no_score_without_confirmed_rows(db, tmp_path, capsys):
    sheet = tmp_path / "labels.csv"
    eval_tags.build(db, sheet)
    capsys.readouterr()
    assert eval_tags.score(db, sheet) == 1
    out = capsys.readouterr()
    assert "nothing to score" in out.err
    assert "precision" not in out.out


def test_score_uses_confirmed_rows_only(db, tmp_path, capsys):
    sheet = tmp_path / "labels.csv"
    eval_tags.build(db, sheet)
    # Row 1: the tagger's "license" is wrong and "manufacturing" was missed. Row 2 is not confirmed.
    # Row 3: the loan is only a mention, so the person leaves "debt" out.
    confirm(sheet, {"0000000001-26-000001": ("supply; manufacturing", "Ann"),
                    "0000000001-26-000003": ("supply", "Ben")})
    capsys.readouterr()
    assert eval_tags.score(db, sheet) == 0
    out = capsys.readouterr().out
    table = {line.split()[0]: line.split()[1:] for line in out.splitlines() if line.startswith("  ")}
    assert "Ann (1)" in out and "Ben (1)" in out
    assert "2 filings, full text" in out
    assert table["supply"] == ["2", "0", "0", "1.00", "1.00"]
    assert table["license"] == ["0", "1", "0", "0.00", "n/a"]
    assert table["manufacturing"] == ["0", "0", "1", "n/a", "0.00"]
    assert table["debt"] == ["0", "1", "0", "0.00", "n/a"]
    assert table["surfaced"] == ["2", "0", "0", "1.00", "1.00"]


@pytest.mark.parametrize("cells, message", [
    (("supply", ""), "confirmed_by is empty"),
    (("", "Ann"), "confirmed_tags must be"),
    (("suply", "Ann"), "confirmed_tags must be"),
])
def test_half_filled_rows_are_an_error(db, tmp_path, capsys, cells, message):
    sheet = tmp_path / "labels.csv"
    eval_tags.build(db, sheet)
    confirm(sheet, {"0000000001-26-000001": cells})
    assert eval_tags.score(db, sheet) == 1
    assert message in capsys.readouterr().err


def test_rebuilding_keeps_confirmed_labels(db, tmp_path):
    sheet = tmp_path / "labels.csv"
    eval_tags.build(db, sheet)
    confirm(sheet, {"0000000001-26-000002": ("none", "Ann")})
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM raw_hits WHERE accession_number = '0000000001-26-000002'")
    eval_tags.build(db, sheet)
    kept = [r for r in eval_tags.read_labels(sheet) if r["confirmed_by"]]
    assert [(r["accession"], r["confirmed_tags"]) for r in kept] == [("0000000001-26-000002", "none")]


def test_the_committed_sheet_matches_the_current_rules():
    filings = eval_tags.load_filings(eval_tags.DEFAULT_DB)
    rows = {r["accession"]: r for r in eval_tags.read_labels(eval_tags.DEFAULT_LABELS)}
    assert set(rows) == set(filings)
    stale = [a for a, r in rows.items()
             if r["suggested_tags"] != ("; ".join(t.tag for t in find_tags(filings[a]["text"])) or "none")]
    assert stale == [], "run: python scripts/eval_tags.py build"
    assert all(r["suggested_by"].startswith("machine") for r in rows.values())
