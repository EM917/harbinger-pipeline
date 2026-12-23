#!/usr/bin/env python3
"""
run_weekly_scan.py - scan one week of 8-K filings and store what each one contains.

For every Item 1.01 filing in the week from a watched industry (SIC code):

    1. find it with EDGAR full-text search                       [network]
    2. fetch the full text of the filing                         [network]
    3. tag the agreement types and decide (rule_engine.triage)   [no network]
    4. if surfaced, also fetch its press releases (Exhibit 99)   [network]
    5. store the filing, its tags and the decision in SQLite

What the runner promises:

- A run is stored as failed when it starts, and only a run that gets to its end
  changes that. So an outage, Ctrl-C, a crash or a power cut leaves a failed week,
  never a missing one and never a week with no filings. Run the same command again:
  it skips the filings already stored.
- The number of different hits is compared with the total that EDGAR reports. If
  hits are still missing after three passes over all pages, the run has failed.
  A search with more than 1000 hits is read up to there, and the week is partial.
- If SEC refuses a request (HTTP 403 or 429, also after the retries), the run stops
  as failed and does not ask for the other filings.
- Any other filing whose text could not be fetched is surfaced, not dropped, and
  the week is marked partial.
- A hit without a ticker and CIK cannot go into raw_hits. It is kept with its
  full search result in meta_unparseable_hits, and the week is marked partial.
- The tagger reads the filing itself, never the 300-character excerpt. Press
  releases are stored for the reader and do not change the decision.
- There is no market-cap limit unless --max-market-cap-mm is given. With a limit,
  a filing whose market cap is unknown is still surfaced.

Search uses the phrase "Item 1.01" and then checks each filing's own item list. A
hit without an item list is kept and read. A hit without a SIC code belongs to no
watched industry; the week's notes say how many there were (no_sic).
EDGAR's items= parameter returned stale answers in May 2026; the details are in
edgar_monitor.py.

Only days that have ended (US/Eastern) can be scanned. The status of a week is
worked out from all of its runs and stored filings:

    failed   a run did not finish, and later complete runs do not cover its days
    partial  a day from Monday to Friday has no complete run, a search was cut off at
             1000 hits, the text of a filing is missing, or a hit has no ticker or CIK
    success  none of these

A complete run listed every filing of its days. It covers another run only if it
asked for at least the same items and SIC codes. Several runs can cover a week
together, so split a week with more than 1000 hits by date; see the last two examples.

A partial or finished week is not scanned again without --allow-rescan. Filings
already stored are skipped, except those without their text: they are fetched again,
and the text, tags and decision are replaced.

Some texts can never be fetched, for example when the main document is not HTML. Read
such a filing on sec.gov and store your decision in triage_decisions, with
manual_override = 1. A filing with that mark counts as read. A scan does not fetch or
change it again, also when its text is missing. The week's status is worked out again
by the next run, so start one with --allow-rescan.

Exit status: 0 the run got to its end (the week can still be partial), 1 it failed,
2 the request has to change and nothing was sent, 130 stopped with Ctrl-C. A database
that this version of the script did not make is such a request; the file stays as it is.

CLI:
    python scripts/run_weekly_scan.py --week 2026-W22              # dry run: prints the plan
    python scripts/run_weekly_scan.py --week 2026-W22 --execute    # needs EDGAR_USER_AGENT
    python scripts/run_weekly_scan.py --week 2026-W22 --max-market-cap-mm 5000 --execute
    python scripts/run_weekly_scan.py --start-date 2026-05-25 --end-date 2026-05-28 --execute
    python scripts/run_weekly_scan.py --start-date 2026-05-29 --end-date 2026-05-31 \\
        --allow-rescan --execute
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import requests  # noqa: E402
from bs4 import BeautifulSoup  # noqa: E402

from harbinger.rule_engine import OVER_MARKET_CAP, TRIAGE_METHOD, triage  # noqa: E402
from harbinger.sec import EdgarSearchError, MissingContactError, edgar_user_agent  # noqa: E402

from edgar_monitor import (  # noqa: E402
    NY_TZ,
    PAGINATION_MAX_HITS,
    SEC_RATE_LIMIT_SLEEP,
    _http_get_with_retries,
    _refuse,
    extract_item_section,
    fetch_document_body,
    fetch_filing_index,
    fetch_item_hits,
    filter_by_sic,
    load_config,
    parse_display_name,
    parse_item_codes,
    parse_sic_codes,
)
from fetch_market_cap import _load_cache, _save_cache, get_market_cap_mm  # noqa: E402
from init_funnel_log import DEFAULT_DB_PATH, create_database, is_scan_database  # noqa: E402

DEFAULT_CACHE = REPO_ROOT / "data" / "market_cap_cache.json"
DEFAULT_CONFIG = "config/sic_filters.yaml"
LOG_DIR = REPO_ROOT / "signals" / "cache"

RUNNER_TAG = "run_weekly_scan v2"
DEFAULT_ITEMS = "1.01"

# Press releases (Exhibit 99): at most this many per filing. A
# filing rarely carries more than 2-3 EX-99.* docs; overflow is logged and
# noted inside the stored text (no silent cap).
EXHIBIT_99_MAX_DOCS = 3
EX99_NONE_NOTE = "no EX-99 exhibit in filing index"

_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")


# ---------------------------------------------------------------------------
# Checking the request
# ---------------------------------------------------------------------------

def week_to_range(week: str) -> tuple[str, str]:
    """ISO week label 'YYYY-WNN' -> (monday_iso, sunday_iso).

    Note: the W21 baseline scan used a Sat-Fri window (2026-05-16..22); the
    runner standardizes on ISO Mon..Sun going forward. The 2026-05-23/24 gap
    between the two conventions is a weekend (no EDGAR dissemination).
    """
    m = _WEEK_RE.match(week)
    if not m:
        raise ValueError(f"invalid week label {week!r} (expected YYYY-WNN, e.g. 2026-W22)")
    y, w = int(m.group(1)), int(m.group(2))
    monday = date.fromisocalendar(y, w, 1)  # raises ValueError on bad week number
    sunday = date.fromisocalendar(y, w, 7)
    return monday.isoformat(), sunday.isoformat()


def resolve_window(args) -> tuple[str, str, str]:
    """Returns (scan_week, start_date, end_date). Exits 2 on invalid combos."""
    if args.week and (args.start_date or args.end_date):
        _refuse("--week and --start-date/--end-date are mutually exclusive")
    try:
        if args.week:
            scan_week = args.week
            start, end = week_to_range(args.week)
        elif args.start_date and args.end_date:
            d_start, d_end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
            start, end = d_start.isoformat(), d_end.isoformat()
            if start > end:
                _refuse("--start-date is after --end-date")
            (sy, sw, _), (ey, ew, _) = d_start.isocalendar(), d_end.isocalendar()
            if args.scan_week:
                scan_week = args.scan_week
                monday, sunday = week_to_range(scan_week)
                if end < monday or start > sunday:
                    _refuse(f"{start}..{end} has no day of {scan_week} ({monday}..{sunday})")
            elif (sy, sw) != (ey, ew):
                _refuse("date range spans multiple ISO weeks; pass --scan-week to label the "
                        "weekly_scans row explicitly (chunked-backfill pattern)")
            else:
                scan_week = f"{sy}-W{sw:02d}"
        else:
            _refuse("provide --week, or --start-date and --end-date together")
    except ValueError as e:
        _refuse(str(e))
    today = datetime.now(NY_TZ).date().isoformat()
    if end >= today:
        _refuse(f"{end} is not over yet (today is {today}, US/Eastern), so filings would be missing. "
                f"Scan days that have ended")
    return scan_week, start, end


# ---------------------------------------------------------------------------
# Logging (edgar_monitor pattern; own filename + logger name)
# ---------------------------------------------------------------------------

def setup_logging(log_dir: Path, run_ts_utc_compact: str) -> tuple[logging.Logger, Path]:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"run_weekly_scan_{run_ts_utc_compact}.log"

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    main_log = logging.getLogger("run_weekly_scan")
    main_log.setLevel(logging.INFO)
    main_log.handlers.clear()

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    main_log.addHandler(console)

    fh = logging.FileHandler(log_path, mode="w", encoding="utf-8")
    fh.setFormatter(fmt)
    main_log.addHandler(fh)

    return main_log, log_path


# ---------------------------------------------------------------------------
# weekly_scans recompute (db-derived stages are authoritative + dupe-safe)
# ---------------------------------------------------------------------------

def recompute_week(conn: sqlite3.Connection, scan_week: str) -> dict:
    sic_match, parsed = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(CASE WHEN fetch_status != 'failed' THEN 1 ELSE 0 END), 0) "
        "FROM raw_hits WHERE scan_week = ?",
        (scan_week,),
    ).fetchone()
    rows = conn.execute(
        """
        SELECT t.rejection_label, t.is_candidate, COUNT(*)
        FROM triage_decisions t
        JOIN raw_hits r ON r.accession_number = t.accession_number
        WHERE r.scan_week = ?
        GROUP BY t.rejection_label, t.is_candidate
        """,
        (scan_week,),
    ).fetchall()
    triaged = sum(c for _, _, c in rows)
    candidates = sum(c for _, isc, c in rows if isc)
    dist: dict[str, int] = {}
    for label, _, c in rows:
        if label:
            dist[label] = dist.get(label, 0) + c
    cap_match = triaged - dist.get(OVER_MARKET_CAP, 0)
    return {
        "sic_match_count": sic_match,
        "parsed_count": parsed,
        "triaged_count": triaged,
        "candidate_count": candidates,
        "cap_match_count": cap_match,
        "rejection_distribution": dist,
    }


def _days(start: str, end: str) -> set[str]:
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    return {(first + timedelta(n)).isoformat() for n in range((last - first).days + 1)}


def week_status(conn: sqlite3.Connection, scan_week: str) -> tuple[str, list[str]]:
    """The status of a week and what it lacks, from all of its runs and stored filings.

    A run without an error listed every filing of its days. The days of a failed run,
    or of one cut off at the 1000-hit cap, stay open until later runs without an error
    cover them, for at least the same items and SIC codes. Several runs can do that
    together. So one good run on Thursday cannot hide a failed search on Monday.
    """
    runs = [
        (_days(start, end), set(json.loads(items)), set(json.loads(sics)), status, error)
        for start, end, items, sics, status, error in conn.execute(
            "SELECT start_date, end_date, items, sic_codes, run_status, error FROM scan_runs "
            "WHERE scan_week = ? ORDER BY id",
            (scan_week,),
        )
    ]

    def not_covered(days: set[str], items: set[str], sics: set[str], by: list[tuple]) -> set[str]:
        return days.difference(*(d for d, it, sc, _, error in by if error is None and it >= items and sc >= sics))

    monday, sunday = week_to_range(scan_week)
    weekdays = _days(monday, (date.fromisoformat(monday) + timedelta(4)).isoformat())
    failed, cut_off, not_scanned = set(), set(), set()
    for i, (days, items, sics, status, error) in enumerate(runs):
        if error is not None:
            (failed if status == "failed" else cut_off).update(not_covered(days, items, sics, runs[i + 1:]))
        not_scanned |= not_covered(weekdays, items, sics, runs)
    # By date as well: a run for another week whose dates overlap may have stored a filing first.
    of_this_week = "(scan_week = ? OR filed_date BETWEEN ? AND ?)"
    unread, = conn.execute(  # a person has read the filings with manual_override
        f"SELECT COUNT(*) FROM raw_hits WHERE {of_this_week} AND body_text IS NULL AND accession_number NOT IN "
        "(SELECT accession_number FROM triage_decisions WHERE manual_override)", (scan_week, monday, sunday)
    ).fetchone()
    unparseable, = conn.execute(
        f"SELECT COUNT(*) FROM meta_unparseable_hits WHERE {of_this_week} "
        "AND accession_number NOT IN (SELECT accession_number FROM raw_hits)", (scan_week, monday, sunday)
    ).fetchone()
    gaps = [f"{text}: {', '.join(sorted(days))}" for text, days in (
        ("a run did not finish, and no later run covers", failed),
        (f"cut off at {PAGINATION_MAX_HITS} hits; scan fewer days at a time", cut_off),
        ("no complete scan", not_scanned - failed - cut_off),
    ) if days]
    if unread:
        gaps.append(f"the text of {unread} filings; run the week again with --allow-rescan to fetch it. If that does "
                    "not help, read them on sec.gov and set manual_override = 1 in triage_decisions before the next run")
    if unparseable:
        gaps.append(f"the ticker or CIK of {unparseable} hits; look them up in meta_unparseable_hits")
    return "failed" if failed else "partial" if gaps else "success", gaps


# ---------------------------------------------------------------------------
# Recording a run
# ---------------------------------------------------------------------------

def refresh_week(
    conn: sqlite3.Connection, scan_week: str, scan_date: str,
    note: str | None = None, duration: float | None = None,
) -> dict:
    """Work out the week's summary row again. Returns the week's figures."""
    week = recompute_week(conn, scan_week)
    week["scan_status"], week["gaps"] = week_status(conn, scan_week)
    week["raw_count"] = conn.execute(
        "SELECT COALESCE(SUM(raw_count), 0) FROM scan_runs WHERE scan_week = ?", (scan_week,)
    ).fetchone()[0]
    old = conn.execute("SELECT notes FROM weekly_scans WHERE scan_week = ?", (scan_week,)).fetchone()
    notes = " | ".join(n for n in (old and old[0], note) if n) or None
    conn.execute(
        """
        INSERT OR REPLACE INTO weekly_scans (
            scan_week, scan_date, raw_count, parsed_count, sic_match_count,
            cap_match_count, triaged_count, candidate_count,
            rejection_distribution, scan_status, scan_duration_seconds, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            scan_week, scan_date, week["raw_count"], week["parsed_count"], week["sic_match_count"],
            week["cap_match_count"], week["triaged_count"], week["candidate_count"],
            json.dumps(week["rejection_distribution"], sort_keys=True),
            week["scan_status"], duration, notes,
        ),
    )
    return week


