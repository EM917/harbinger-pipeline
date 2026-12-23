#!/usr/bin/env python3
"""
init_funnel_log.py - create an empty scan database from data/funnel_schema.sql.

run_weekly_scan.py creates its database by itself, so this command is only
needed to prepare one in advance. It never overwrites an existing file.

CLI:
    python scripts/init_funnel_log.py
    python scripts/init_funnel_log.py --db-path /alt/path.db
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO_ROOT / "data" / "funnel_schema.sql"
SCHEMA_VERSION = 3  # as in the last line of the schema

# New scans go here (gitignored). data/funnel_log.db is the committed record of
# the first twelve scans and is only ever read.
DEFAULT_DB_PATH = REPO_ROOT / "data" / "scans.db"


def create_database(db_path: Path) -> None:
    """Create db_path with the current schema. Raises FileExistsError if it exists.

    The file is made in a temporary folder next to its place and gets its name when it is
    complete. So a run that is stopped in here does not leave a database without tables, which
    the next run would refuse. os.link() never replaces a file: if several runs start at the
    same moment, one makes the database and the others get FileExistsError. A disk without hard
    links, such as a USB stick with exFAT, cannot promise that, so do not start several there."""
    if db_path.exists():
        raise FileExistsError(f"database already exists at {db_path}; refusing to overwrite")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="_tmp_", suffix=".db", dir=db_path.parent) as folder:
        unfinished = Path(folder, db_path.name)
        conn = sqlite3.connect(str(unfinished))
        try:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            conn.commit()
        finally:
            conn.close()
        try:
            os.link(unfinished, db_path)
        except FileExistsError:
            raise
        except OSError:
            if db_path.exists():
                raise FileExistsError(f"database already exists at {db_path}; refusing to overwrite") from None
            unfinished.rename(db_path)


def is_scan_database(db_path: Path) -> bool:
    """Whether an existing file was created with the current schema. The file is not changed.

    Raises sqlite3.Error if that is not known, for example while another program locks it."""
    try:
        # Not opened read-only: after a power cut in the middle of a write, SQLite has to
        # undo that write before anything can be read.
        conn = sqlite3.connect(f"{db_path.as_uri()}?mode=rw", uri=True)
        try:
            return conn.execute(  # other programs number their files too, so look for a table as well
                "SELECT 1 FROM sqlite_master, pragma_user_version WHERE name = 'scan_runs' AND user_version = ?",
                (SCHEMA_VERSION,),
            ).fetchone() is not None
        finally:
            conn.close()
    except sqlite3.DatabaseError as e:
        if e.sqlite_errorcode == sqlite3.SQLITE_NOTADB:
            return False
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an empty scan database.")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH),
                        help=f"SQLite file to create. Default: {DEFAULT_DB_PATH}")
    args = parser.parse_args()
    db_path = Path(args.db_path).resolve()
    try:
        create_database(db_path)
    except FileExistsError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"Database created: {db_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
