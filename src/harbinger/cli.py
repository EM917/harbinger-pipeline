"""
The harbinger command. Results go to stdout, everything else to stderr.

Exit status: 0 done, 1 EDGAR did not give a complete answer, 2 the request has to change,
130 stopped with Ctrl-C.
"""

from __future__ import annotations

import argparse
import errno
import json
import logging
import os
import signal
import stat
import sys
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from harbinger.piles import NOISE, PILE_WORDS, contract_name, counts, main_signings, other_names, quote
from harbinger.records import Agreement, Classification, SearchResult, classify
from harbinger.sec import EdgarSearchError, UsageError
from harbinger.signings import Signing

NEW_YORK = timezone(timedelta(hours=-5))  # SEC's time in winter. In Asia, Saturday starts before SEC's Friday is over


def _note(message: str) -> None:
    print(message, file=sys.stderr)


def _stdout_is_pipe() -> bool:
    try:
        return stat.S_ISFIFO(os.fstat(sys.stdout.fileno()).st_mode)
    except (AttributeError, OSError, ValueError):
        return False


def _to_stdout(write, *args) -> None:
    """Write or flush stdout. On Windows, a closed pipe raises OSError(EINVAL) instead of BrokenPipeError."""
    try:
        write(*args)
    except OSError as e:
        if sys.platform == "win32" and e.errno == errno.EINVAL and _stdout_is_pipe():
            raise BrokenPipeError from e
        raise


def _out(*args: object) -> None:
    _to_stdout(print, *args)


def _print_json(record) -> None:
    _out(json.dumps(asdict(record)))


def _say(line: str) -> None:
    """Print one line. Filing text can hold characters that control the terminal, so they are left out."""
    _out("".join(c if c.isprintable() else " " for c in line))


def _print_signing(signing: Signing, several: bool) -> None:
    """The other side, the money amounts and the sentence."""
    if several:
        _say(f"  {contract_name(signing.contract)}")
    names = ", ".join(n.text for n in signing.names)
    _say(f"  with {names}" if names else "  other side: no name found, open the filing")
    if signing.amounts:
        _say(f"  First money amounts in the text about this contract: {', '.join(a.text for a in signing.amounts)}")
    _say(f'  "{quote(signing)}"')


def _print_text(record: Classification) -> None:
    if isinstance(record, Agreement):
        _say(f"{record.filed_date}  {record.ticker or '-'}  {record.company}  {record.form}")
    _say(f"{PILE_WORDS[record.pile].capitalize()}. {record.why}")
    signings = main_signings(record)
    for signing in signings:
        _print_signing(signing, several=len(signings) > 1)
    if others := other_names(record):
        _say(f"  {'Names found' if record.pile == NOISE else 'Also in this filing'}: {others}")
    if isinstance(record, Agreement):
        _say(f"  {record.url}")
        _out()


def _note_counts(result: SearchResult) -> None:
    _note(f"Item 1.01 from {result.start_date} to {result.end_date or 'today'}: {counts(result)}")


def _recent(args: argparse.Namespace) -> None:
    from harbinger.edgar_search import find_agreements

    result = find_agreements(
        args.start, args.end, ticker=args.ticker, cik=args.cik,
        include_noise=args.all, limit=args.limit, skip=args.skip,
    )
    if args.format == "json":
        _print_json(result)
    else:
        for record in result.agreements:
            (_print_json if args.format == "jsonl" else _print_text)(record)
    if args.ticker or args.cik:
        if not result.filings_found:
            _note("This does not mean that the company signed nothing. It does not have to report a contract that is "
                  "part of its normal business. Many foreign companies use form 6-K, which harbinger does not read.")
        elif result.noise == result.filings_read and not args.all:
            _note("Only noise was found. Run the same command with --all to see it. It can still be a business contract, "
                  "for example under a name that the rules do not know.")
    if result.next_skip:
        _note("Older filings are left. A filing that arrives before you continue can be missing from the "
              "later parts: start again without --skip to see it.\n"
              f"To continue, add: --skip {result.next_skip}")
    _note_counts(result)


def _check_page_path(path: Path) -> None:
    """Refuse a place where the page cannot go."""
    from harbinger.weekly_page import is_weekly_page

    if not path.parent.is_dir():
        raise UsageError(f"there is no folder {path.parent}")
    try:
        if path.exists() and not is_weekly_page(path):
            raise UsageError(f"{path} was not made by harbinger week, so it stays as it is. Use another name with --out")
    except OSError as e:
        raise UsageError(f"{path} cannot be read: {e.strerror}") from e
    if not os.access(path if path.exists() else path.parent, os.W_OK):
        raise UsageError(f"{path} cannot be written: no permission")