def start_run(
    conn: sqlite3.Connection, scan_week: str, scan_date: str, start_date: str, end_date: str,
    items: list[str], sic_set: set[str],
) -> int:
    """Record a run before its first request, as failed. Only finish_run changes that, so
    a run that is killed leaves a failed week, not a missing or an old one."""
    run_id = conn.execute(
        "INSERT INTO scan_runs (scan_week, scan_date, start_date, end_date, items, sic_codes, "
        "run_status, error) VALUES (?, ?, ?, ?, ?, ?, 'failed', 'did not finish')",
        (scan_week, scan_date, start_date, end_date, json.dumps(items), json.dumps(sorted(sic_set))),
    ).lastrowid
    refresh_week(conn, scan_week, scan_date)
    conn.commit()
    return run_id


def finish_run(
    conn: sqlite3.Connection, run_id: int, run_status: str, note: str, duration: float,
    raw_count: int | None = None, error: str | None = None,
) -> dict:
    """Store how a run ended and refresh its week. Returns the week's figures."""
    conn.execute(
        "UPDATE scan_runs SET run_status = ?, raw_count = ?, error = ? WHERE id = ?",
        (run_status, raw_count, error, run_id),
    )
    scan_week, scan_date = conn.execute("SELECT scan_week, scan_date FROM scan_runs WHERE id = ?", (run_id,)).fetchone()
    week = refresh_week(conn, scan_week, scan_date, note, duration)
    conn.commit()
    return week


