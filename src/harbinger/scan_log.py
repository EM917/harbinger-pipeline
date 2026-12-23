"""Read the filings and decisions stored in a scan database, old or new."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from pathlib import Path

from harbinger.records import FULL_TEXT, NO_TEXT, OPENING_LINES, Agreement, LoggedDecision, agreement
from harbinger.sec import UsageError


def stored_text(filing: Mapping) -> tuple[str | None, str]:
    """The best text stored for a row of raw_hits, and how much of the filing it is."""
    if filing.get("body_text"):  # the oldest databases do not have this column
        return filing["body_text"], FULL_TEXT
    excerpt = filing["body_excerpt"]
    if excerpt and not excerpt.startswith("["):  # "[...]" is an error note, not filing text
        return excerpt, OPENING_LINES
    return None, NO_TEXT


def read_log(path: Path) -> tuple[list[Agreement], dict[str, str]]:
    """Every stored filing, oldest first, and the status of each week that has gaps.

    The stored text is classified again with the current rules. What the database
    says is kept next to it as logged_decision. The file is opened read-only.
    """
    if not path.is_file():
        raise UsageError(f"there is no file {path}")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT raw_hits.*, is_candidate, rejection_label, triage_method "
            "FROM raw_hits LEFT JOIN triage_decisions USING (accession_number) ORDER BY filed_date, accession_number"
        )]
        gaps = dict(tuple(r) for r in conn.execute(
            "SELECT scan_week, scan_status FROM weekly_scans WHERE scan_status != 'success' ORDER BY scan_week"
        ))
    except sqlite3.DatabaseError as e:
        raise UsageError(f"{path} is not a scan database: {e}") from e
    finally:
        conn.close()
    records = []
    for row in rows:
        text, scope = stored_text(row)
        decision = row["triage_method"] and LoggedDecision(
            surfaced=bool(row["is_candidate"]), label=row["rejection_label"], method=row["triage_method"])
        records.append(agreement(
            text, scope, row["cik"], row["accession_number"], company=row["company_name"], ticker=row["ticker"],
            form=row["filing_type"], filed_date=row["filed_date"], logged_decision=decision,
        ))
    return records, gaps
