#!/usr/bin/env python3
"""
fetch_market_cap.py - market-cap lookup for run_weekly_scan.py --max-market-cap-mm.

A scan uses it when a limit is set. Caps come from Yahoo Finance through yfinance and
are cached in `data/market_cap_cache.json` (not tracked by git) with the time of the
lookup. It does not ask SEC, so it needs no EDGAR_USER_AGENT.

--from-db fills in raw_hits.market_cap_millions for filings already stored. It does
not change any decision. It refuses a database that run_weekly_scan.py did not make,
such as data/funnel_log.db, the committed log.

CLI:
    python scripts/fetch_market_cap.py --from-db            # backfill all raw_hits tickers
    python scripts/fetch_market_cap.py --tickers ALAB,NVDA  # ad-hoc
    python scripts/fetch_market_cap.py --from-db --refresh  # ignore cache, re-fetch

Programmatic:
    from fetch_market_cap import get_market_cap_mm
    cap_mm = get_market_cap_mm("ALAB", cache)   # float | None
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from init_funnel_log import DEFAULT_DB_PATH, is_scan_database  # noqa: E402

DEFAULT_CACHE = REPO_ROOT / "data" / "market_cap_cache.json"


def _load_cache(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_cache(path: Path, cache: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")


def _fetch_yf_market_cap_mm(ticker: str) -> tuple[float | None, str]:
    """Return (market_cap_millions | None, source_str). yfinance only."""
    try:
        import yfinance as yf
    except ImportError:
        return None, "yfinance-not-installed"
    # Prefer fast_info (lightweight); fall back to .info.
    try:
        fi = yf.Ticker(ticker).fast_info
        mc = None
        try:
            mc = fi.get("market_cap")  # dict-like in recent yfinance
        except AttributeError:
            mc = getattr(fi, "market_cap", None)
        if mc:
            return float(mc) / 1e6, "yfinance.fast_info.market_cap"
    except Exception:
        pass
    try:
        info = yf.Ticker(ticker).info
        mc = info.get("marketCap")
        if mc:
            return float(mc) / 1e6, "yfinance.info.marketCap"
    except Exception:
        pass
    return None, "yfinance-unavailable"


def get_market_cap_mm(
    ticker: str, cache: dict, refresh: bool = False, log=print
) -> float | None:
    """Cached market-cap lookup ($MM). Updates `cache` in place; caller persists."""
    key = ticker.upper().strip()
    if not refresh and key in cache and cache[key].get("market_cap_millions") is not None:
        return cache[key]["market_cap_millions"]
    cap_mm, source = _fetch_yf_market_cap_mm(key)
    cache[key] = {
        "market_cap_millions": cap_mm,
        "source": source,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }
    if cap_mm is None:
        log(f"WARNING: market cap unavailable for {key} (source={source})")
    return cap_mm


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

    ap = argparse.ArgumentParser(description="Look up market caps with yfinance.")
    ap.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    ap.add_argument("--cache-path", default=str(DEFAULT_CACHE))
    ap.add_argument("--from-db", action="store_true",
                    help="Fetch caps for every distinct ticker in raw_hits and write them back.")
    ap.add_argument("--tickers", default=None, help="Comma-separated tickers (ad-hoc; no writeback).")
    ap.add_argument("--refresh", action="store_true", help="Ignore cache; re-fetch.")
    args = ap.parse_args()

    db_path = Path(args.db_path).resolve()
    cache_path = Path(args.cache_path).resolve()
    cache = _load_cache(cache_path)

    if args.tickers:
        tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
        for t in tickers:
            cap = get_market_cap_mm(t, cache, refresh=args.refresh)
            print(f"{t}: {cap if cap is not None else 'N/A'} $MM")
        _save_cache(cache_path, cache)
        return 0

    if args.from_db:
        if not db_path.exists():
            print(f"ERROR: db not found: {db_path}", file=sys.stderr)
            return 1
        try:
            problem = None if is_scan_database(db_path) else "was not made by this version of run_weekly_scan.py"
        except sqlite3.Error as e:
            problem = f"cannot be read: {e}"
        if problem:
            print(f"ERROR: {db_path} {problem}; nothing was changed", file=sys.stderr)
            return 1
        conn = sqlite3.connect(str(db_path))
        rows = conn.execute("SELECT DISTINCT ticker FROM raw_hits ORDER BY ticker").fetchall()
        n_ok = 0
        n_null = 0
        for (ticker,) in rows:
            cap = get_market_cap_mm(ticker, cache, refresh=args.refresh)
            if cap is None:
                n_null += 1
            else:
                n_ok += 1
                conn.execute(
                    "UPDATE raw_hits SET market_cap_millions=? WHERE ticker=?",
                    (cap, ticker),
                )
            print(f"{ticker}: {cap if cap is not None else 'N/A (left NULL)'} $MM")
        conn.commit()
        conn.close()
        _save_cache(cache_path, cache)
        print(f"\nBackfill complete: {n_ok} caps written, {n_null} left NULL (yfinance unavailable).")
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
