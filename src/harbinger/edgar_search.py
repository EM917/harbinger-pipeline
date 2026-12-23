"""
Find and read Item 1.01 filings on SEC EDGAR.

edgartools (https://github.com/dgunning/edgartools) does the searching, the
downloading and the text extraction. This module decides what to ask for, and
makes sure that an incomplete answer is an error and not a short list.

The search asks for the phrase "Item 1.01" and then checks each filing's own item
list. EDGAR's items= filter can return filings with other items
(https://github.com/dgunning/edgartools/issues/2207).
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from harbinger.records import FULL_TEXT, NO_TEXT, SCHEMA_VERSION, Agreement, agreement
from harbinger.sec import EdgarSearchError, UsageError, edgar_user_agent

if TYPE_CHECKING:  # edgartools takes over a second to import, so functions import it when needed
    from edgar import EFTSResult

ITEM = "1.01"
_ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SearchResult:
    schema_version: int
    start_date: str
    end_date: str | None           # None: up to today
    filings_found: int             # Item 1.01 filings that match, before any limit
    filings_read: int              # how many of them this result covers
    filings_unread: int            # of those, how many had no readable text (they are surfaced)
    held_back: int                 # of those, how many were held back
    next_skip: int | None          # pass this as skip to continue; None: nothing is left
    agreements: tuple[Agreement, ...]  # newest first


def _connect() -> None:
    """Give edgartools the contact. Raises MissingContactError before any request."""
    contact = edgar_user_agent()
    if os.environ.get("EDGAR_IDENTITY") != contact:
        from edgar import set_identity
        set_identity(contact)


def _short(error: Exception) -> str:
    return f"{type(error).__name__}: {' '.join(str(error).split())[:200]}"


def _search(query: str, **filters) -> list[EFTSResult]:
    """All 8-K results of a full-text search, from every page.

    edgartools returns an empty page without an error when EDGAR stops early, so the
    number of results is compared with the total that EDGAR reported.
    """
    from edgar import CompanyNotFoundError, search_filings
    from edgar.search.efts import EFTS_RESULT_WINDOW

    try:
        page = search_filings(query, forms="8-K", limit=100, **filters)
        results = list(page)
        while len(results) < page.total < EFTS_RESULT_WINDOW:
            total, page = page.total, page.next()
            if page is None or page.empty:
                raise EdgarSearchError(f"EDGAR reported {total} search results but gave only {len(results)}")
            results += page
    except CompanyNotFoundError as e:
        raise UsageError(f"SEC lists no company with the ticker {filters['ticker']!r}") from e
    except EdgarSearchError:
        raise
    except Exception as e:  # whatever went wrong, the list is incomplete
        raise EdgarSearchError(f"the EDGAR search did not finish. {_short(e)}") from e
    if page.total >= EFTS_RESULT_WINDOW:
        raise UsageError(f"EDGAR lists at most {EFTS_RESULT_WINDOW:,} search results, and there are more. Use fewer days.")
    return results


def _read(result: EFTSResult, ticker: str | None = None) -> tuple[Agreement, str | None]:
    """Fetch and classify one filing. Returns its record and the text that was read, or None."""
    from edgar import Filing
    from edgar.exceptions import IdentityError, TooManyRequestsError
    from edgar.reference.tickers import find_ticker

    accession = result.accession_number
    try:
        filing = Filing(cik=int(result.cik), company=result.company, form=result.form,
                        filing_date=result.filed, accession_no=accession)
        text = filing.text() or None
    except (IdentityError, TooManyRequestsError) as e:
        raise EdgarSearchError(f"SEC refused the request, so reading stopped. {_short(e)}") from e
    except Exception as e:  # one unreadable filing must not hide the others
        log.warning("%s could not be read. %s", accession, _short(e))
        text = None
    record = agreement(
        text, FULL_TEXT, result.cik, accession, company=result.company, form=result.form, filed_date=result.filed,
        # edgartools ships a copy of SEC's ticker list, so this sends no request.
        ticker=ticker or find_ticker(result.cik) or None,
    )
    return record, text


def find_agreements(
    start_date: date, end_date: date | None = None, ticker: str | None = None, cik: str | None = None,
    include_held_back: bool = False, limit: int | None = None, skip: int = 0,
) -> SearchResult:
    """Item 1.01 filings from a date range, read and classified, newest first.

    limit is the number of filings to read. skip leaves out that many of the newest.
    """
    if end_date and start_date > end_date:
        raise UsageError(f"the start date {start_date} is after the end date {end_date}")
    if ticker and cik:
        raise UsageError("give a ticker or a CIK, not both")
    if cik and not cik.isdigit():
        raise UsageError(f"a CIK is a number, got {cik!r}")
    _connect()
    start, end = start_date.isoformat(), end_date and end_date.isoformat()
    results = _search(f'"Item {ITEM}"', start_date=start, end_date=end, ticker=ticker, cik=cik)
    # A filing appears once for each of its documents that has the phrase.
    filings = {r.accession_number: r for r in results if ITEM in r.items}
    newest = sorted(filings.values(), key=lambda r: (r.filed, r.accession_number), reverse=True)
    batch = newest[skip:][:limit]
    records = []
    for i, result in enumerate(batch, 1):
        log.info("reading %d of %d: %s, %s", i, len(batch), result.company, result.filed)
        records.append(_read(result, ticker and ticker.upper())[0])
    return SearchResult(
        schema_version=SCHEMA_VERSION, start_date=start, end_date=end,
        filings_found=len(newest), filings_read=len(batch),
        filings_unread=sum(r.text_scope == NO_TEXT for r in records),
        held_back=sum(not r.surfaced for r in records),
        next_skip=skip + len(batch) if skip + len(batch) < len(newest) else None,
        agreements=tuple(r for r in records if r.surfaced or include_held_back),
    )


def read_filing(accession: str) -> tuple[Agreement, str]:
    """One 8-K by accession number: its record, and the text that the tags point into."""
    if not _ACCESSION.fullmatch(accession):
        raise UsageError(f"an accession number looks like 0001829126-26-005453, got {accession!r}")
    _connect()
    # Other filings can quote this number, so the match has to be exact.
    for result in _search(f'"{accession}"'):
        if result.accession_number == accession:
            record, text = _read(result)
            if text is None:
                raise EdgarSearchError(f"the text of {accession} could not be read. Try again, or open {record.url}")
            return record, text
    raise UsageError(f"EDGAR full-text search has no 8-K with the accession number {accession}")