# ---------------------------------------------------------------------------
# Hits without a ticker or CIK
# ---------------------------------------------------------------------------

def record_unparseable_hit(
    conn: sqlite3.Connection,
    scan_week: str,
    scan_date: str,
    adsh: str,
    trigger_item: str,
    src: dict,
    reason: str,
) -> bool:
    """Persist a SIC-matched hit whose FTS metadata could not be parsed into a
    (ticker, CIK) pair — so raw_hits (ticker/cik NOT NULL) cannot hold it.

    These hits used to be dropped silently: only a weekly_scans.notes count
    survived (weeks W23, W24 and W25). This writes the accession + every available raw field, plus the
    full FTS _source as JSON, so the hit is fully recoverable. Idempotent by
    accession (INSERT OR IGNORE): overlapping rescan chunks never duplicate rows.

    Does NOT touch raw_hits / triage_decisions / weekly_scans, and does NOT emit
    the DEPRECATED 'unparseable' triage label — this is a separate side table.

    Returns True iff a new row was inserted (False = accession already recorded).
    """
    display = (src.get("display_names") or [""])[0]
    ticker, _company, cik_dn = parse_display_name(display)
    ciks = src.get("ciks", [])
    cik = ciks[0] if ciks else cik_dn
    sics = src.get("sics", [])
    filing_type = src.get("file_type") or (src.get("root_forms") or ["8-K"])[0]
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO meta_unparseable_hits (
            scan_week, scan_date, accession_number, trigger_item, ticker, cik,
            display_name, sic_code, filing_type, filed_date, items,
            raw_source_json, reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            scan_week, scan_date, adsh, trigger_item, ticker, cik,
            display or None, sics[0] if sics else None, filing_type,
            src.get("file_date") or None, json.dumps(src.get("items", [])),
            json.dumps(src, sort_keys=True), reason,
        ),
    )
    return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Press releases (Exhibit 99) — surfaced filings only
