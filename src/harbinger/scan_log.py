"""Read the filings and decisions stored in a scan database, old or new."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections.abc import Mapping
from pathlib import Path

from harbinger.records import FULL_TEXT, NO_TEXT, OPENING_LINES, Agreement, LoggedDecision, agreement
from harbinger.sec import UsageError, item_codes

REQUIRED = ("accession_number", "company_name", "filing_type", "filed_date")
OPTIONAL = ("ticker", "body_text", "body_excerpt", "rejection_label", "triage_method")


def stored_text(filing: Mapping) -> tuple[str | None, str]:
    """The best text stored for a row of raw_hits, and how much of the filing it is."""
    if filing.get("body_text"):  # the oldest databases do not have this column
        return filing["body_text"], FULL_TEXT
    excerpt = filing["body_excerpt"]
    if excerpt and not excerpt.startswith("["):  # "[...]" is an error note, not filing text
        return excerpt, OPENING_LINES
    return None, NO_TEXT


def _check(filing: Mapping, path: Path) -> None:
    """SQLite accepts any type of value in any column, so a damaged database can hold others than text."""
    wrong = [c for c in REQUIRED if not isinstance(filing[c], str)]
    wrong += [c for c in OPTIONAL if not isinstance(filing.get(c), str | None)]
    if not re.fullmatch("[0-9]{1,10}", str(filing["cik"])):
        wrong.append("cik")
    if wrong:
        raise UsageError(f"{path} is damaged: filing {filing['accession_number']!r} has a wrong {', '.join(wrong)}")


def _items(stored: object) -> tuple[str, ...]:
    """The item codes, which the database keeps as a JSON list. Empty if they cannot be read."""
    try:
        return item_codes({"items": json.loads(stored)})
    except (TypeError, ValueError):
        return ()


def read_log(path: Path) -> tuple[list[Agreement], dict[str, str]]:
    """Every stored filing, oldest first, and the status of each week that has gaps.

    The stored text is classified again with the current rules. What the database
    says is kept next to it as logged_decision. The file is opened read-only.
    """
    if not os.path.isfile(path):
        raise UsageError(f"no file found at {path}")
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as e:
        raise UsageError(f"{path} cannot be read: {e}") from e
    conn.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT accession_number, company_name, cik, ticker, filing_type, filed_date, body_excerpt, "
            "raw_hits.*, is_candidate, rejection_label, triage_method "
            "FROM raw_hits LEFT JOIN triage_decisions USING (accession_number) ORDER BY filed_date, accession_number"
        )]
        gaps = dict(tuple(r) for r in conn.execute(
            "SELECT scan_week, scan_status FROM weekly_scans WHERE scan_status != 'success' ORDER BY scan_week"
        ))
    except sqlite3.DatabaseError as e:
        code = getattr(e, "sqlite_errorcode", None)  # Python's own errors have none, such as a text that is not UTF-8
        if code == sqlite3.SQLITE_READONLY_ROLLBACK:
            raise UsageError(f"{path} was left in the middle of a write, for example by a power cut. To repair it, start "
                             "scripts/run_weekly_scan.py once with this file as --db-path. A dry run is enough") from e
        other_file = code in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_ERROR)  # not SQLite, or without the tables
        raise UsageError(f"{path} {'is not a scan database' if other_file else 'cannot be read'}: {e}") from e
    finally:
        conn.close()
    records = []
    for row in rows:
        _check(row, path)
        text, scope = stored_text(row)
        decision = row["triage_method"] and LoggedDecision(
            surfaced=bool(row["is_candidate"]), label=row["rejection_label"], method=row["triage_method"])
        records.append(agreement(
            text, scope, row["cik"], row["accession_number"], company=row["company_name"], ticker=row["ticker"],
            form=row["filing_type"], filed_date=row["filed_date"], items=_items(row.get("items")),
            logged_decision=decision,
        ))
    return records, gaps