def _week(args: argparse.Namespace) -> None:
    from harbinger.edgar_search import find_agreements
    from harbinger.weekly_page import NOT_OVER, last_full_week, page

    if (args.start is None) != (args.end is None):
        raise UsageError("give both --from and --to, or neither of them for the last full week")
    today = datetime.now(NEW_YORK).date()
    start, end = (args.start, args.end) if args.start else last_full_week(today)
    path = args.out or Path(f"new-contracts-{start}.html")
    _check_page_path(path)  # first, because reading a week takes minutes
    result = find_agreements(start, end, include_noise=True)
    _check_page_path(path)  # again, because another file can have appeared there in these minutes
    try:
        path.write_text(page(result, today), encoding="utf-8")
    except OSError as e:
        raise UsageError(f"{path} cannot be written: {e.strerror}") from e
    if end >= today:
        _note(NOT_OVER)
    _note_counts(result)
    _out(str(path.absolute()))


def _classify(args: argparse.Namespace) -> None:
    from harbinger.edgar_search import ACCESSION, read_filing
    from harbinger.filing_text import HTML_TAG, html_text

    if os.path.isfile(args.filing):
        try:
            text = Path(args.filing).read_text(encoding="utf-8")
            # In a web page, "Supply Agreement" can be "Supply&#160;<b>Agreement</b>".
            record = classify(html_text(text) if HTML_TAG.search(text) else text)
        except UnicodeDecodeError as e:
            raise UsageError(f"{args.filing} is not a UTF-8 text file. Save the filing as plain text or as an HTML page") from e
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

    if sys.stdin.isatty():
        _note("This server waits for an AI tool and does nothing else here. README.md says how to add it to one. "
              "To stop it, press Ctrl-C")
    signal.signal(signal.SIGINT, signal.SIG_DFL)  # otherwise Ctrl-C waits for the next line on stdin
    server.run("stdio")


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a date like 2026-12-07 (year-month-day)") from None


def _at_least(minimum: int):
    def number(value: str) -> int:
        if int(value) < minimum:
            raise argparse.ArgumentTypeError(f"must be {minimum} or more")
        return int(value)
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harbinger",
        description="Find new supply, licensing, customer and partnership contracts in SEC filings (form 8-K, Item 1.01).",
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    recent = commands.add_parser("recent", help="list new contracts from a date range (uses the network)")
    recent.add_argument("--from", dest="start", type=_day, required=True, metavar="YYYY-MM-DD")
    recent.add_argument("--to", dest="end", type=_day, metavar="YYYY-MM-DD", help="default: today")
    company = recent.add_mutually_exclusive_group()
    company.add_argument("--ticker", help="only this company")
    company.add_argument("--cik", help="only this company, by SEC number")
    recent.add_argument("--all", action="store_true", help="also show noise: only loans, share sales, mergers and the like")
    recent.add_argument("--limit", type=_at_least(1), metavar="N", help="read only the newest N filings")
    recent.add_argument("--skip", type=_at_least(0), default=0, metavar="N", help="leave out the newest N filings")
    recent.add_argument("--format", choices=["text", "json", "jsonl"], default="text")
    recent.set_defaults(run=_recent)

    week = commands.add_parser("week", help="write a page with the new contracts of one week (uses the network)")
    week.add_argument("--from", dest="start", type=_day, metavar="YYYY-MM-DD",
                      help="first day. Default: Monday of the last full week")
    week.add_argument("--to", dest="end", type=_day, metavar="YYYY-MM-DD", help="last day. Default: its Friday")
    week.add_argument("--out", type=Path, metavar="FILE", help="default: new-contracts-FIRST-DAY.html in this folder")
    week.set_defaults(run=_week)

    one = commands.add_parser("classify", help="sort one filing (uses the network) or one text file (does not)")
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
        _to_stdout(sys.stdout.flush)
    except UsageError as e:
        _note(f"harbinger: {e}")
        return 2
    except EdgarSearchError as e:
        _note(f"harbinger: FAILED, this is not an empty result: {e}")
        return 1
    except KeyboardInterrupt:
        _note("harbinger: stopped")
        return 130  # what a shell gives for Ctrl-C
    except BrokenPipeError:  # the reader stopped early, as in "harbinger export ... | head -1"
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return 0


def command() -> None:
    """What the harbinger command runs. After Ctrl-C it ends by that signal, so that a loop in a shell ends too."""
    status = main()
    if status == 130:
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        signal.raise_signal(signal.SIGINT)
    sys.exit(status)