# ---------------------------------------------------------------------------

def extract_exhibit99_entries(index_html: bytes | str) -> list[tuple[str, str]]:
    """Parse a filing-index HTML page; return [(type, filename)] for every
    Document Format Files row whose TYPE cell starts with 'EX-99'
    (case-insensitive), in table order.

    The locator matches the index's Type column, not the filename. An earlier
    filename pattern found no exhibit in the BLZE 8-K (0001628280-26-044804),
    whose press release is named 'ex991backblazecoreweavepre.htm', although its
    Type cell says 'EX-99.1'. Row shape (>=5 cells,
    Document=cells[2], Type=cells[3]) and the trailing-' iXBRL' strip mirror
    edgar_monitor.fetch_filing_index.
    """
    soup = BeautifulSoup(index_html, "lxml")
    entries: list[tuple[str, str]] = []
    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        if len(cells) < 5:
            continue
        ftype = cells[3].strip()
        if not ftype.upper().startswith("EX-99"):
            continue
        fname = re.sub(r"\s*iXBRL\s*$", "", cells[2]).strip()
        if fname:
            entries.append((ftype, fname))
    return entries


def fetch_exhibit_99_text(
    cik: str, adsh: str, session: requests.Session, log: logging.Logger,
) -> tuple[str | None, str]:
    """Fetch + clean the EX-99.* documents of one filing. Returns (text, note);
    text is None on no-EX-99 / total failure, with the reason in note.

    Called only for surfaced filings and only after the decision, so no outcome
    here can change it. Multiple EX-99 docs are concatenated under
    '[EX-99.N filename]' headers, capped at EXHIBIT_99_MAX_DOCS (overflow
    logged + noted in the stored text). Text is FULL cleaned exhibit text
    (fetch_document_body pipeline), never a truncated excerpt.
    """
    try:
        cik_int = str(int(cik))
    except (ValueError, TypeError):
        return None, f"EX-99 skipped: invalid cik {cik!r}"
    accession_no_dashes = adsh.replace("-", "")
    url = (
        f"https://www.sec.gov/Archives/edgar/data/{cik_int}/"
        f"{accession_no_dashes}/{adsh}-index.htm"
    )
    r = _http_get_with_retries(session, url, None, log)
    time.sleep(SEC_RATE_LIMIT_SLEEP)
    if r is None:
        return None, "EX-99 index fetch failed"
    try:
        entries = extract_exhibit99_entries(r.content)
    except Exception as e:
        return None, f"EX-99 index parse failed: {e}"
    if not entries:
        return None, EX99_NONE_NOTE

    dropped = entries[EXHIBIT_99_MAX_DOCS:]
    entries = entries[:EXHIBIT_99_MAX_DOCS]
    if dropped:
        log.warning(
            f"  {adsh}: {len(dropped)} EX-99 doc(s) beyond cap {EXHIBIT_99_MAX_DOCS} "
            f"not fetched: {[f for _, f in dropped]}"
        )
    parts: list[str] = []
    failures: list[str] = []
    for ftype, fname in entries:
        text, err = fetch_document_body(cik, adsh, fname, session, log)
        time.sleep(SEC_RATE_LIMIT_SLEEP)
        if text is None:
            failures.append(f"{ftype} {fname}: {err}")
            log.warning(f"  {adsh}: EX-99 doc fetch failed ({ftype} {fname}: {err})")
        else:
            parts.append(f"[{ftype} {fname}] {text}")
    if not parts:
        return None, f"all {len(entries)} EX-99 fetch(es) failed: {'; '.join(failures)}"
    if dropped:
        parts.append(
            f"[{len(dropped)} additional EX-99 doc(s) beyond cap {EXHIBIT_99_MAX_DOCS} "
            f"not fetched: {', '.join(f for _, f in dropped)}]"
        )
    note = f"fetched {len(parts) - (1 if dropped else 0)}/{len(entries)} EX-99 doc(s)"
    if failures:
        note += f"; failed: {'; '.join(failures)}"
    if dropped:
        note += f"; {len(dropped)} beyond cap skipped"
    return "\n\n".join(parts), note


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

    ap = argparse.ArgumentParser(
        description="Scan one week of Item 1.01 8-K filings and store the agreement types found in each."
    )
    ap.add_argument("--week", default=None,
                    help="ISO week label YYYY-WNN; scans Monday..Sunday of that week (US/Eastern dates).")
    ap.add_argument("--start-date", default=None, help="YYYY-MM-DD; pair with --end-date (chunked scans).")
    ap.add_argument("--end-date", default=None, help="YYYY-MM-DD; pair with --start-date.")
    ap.add_argument("--scan-week", default=None,
                    help="Explicit weekly_scans label for --start-date/--end-date runs (required if the "
                         "range spans multiple ISO weeks). Ignored with --week.")
    ap.add_argument("--items", default=DEFAULT_ITEMS,
                    help=f"Comma-separated 8-K item codes (default: {DEFAULT_ITEMS}). The tags were written "
                         "for Item 1.01.")
    ap.add_argument("--sic", default=None,
                    help="Comma-separated SIC codes. Default: config.default_sic_codes.")
    ap.add_argument("--config", default=DEFAULT_CONFIG,
                    help=f"Path to SIC/Item config YAML (default: {DEFAULT_CONFIG}).")
    ap.add_argument("--db-path", default=str(DEFAULT_DB_PATH),
                    help=f"SQLite file for the results; created if missing (default: {DEFAULT_DB_PATH}).")
    ap.add_argument("--max-market-cap-mm", type=float, default=None,
                    help="Hold back companies at or above this market cap, in millions of dollars. "
                         "Off by default. Looks caps up with yfinance.")
    ap.add_argument("--cache-path", default=str(DEFAULT_CACHE),
                    help="Market-cap cache JSON (gitignored).")
    ap.add_argument("--refresh-caps", action="store_true",
                    help="Ignore market-cap cache; re-fetch via yfinance.")
    ap.add_argument("--allow-rescan", action="store_true",
                    help="Permit running a scan_week that already has a weekly_scans row "
                         "(chunked backfill / recovery). Fetches the texts that are still missing. "
                         "Notes append; raw_count accumulates.")
    ap.add_argument("--execute", action="store_true",
                    help="Actually fetch + write db. Default: dry run (print plan, no HTTP, no writes).")
    args = ap.parse_args()

    scan_week, start_date, end_date = resolve_window(args)

    config_path_arg = Path(args.config)
    config_path = config_path_arg if config_path_arg.is_absolute() else REPO_ROOT / config_path_arg
    config = load_config(config_path)

    items = parse_item_codes(args.items)
    sic_set = parse_sic_codes(args.sic, config)
    if args.max_market_cap_mm is not None and not 0 < args.max_market_cap_mm < math.inf:
        _refuse("--max-market-cap-mm must be a number above 0")
    excerpt_max_chars = int(config.get("excerpt_max_chars", 300))

    db_path = Path(args.db_path).resolve()
    if db_path.exists() and not is_scan_database(db_path):
        _refuse(f"{db_path} was not made by this version of the script; nothing was changed. "
                "Use --db-path to start a new file")
    scan_date = datetime.now(NY_TZ).date().isoformat()

    def _rel(p: Path) -> str:
        try:
            return str(p.relative_to(REPO_ROOT))
        except ValueError:
            return str(p)

    # ---- Plan ----
    print("=" * 72)
    print("Weekly scan - plan")
    print("=" * 72)
    print(f"scan_week:    {scan_week}")
    print(f"Date range:   {start_date} to {end_date} (US/Eastern; scan_date={scan_date})")
    print(f"Items:        {items}")
    print(f"SIC codes:    {sorted(sic_set)}")
    print(f"DB:           {_rel(db_path)}")
    print(f"Tagging:      rule_engine.triage() on the full filing text; method={TRIAGE_METHOD}")
    if args.max_market_cap_mm is None:
        print("Market cap:   no limit")
    else:
        print(f"Market cap:   hold back companies at or above ${args.max_market_cap_mm:,.0f} million")
    if db_path.exists():
        conn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)
        row = conn.execute(
            "SELECT scan_date, raw_count, candidate_count, sic_match_count, scan_status "
            "FROM weekly_scans WHERE scan_week = ?",
            (scan_week,),
        ).fetchone()
        conn.close()
        if row:
            print(f"weekly_scans: row EXISTS for {scan_week} (status={row[4]}, scan_date={row[0]}, raw={row[1]}, "
                  f"sic_match={row[3]}, candidates={row[2]})"
                  + (" -> can be run again" if row[4] == "failed" else " -> requires --allow-rescan"))
        else:
            print(f"weekly_scans: no row for {scan_week} (fresh scan)")
    else:
        print("weekly_scans: the database does not exist yet; --execute creates it")
    print("=" * 72)

    if not args.execute:
        print("\n[dry run] No HTTP calls, no db writes. Re-run with --execute to scan.")
        return 0

    try:
        edgar_user_agent()
    except MissingContactError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    # ---- Execute ----
    t0 = time.time()
    run_ts_compact = datetime.now(timezone.utc).strftime("%Y-%m-%d-%H%M%S")
    log, log_path = setup_logging(LOG_DIR, run_ts_compact)
    log.info("==== run_weekly_scan started ====")
    log.info(f"scan_week={scan_week} range={start_date}..{end_date} items={items} sic_n={len(sic_set)}")

    if not db_path.exists():
        create_database(db_path)
        log.info(f"created {db_path}")
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON;")

    existing_week = conn.execute(
        "SELECT scan_status FROM weekly_scans WHERE scan_week = ?", (scan_week,)
    ).fetchone()
    if existing_week and existing_week[0] != "failed" and not args.allow_rescan:
        log.error(
            f"{scan_week} was already scanned (status={existing_week[0]}); pass --allow-rescan to scan it "
            f"again (notes append, raw_count accumulates)"
        )
        conn.close()
        return 1

    run_id = start_run(conn, scan_week, scan_date, start_date, end_date, items, sic_set)
    run_label = f"[{RUNNER_TAG} {scan_date} range {start_date}..{end_date} items={','.join(items)}]"
    try:
        run = scan_and_store(conn, args, scan_week, scan_date, start_date, end_date, items, sic_set,
                             excerpt_max_chars, log)
        week = finish_run(conn, run_id, run["status"], f"{run_label} {run['note']}", round(time.time() - t0, 1),
                          raw_count=run["raw_count"], error=run["error"])
    except KeyboardInterrupt:
        code, word, error = 130, "STOPPED", "stopped with Ctrl-C"
    except EdgarSearchError as e:
        code, word, error = 1, "FAILED", str(e)
        log.error(f"SCAN FAILED: {e}")
    except Exception as e:
        code, word, error = 1, "FAILED", f"{type(e).__name__}: {e}"
        log.exception("SCAN FAILED")
    else:
        conn.close()
        log.info("==== run_weekly_scan complete ====")
        print_summary(scan_week, start_date, end_date, items, run, week)
        print(f"  database:        {_rel(db_path)}")
        print(f"  log:             {_rel(log_path)}")
        return 0
    conn.rollback()  # a half-stored filing; the finished ones are committed
    finish_run(conn, run_id, "failed", f"{run_label} {word}: {error}", round(time.time() - t0, 1), error=error)
    conn.close()
    print()
    print(f"{word}: the scan of {scan_week} did not finish. This is not an empty week. "
          f"Run the same command again to complete it.", file=sys.stderr)
    return code


