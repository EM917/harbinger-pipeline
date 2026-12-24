"""
The harbinger command. Results go to stdout, everything else to stderr.

Exit status: 0 done, 1 EDGAR did not give a complete answer, 2 the request has to change.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

from harbinger.records import Agreement, Classification, classify
from harbinger.sec import EdgarSearchError, UsageError


def _note(message: str) -> None:
    print(message, file=sys.stderr)


def _print_json(record) -> None:
    print(json.dumps(asdict(record)))


def _print_text(record: Classification) -> None:
    if isinstance(record, Agreement):
        print(f"{record.filed_date}  {record.ticker or '-'}  {record.company}  {record.form}")
    print(f"surfaced: {'yes' if record.surfaced else 'no'} ({record.reason})")
    for t in record.tags:
        print(f"  {t.group:<10} {t.tag:<18} {t.phrase!r} at {t.start}-{t.end}")
    if isinstance(record, Agreement):
        print(f"  {record.url}\n")


def _recent(args: argparse.Namespace) -> None:
    from harbinger.edgar_search import find_agreements

    result = find_agreements(
        args.start, args.end, ticker=args.ticker, cik=args.cik,
        include_held_back=args.all, limit=args.limit, skip=args.skip,
    )
    if args.format == "json":
        _print_json(result)
    else:
        for record in result.agreements:
            (_print_json if args.format == "jsonl" else _print_text)(record)
    _note(f"Item 1.01 filings from {result.start_date} to {result.end_date or 'today'}: {result.filings_found}. "
          f"Read: {result.filings_read}. Surfaced: {result.filings_read - result.held_back}. "
          f"Held back: {result.held_back}.")
    if args.ticker or args.cik:
        if not result.filings_found:
            _note("This does not mean that the company signed nothing. It does not have to report a contract that is "
                  "part of its normal business. Many foreign companies use form 6-K, which harbinger does not read.")
        elif result.held_back == result.filings_read and not args.all:
            _note("Run the same command with --all to see what was held back. It can still be a commercial contract, "
                  "for example under a name that the rules do not know.")
    if result.filings_unread:
        _note(f"The text of {result.filings_unread} could not be read. They are surfaced as text_unavailable.")
    if result.next_skip:
        _note("Older filings are left. A filing that arrives before you continue can be missing from the "
              "later parts: start again without --skip to see it.\n"
              f"To continue, add: --skip {result.next_skip}")


def _classify(args: argparse.Namespace) -> None:
    from harbinger.edgar_search import ACCESSION, read_filing
    from harbinger.filing_text import HTML_TAG, html_text

    if os.path.isfile(args.filing):
        try:
            text = Path(args.filing).read_text(encoding="utf-8")
            # In a web page, "Supply Agreement" can be "Supply&#160;<b>Agreement</b>".
            record = classify(html_text(text) if HTML_TAG.search(text) else text)
        except UnicodeDecodeError as e:
            raise UsageError(f"{args.filing} is not a UTF-8 text file") from e
        except OSError as e:
            raise UsageError(f"{args.filing} cannot be read: {e.strerror}") from e
    elif ACCESSION.fullmatch(args.filing):
        record, _ = read_filing(args.filing)
    else:
        raise UsageError(f"{args.filing!r} is not a file, and not an accession number like 0001829126-26-005453")
    (_print_json if args.format == "json" else _print_text)(record)


def _export(args: argparse.Namespace) -> None:
    from harbinger.scan_log import read_log

    records, gaps = read_log(args.database)
    for record in records:
        _print_json(record)
    if gaps:
        _note("These weeks have gaps, so filings can be missing: "
              + ", ".join(f"{week} ({status})" for week, status in gaps.items()))


def _mcp(args: argparse.Namespace) -> None:
    from harbinger.mcp_server import server

    server.run("stdio")


def _at_least(minimum: int):
    def number(value: str) -> int:
        if int(value) < minimum:
            raise argparse.ArgumentTypeError(f"must be {minimum} or more")
        return int(value)
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harbinger",
        description="See which companies just signed a supply, licensing, customer or partnership contract (SEC 8-K, Item 1.01).",
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    recent = commands.add_parser("recent", help="list new agreements from a date range (uses the network)")
    recent.add_argument("--from", dest="start", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD")
    recent.add_argument("--to", dest="end", type=date.fromisoformat, metavar="YYYY-MM-DD", help="default: today")
    company = recent.add_mutually_exclusive_group()
    company.add_argument("--ticker", help="only this company")
    company.add_argument("--cik", help="only this company, by SEC number")
    recent.add_argument("--all", action="store_true", help="also show filings that were held back")
    recent.add_argument("--limit", type=_at_least(1), metavar="N", help="read only the newest N filings")
    recent.add_argument("--skip", type=_at_least(0), default=0, metavar="N", help="leave out the newest N filings")
    recent.add_argument("--format", choices=["text", "json", "jsonl"], default="text")
    recent.set_defaults(run=_recent)

    one = commands.add_parser("classify", help="tag one filing (uses the network) or one text file (does not)")
    one.add_argument("filing", metavar="FILE_OR_ACCESSION_NUMBER")
    one.add_argument("--format", choices=["text", "json"], default="text")
    one.set_defaults(run=_classify)

    export = commands.add_parser("export", help="print a scan database as JSONL, one filing per line")
    export.add_argument("database", type=Path)
    export.set_defaults(run=_export)

    mcp = commands.add_parser("mcp", help="run the MCP server on stdin and stdout, for AI tools")
    mcp.set_defaults(run=_mcp)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.ERROR, format="%(message)s")  # to stderr
    logging.getLogger("harbinger").setLevel(logging.INFO)
    try:
        args.run(args)
        sys.stdout.flush()
    except UsageError as e:
        _note(f"harbinger: {e}")
        return 2
    except EdgarSearchError as e:
        _note(f"harbinger: FAILED, this is not an empty result: {e}")
        return 1
    except BrokenPipeError:  # the reader stopped early, as in "harbinger export ... | head -1"
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return 0