def scan_and_store(
    conn: sqlite3.Connection, args: argparse.Namespace, scan_week: str, scan_date: str, start_date: str,
    end_date: str, items: list[str], sic_set: set[str], excerpt_max_chars: int, log: logging.Logger,
) -> dict:
    """Search, then read, tag and store each filing. Returns the figures of this run.

    Raises EdgarSearchError if the search did not finish or SEC refuses to give the
    filings. The ones stored before that stay, and the next run skips them.
    """
    cache_path = Path(args.cache_path).resolve()
    cap_cache = _load_cache(cache_path) if args.max_market_cap_mm is not None else {}
    session = requests.Session()

    # ---- Phase 1: hit retrieval (per item), merge unique accessions ----
    merged: dict[str, dict] = {}  # adsh -> {"hit": hit, "trigger_item": first queried item that matched}
    cap_hit_any = False
    for item in items:
        log.info(f"---- Querying Item {item} ----")
        hits, cap_hit = fetch_item_hits(item, start_date, end_date, session, log)
        cap_hit_any = cap_hit_any or cap_hit
        for h in hits:
            merged.setdefault(h["_source"]["adsh"], {"hit": h, "trigger_item": item})
        time.sleep(SEC_RATE_LIMIT_SLEEP)
    raw_count_run = len(merged)
    log.info(f"retrieved {raw_count_run} unique accessions across items={items} (pre-SIC)")
    if cap_hit_any:
        log.warning(
            f"PAGINATION CAP HIT ({PAGINATION_MAX_HITS}): result set truncated — raw_count under-counts; "
            f"chunk this week via --start-date/--end-date + --scan-week + --allow-rescan"
        )

    # ---- Phase 2: SIC filter (client-side, pre-storage; see 'wrong_sic' reconcile note) ----
    sic_matched_hits, sic_unmatched_n = filter_by_sic([v["hit"] for v in merged.values()], sic_set)
    matched_adsh = {h["_source"]["adsh"] for h in sic_matched_hits}
    no_sic = sum(not v["hit"]["_source"].get("sics") for v in merged.values())
    log.info(f"SIC filter: {len(matched_adsh)} matched, {sic_unmatched_n} filtered out (counted only, not stored), "
             f"{no_sic} of them because EDGAR gave no SIC code")

    # ---- Phase 3: fetch, tag and store each filing ----
    counters = {
        "inserted": 0, "read_again": 0, "candidates": 0, "skipped_existing": 0,
        "meta_unparseable": 0, "unparseable_new": 0, "fetch_failed": 0,
        "exhibit99_fetched": 0, "exhibit99_none": 0, "exhibit99_failed": 0,
    }
    candidate_tickers: list[str] = []
    exhibit99_failures: list[str] = []

    for adsh, entry in merged.items():
        if adsh not in matched_adsh:
            continue
        src = entry["hit"]["_source"]
        trigger_item = entry["trigger_item"]
        display = (src.get("display_names") or [""])[0]
        ticker, company, cik_dn = parse_display_name(display)
        ciks = src.get("ciks", [])
        cik = ciks[0] if ciks else cik_dn
        if not ticker or not cik:
            counters["meta_unparseable"] += 1
            reason = f"unparseable FTS metadata: ticker={ticker!r}, cik={cik!r}"
            newly = record_unparseable_hit(conn, scan_week, scan_date, adsh, trigger_item, src, reason)
            conn.commit()  # per-hit transaction: crash-safe; rerun skips via INSERT OR IGNORE
            if newly:
                counters["unparseable_new"] += 1
                log.warning(
                    f"[unparseable] {adsh}: {reason} (display={display!r}) — cannot enter raw_hits "
                    f"(ticker/cik NOT NULL); persisted to meta_unparseable_hits for recovery"
                )
            else:
                log.info(f"[unparseable] {adsh}: already recorded in meta_unparseable_hits — skipped")
            continue

        stored = conn.execute(
            "SELECT r.scan_week, r.body_text IS NOT NULL, t.accession_number IS NOT NULL, t.manual_override "
            "FROM raw_hits r LEFT JOIN triage_decisions t USING (accession_number) WHERE accession_number = ?", (adsh,)
        ).fetchone()
        stored_week, has_text, has_decision, by_a_person = stored or (scan_week, False, False, False)
        if by_a_person or (has_text and has_decision):
            counters["skipped_existing"] += 1
            log.info(f"[skip] {adsh} ({ticker}): already stored")
            continue
        if stored:
            log.info(f"[again] {adsh} ({ticker}): stored without its text or decision")

        # The tagger reads the full filing, never the search excerpt.
        log.info(f"[body] {ticker} {adsh}: fetching filing index + primary 8-K")
        filename, idx_err = fetch_filing_index(cik, adsh, session, log)
        time.sleep(SEC_RATE_LIMIT_SLEEP)
        body: str | None = None
        body_err: str | None = f"index: {idx_err}" if filename is None else None
        if filename is not None:
            body, doc_err = fetch_document_body(cik, adsh, filename, session, log)
            time.sleep(SEC_RATE_LIMIT_SLEEP)
            if body is None:
                body_err = f"doc: {doc_err}"
        if body is None and has_decision:
            counters["fetch_failed"] += 1
            log.warning(f"[{ticker}] {adsh}: body fetch failed again ({body_err}) — still surfaced")
            continue

        cap_mm = None
        if args.max_market_cap_mm is not None:
            cap_mm = get_market_cap_mm(
                ticker, cap_cache, refresh=args.refresh_caps,
                log=lambda m: log.warning(m.removeprefix("WARNING: ")),
            )

        tags = ()
        if body is not None:
            res = triage(body, cap_mm, args.max_market_cap_mm)
            tags = res.tags
            excerpt = extract_item_section(body, trigger_item, excerpt_max_chars)
            if excerpt.startswith("["):
                fetch_status, fetch_error = "partial", f"display-excerpt extraction: {excerpt}"
            else:
                fetch_status, fetch_error = "success", None
            is_cand = res.surfaced
            rej_label = None if res.surfaced else res.reason
            cap_resolved = res.cap_resolved
            evidence = f"{res.reason}: " + (
                "; ".join(f"{t.tag} {t.phrase!r} at {t.start}-{t.end}" for t in tags) or "no known agreement type"
            )
        else:
            counters["fetch_failed"] += 1
            excerpt = f"[body unavailable: {body_err}]"
            fetch_status, fetch_error = "failed", body_err
            # Nobody has read this filing, so nothing may hold it back.
            is_cand, rej_label, cap_resolved = True, None, None
            evidence = f"body_unavailable: {body_err}"
            log.warning(f"[{ticker}] {adsh}: body fetch failed ({body_err}) — surfacing to human review")

        # Press releases, for surfaced filings only, to keep the number of requests
        # down. The decision is already made, so nothing here can change it.
        exhibit_99_text: str | None = None
        if is_cand:
            log.info(f"[ex99] {ticker} {adsh}: locating EX-99 exhibits via filing-index Type column")
            try:
                exhibit_99_text, ex_note = fetch_exhibit_99_text(cik, adsh, session, log)
            except EdgarSearchError:  # SEC refuses: stop now, the next run reads this filing again
                raise
            except Exception as e:  # defensive: an exhibit bug must never kill the scan loop
                exhibit_99_text, ex_note = None, f"EX-99 fetch raised {type(e).__name__}: {e}"
            if exhibit_99_text is not None:
                counters["exhibit99_fetched"] += 1
                log.info(f"[ex99] {ticker} {adsh}: {ex_note} ({len(exhibit_99_text)} chars)")
            elif ex_note == EX99_NONE_NOTE:
                counters["exhibit99_none"] += 1
                log.info(f"[ex99] {ticker} {adsh}: {ex_note} — exhibit_99_text stays NULL")
            else:
                counters["exhibit99_failed"] += 1
                exhibit99_failures.append(f"{ticker} {adsh}: {ex_note}")
                log.warning(f"[ex99] {ticker} {adsh}: {ex_note} — exhibit_99_text stays NULL (triage unchanged)")

        filing_type = src.get("file_type") or (src.get("root_forms") or ["8-K"])[0]
        sics = src.get("sics", [])

        for table in ("agreement_tags", "triage_decisions", "raw_hits"):  # replace what an unread filing left
            conn.execute(f"DELETE FROM {table} WHERE accession_number = ?", (adsh,))
        conn.execute(
            """
            INSERT INTO raw_hits (
                scan_week, scan_date, accession_number, cik, ticker, company_name,
                filing_type, filed_date, items, sic_code, market_cap_millions,
                body_excerpt, body_text, exhibit_99_text, fetch_status, fetch_error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                stored_week, scan_date, adsh, cik, ticker, company,
                filing_type, src.get("file_date") or "", json.dumps(src.get("items") or []),
                sics[0] if sics else None, cap_mm,
                excerpt, body, exhibit_99_text,
                fetch_status, fetch_error,
            ),
        )
        conn.execute(
            """
            INSERT INTO triage_decisions (
                accession_number, rejection_label, is_candidate, triage_method,
                triage_evidence, manual_override, override_reason, cap_resolved
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (adsh, rej_label, is_cand, TRIAGE_METHOD, evidence, 0, None, cap_resolved),
        )
        conn.executemany(
            "INSERT INTO agreement_tags (accession_number, tag, tag_group, phrase, start_char, end_char) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(adsh, t.tag, t.group, t.phrase, t.start, t.end) for t in tags],
        )
        counters["read_again" if stored else "inserted"] += 1
        if is_cand:
            counters["candidates"] += 1
            candidate_tickers.append(ticker)
            log.info(f"[surfaced] {ticker} {adsh}: {evidence}")
        else:
            log.info(f"[held back] {ticker} {adsh}: {evidence}")
        conn.commit()  # per-hit transaction: crash-safe, rerun skips completed hits

    if args.max_market_cap_mm is not None:
        _save_cache(cache_path, cap_cache)

    complete = counters["fetch_failed"] == 0 and counters["meta_unparseable"] == 0 and not cap_hit_any
    note = (
        f"raw={raw_count_run} preparse_matched={len(matched_adsh)} no_sic={no_sic} "
        f"inserted={counters['inserted']} read_again={counters['read_again']} "
        f"skipped_existing={counters['skipped_existing']} "
        f"meta_unparseable={counters['meta_unparseable']}(new={counters['unparseable_new']}) "
        f"fetch_failed={counters['fetch_failed']} "
        f"exhibit99_fetched={counters['exhibit99_fetched']} exhibit99_none={counters['exhibit99_none']} "
        f"exhibit99_failed={counters['exhibit99_failed']} "
        f"candidates_new={counters['candidates']}"
        + (f" candidates={candidate_tickers}" if candidate_tickers else "")
        + (f" exhibit99_failures={exhibit99_failures}" if exhibit99_failures else "")
        + (" PAGINATION-CAP-HIT(raw under-counts; chunk the range)" if cap_hit_any else "")
    )
    return {
        **counters, "status": "success" if complete else "partial", "note": note, "raw_count": raw_count_run,
        "matched": len(matched_adsh), "candidate_tickers": candidate_tickers,
        "error": f"cut off: EDGAR lists more than {PAGINATION_MAX_HITS} hits" if cap_hit_any else None,
    }


def print_summary(scan_week: str, start_date: str, end_date: str, items: list[str], run: dict, week: dict) -> None:
    print()
    print(f"{scan_week} ({start_date} .. {end_date}): {week['scan_status']}")
    for gap in week["gaps"]:
        print(f"  missing:         {gap}")
    print(f"  filings found:   {run['raw_count']} with Item {'/'.join(items)}, {run['matched']} in the watched industries")
    print(f"  stored this run: {run['inserted']} new, {run['read_again']} read again, "
          f"{run['skipped_existing']} already stored, "
          f"{run['meta_unparseable']} without a ticker or CIK (kept in meta_unparseable_hits)")
    print(f"  not read:        {run['fetch_failed']} (text could not be fetched; surfaced anyway)")
    print(f"  surfaced:        {week['candidate_count']} of {week['triaged_count']} for the week"
          + (f"; this run: {', '.join(run['candidate_tickers'])}" if run["candidate_tickers"] else ""))
    print(f"  held back:       {json.dumps(week['rejection_distribution'], sort_keys=True)}")
    print(f"  press releases:  {run['exhibit99_fetched']} fetched, {run['exhibit99_none']} filings had none, "
          f"{run['exhibit99_failed']} failed")


if __name__ == "__main__":
    sys.exit(main())
