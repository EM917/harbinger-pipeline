"""
Find and read Item 1.01 filings on SEC EDGAR.

edgartools (https://github.com/dgunning/edgartools) sends the requests and gets the
text out of the filings. This module decides what to ask for, and makes sure that an
incomplete answer is an error and not a short list. It reads the search results itself,
because edgartools takes some broken answers for "no results".

The search asks for the phrase "Item 1.01" and then checks each filing's own item
list. EDGAR's items= filter can return filings with other items
(https://github.com/dgunning/edgartools/issues/2207).
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from time import monotonic, sleep

from harbinger.filing_text import decode, submission_text
from harbinger.piles import NOISE, place
from harbinger.records import FULL_TEXT, NO_TEXT, SCHEMA_VERSION, Agreement, SearchResult, agreement
from harbinger.sec import REFUSAL, EdgarSearchError, UsageError, edgar_user_agent, item_codes

# edgartools takes over a second to import, so the functions import it when they need it.

ITEM = "1.01"
ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
RESULT_WINDOW = 10_000  # EDGAR does not list more search results than this
SWEEPS = 3  # how often all pages are read before missing results are an error
WAITS = (2, 5, 10)  # seconds before each new try after a broken answer
PATIENCE = 30  # no new try after one command lost so many seconds, because a program can be waiting for it
STALLED = 10  # seconds without any data, after which the list of tickers is asked for again

log = logging.getLogger(__name__)


def _connect() -> None:
    """Give edgartools the contact. Raises MissingContactError before any request."""
    contact = edgar_user_agent()
    if os.environ.get("EDGAR_IDENTITY") != contact:
        from edgar import set_identity
        set_identity(contact)


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 300 else text[:300] + " ..."


class _Final(EdgarSearchError):
    """An error that asking again right away does not change."""


class _Refused(_Final):
    """SEC refuses this contact or this address for now. More requests can make it last longer."""


def _get(url: str, params: dict | None = None, fresh: bool = False, **limits):
    """SEC's answer to one request, sent by edgartools. Anything but HTTP 200 is an error.

    edgartools keeps copies of filings. fresh asks SEC even if there is one, and only once.
    Otherwise edgartools itself tries again if there is no connection. limits, like timeout,
    are for a fresh answer.
    """
    try:
        from edgar.httpclient import uncached_http_client
        from edgar.httprequests import get_with_retry, should_retry
        if fresh:
            with uncached_http_client(**limits) as client:
                response = client.get(url)
        else:
            response = get_with_retry(url, params=params)
        status = response.status_code
    except Exception as e:
        status = getattr(e, "status_code", None)
        if status != 429:  # edgartools turns this one into an exception
            passing = fresh and not isinstance(e, ImportError) and should_retry(e)  # a wrong certificate is not
            raise (EdgarSearchError if passing else _Final)(f"no answer from {url}. {type(e).__name__}: {_short(str(e))}") from e
    if status in (403, 429):
        raise _Refused(f"SEC refused the request with HTTP {status}. Check EDGAR_USER_AGENT and wait before "
                       f"you try again. {url}")
    if status != 200:
        # From 500 on, the fault is at SEC.
        raise (EdgarSearchError if status >= 500 else _Final)(f"SEC answered with HTTP {status} to {url}")
    return response


@dataclass
class _Patience:
    """How many seconds one command may still lose with broken answers and waiting, over all its requests."""
    left: float = PATIENCE


def _ask(read: Callable, url: str, patience: _Patience, **request):
    """What read makes of SEC's answer. If the answer is broken, this waits and asks again."""
    for tries, wait in enumerate((*WAITS, None), 1):
        started = monotonic()
        try:
            answer = _get(url, **request)
            if REFUSAL in answer.content:
                raise _Refused("SEC refused the request, because it does not accept the contact in EDGAR_USER_AGENT. "
                               f"Check it and wait before you try again. {url}")
            return read(answer)
        except _Final:
            raise
        except EdgarSearchError as e:
            patience.left -= monotonic() - started + (wait or 0)
            if wait is None or patience.left < 0:
                raise EdgarSearchError(f"no usable answer from SEC (tries: {tries}). Try again later. {e}") from e
            log.warning("%s. Asking again in %d seconds", _short(str(e)), wait)
            sleep(wait)


@dataclass(frozen=True)
class _Hit:
    """One document in the search results."""
    accession: str
    document: str
    cik: str
    company: str
    form: str
    filed: str
    items: tuple[str, ...]  # empty if they are unknown


class _OtherSearch(EdgarSearchError):
    """EDGAR gave a filing that was not asked for, so its answer belongs to another search."""


def _hit(result: dict, asked: dict) -> _Hit:
    """asked is what the search asked for. Raises EdgarSearchError if EDGAR left out something
    that every filing has, or if the result is not one that was asked for."""
    shown = _short(json.dumps(result))
    try:
        source = result["_source"]
        accession = re.sub(r"(\d{10})(\d{2})(\d{6})", r"\1-\2-\3", source["adsh"].replace("-", ""))
        if not (ACCESSION.fullmatch(accession) and result["_id"] and source["form"]):
            raise ValueError("no accession number, document or form")
        filed = date.fromisoformat(source["file_date"]).isoformat()
        if not asked.get("startdt", filed) <= filed <= asked.get("enddt", filed):
            raise _OtherSearch(f"EDGAR gave a search result that cannot be used, its date was not asked for: {shown}")
        ciks = [int(c) for c in source["ciks"]]
        cik = int(asked.get("ciks", ciks[0]))  # companies can file together, so it need not be the first
        if cik not in ciks:
            raise _OtherSearch(f"EDGAR gave a search result that cannot be used, it is not from CIK {cik}: {shown}")
        names = dict(zip(ciks, source.get("display_names") or []))  # EDGAR lists both in the same order
        return _Hit(
            accession, result["_id"], str(cik), form=source["form"], filed=filed, items=item_codes(source),
            company=re.sub(r"\s{2,}\([^)]*\)", "", names.get(cik, f"CIK {cik}")).strip(),  # "  (TICKER)  (CIK 0001282631)"
        )
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:
        raise EdgarSearchError(
            f"EDGAR gave a search result that cannot be used ({type(e).__name__}: {e}): {shown}") from e


@dataclass
class _Told:
    """What EDGAR told about the results of one search, also in broken answers.

    If a new try gives less than that, it does not have everything.
    """
    total: int = 0  # the largest number of results
    documents: set[tuple[str, str]] = field(default_factory=set)


def _page(response, params: dict, told: _Told) -> list[_Hit]:
    """One page of search results. Adds what it says to told.

    A broken answer can look like a search without results, so everything that says
    "this is the whole answer" has to be there.
    """
    try:
        answer = response.json()
    except ValueError as e:  # it can have broken off after the number of results
        told.total = max(told.total, *map(int, re.findall(r'"total"\s*:\s*{\s*"value"\s*:\s*(\d+)', response.text)), 0)
        raise EdgarSearchError(f"the EDGAR search answered with something that is not JSON: {_short(response.text)}") from e
    try:
        said, results = answer["hits"].get("total"), answer["hits"].get("hits")
        total = said.get("value") if type(said) is dict else said
        partial = answer.get("timed_out") or answer.get("_shards", {}).get("failed")
    except (AttributeError, KeyError, TypeError) as e:
        raise EdgarSearchError(f"the EDGAR search answered without results and their number: {_short(response.text)}") from e

    hits, unusable = [], []
    for result in results if type(results) is list else []:
        try:
            hits.append(_hit(result, params))
        except EdgarSearchError as e:
            unusable.append(e)
    told.documents |= {(hit.accession, hit.document) for hit in hits}
    if type(total) is int and not any(isinstance(e, _OtherSearch) for e in unusable):
        told.total = max(told.total, total)

    if type(said) is not dict or type(total) is not int or type(results) is not list:
        raise EdgarSearchError(f"the EDGAR search answered without results and their number: {_short(response.text)}")
    if total >= RESULT_WINDOW:
        raise UsageError(f"EDGAR lists at most {RESULT_WINDOW:,} search results, and there are more. Use fewer days.")
    if partial or said.get("relation", "eq") != "eq":
        raise EdgarSearchError(f"EDGAR searched only a part of its filings: {_short(response.text)}")
    last = params.get("from", 0) + len(results)
    if results and last > total:  # then the total is wrong, and nothing says how many are missing
        raise EdgarSearchError(f"EDGAR reported {total} search results but gave number {last}")
    if unusable:
        raise unusable[0]
    return hits


def _search(patience: _Patience, **params: str) -> list[_Hit]:
    """All 8-K results of a full-text search, from every page.

    EDGAR can stop early, repeat a page or change the order between two pages. So this
    counts different documents, against the largest total that EDGAR reported. If some are
    missing, it reads the pages again, because another order can bring them up.
    """
    params["forms"] = "8-K"
    found: dict[tuple[str, str], _Hit] = {}
    told = _Told()
    for _ in range(SWEEPS):
        start = 0
        while start == 0 or start < told.total:
            asked = {**params, "from": start} if start else params
            page = _ask(lambda response: _page(response, asked, told), SEARCH_URL, patience, params=asked)
            found |= {(hit.accession, hit.document): hit for hit in page}
            start += len(page)
            if not page:
                break
        if len(found) >= told.total and told.documents <= found.keys():
            return list(found.values())
    raise EdgarSearchError(f"EDGAR reported {max(told.total, len(told.documents))} search results "
                           f"but gave only {len(found)} different ones")


def _ticker_list(response) -> dict[str, str]:
    """The CIK of every ticker."""
    try:
        ciks = {c["ticker"].upper(): str(int(c["cik_str"])) for c in response.json().values()}
        if not ciks:
            raise ValueError("no companies")
        return ciks
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise EdgarSearchError(f"SEC's list of tickers cannot be used ({type(e).__name__}: {e}): "
                               f"{_short(response.text)}") from e


def _look_up(ticker: str, patience: _Patience) -> tuple[str, str]:
    """The ticker as SEC writes it, and the CIK that has it now.

    edgartools can look this up too, but without an answer from SEC it uses an older list and
    does not say so. If the ticker has moved to another CIK since then, filings are missing.
    Its copy of the file is not used either: a file that broke off stays there until SEC changes it.
    """
    ciks = _ask(_ticker_list, TICKERS_URL, patience, fresh=True, timeout=STALLED)
    listed = ticker.upper().replace(".", "-")  # BRK.B is BRK-B there
    if listed not in ciks:
        raise UsageError(f"SEC lists no company with the ticker {ticker!r}. If you know its CIK, ask for that")
    return listed, ciks[listed]


def _all_ciks(cik: str) -> list[int]:
    """Every CIK that edgartools knows for this company, the given one last.

    A company that forms a holding company or moves to another country gets a new CIK,
    and SEC leaves its older filings under the old one.
    """
    from edgar.reference.successors import get_predecessor_chain, get_successor

    ciks = [int(cik)]
    while (later := get_successor(ciks[-1])) and later not in ciks:
        ciks.append(later)
    ciks += [earlier.cik for earlier in get_predecessor_chain(cik)]
    return ciks[::-1]


def _text(url: str) -> str:
    """The text of the filing at this address. Empty if it has none.

    edgartools keeps the first answer for good, also a maintenance page or half a filing.
    So if there is no text in an answer, this asks SEC once more.
    """
    from edgar.exceptions import IdentityError

    copy = False
    try:
        answer = _get(url)
        copy = answer.headers.get("x-cache") == "HIT"
        text = submission_text(decode(answer.content))
        if text.strip():
            return text
    except _Refused:
        raise
    except IdentityError:  # a refusal with HTTP 200, which can be an old copy
        if not copy:
            raise
    except Exception:  # the next answer decides
        pass
    return submission_text(decode(_get(url, fresh=True).content))


def _read(result: _Hit, ticker: str | None = None) -> tuple[Agreement, str | None]:
    """Fetch and classify one filing. Returns its record and its text: None if it could not be read."""
    from edgar.exceptions import IdentityError
    from edgar.reference.tickers import find_ticker

    accession = result.accession
    folder = accession.replace("-", "")
    try:
        text = _text(f"{ARCHIVES}/{result.cik}/{folder}/{accession}.txt")
    except (_Refused, IdentityError) as e:
        raise EdgarSearchError(f"reading stopped at {accession}. {_short(str(e))}") from e
    except Exception as e:  # one unreadable filing must not hide the others
        log.warning("%s could not be read. %s: %s", accession, type(e).__name__, _short(str(e)))
        text = None
    record = agreement(
        text, FULL_TEXT, result.cik, accession, company=result.company, form=result.form, filed_date=result.filed,
        items=result.items,
        # edgartools ships a copy of SEC's ticker list, so this sends no request.
        ticker=ticker or find_ticker(result.cik) or None,
    )
    return record, text


def find_agreements(
    start_date: date, end_date: date | None = None, ticker: str | None = None, cik: str | None = None,
    include_noise: bool = False, limit: int | None = None, skip: int = 0,
) -> SearchResult:
    """Item 1.01 filings from a date range, read and classified. The list starts with those that are
    worth reading, then come the unsure ones. piles.place() has the order inside a pile. Among equals,
    the newest comes first.

    limit is the number of filings to read. skip leaves out that many of the newest.
    """
    if end_date and start_date > end_date:
        raise UsageError(f"the start date {start_date} is after the end date {end_date}")
    if start_date > date.today():
        raise UsageError(f"the start date {start_date} is in the future")
    for name, value in (("ticker", ticker), ("CIK", cik)):
        if value is not None and not value.strip():  # an empty shell variable, for example
            raise UsageError(f"the {name} is empty. To search every company, leave it out")
    if ticker and cik:
        raise UsageError("give a ticker or a CIK, not both")
    if cik and not re.fullmatch("[0-9]{1,10}", cik):
        raise UsageError(f"a CIK is a number of up to 10 digits, got {cik!r}")
    _connect()
    patience = _Patience()
    if ticker:
        ticker, cik = _look_up(ticker, patience)
    start, end = start_date.isoformat(), end_date and end_date.isoformat()
    # EDGAR ignores the dates if one is missing. Tomorrow, because its day can be ahead of ours.
    last = end or (date.today() + timedelta(days=1)).isoformat()
    asked = {"q": f'"Item {ITEM}"', "dateRange": "custom", "startdt": start, "enddt": last}
    searches = [{**asked, "ciks": f"{number:010d}"} for number in _all_ciks(cik)] if cik else [asked]
    results = [hit for search in searches for hit in _search(patience, **search)]
    # A filing appears once for each of its documents that has the phrase, and for each CIK that
    # was searched. One with unknown items is read too, because it may report Item 1.01.
    filings = {r.accession: r for r in results if ITEM in r.items or not r.items}
    if results and not filings:
        log.warning("The search found filings (%d), but none of them reports Item %s. They only mention it.",
                    len({r.accession for r in results}), ITEM)
    newest = sorted(filings.values(), key=lambda r: (r.filed, r.accession), reverse=True)
    if newest and skip >= len(newest):
        raise UsageError(f"there are only {len(newest)} Item 1.01 filings, so skipping {skip} leaves none")
    batch = newest[skip:][:limit]
    records, unread = [], []
    for i, result in enumerate(batch, 1):
        log.info("reading %d of %d: %s, %s", i, len(batch), result.company, result.filed)
        record, text = _read(result, ticker)
        records.append(record)
        if text is None:
            unread.append(record.url)
    if batch and len(unread) == len(batch):  # an outage is more likely than a week of unreadable filings
        raise EdgarSearchError(f"none of the {len(batch)} filings could be read, for example {unread[0]}")
    return SearchResult(
        schema_version=SCHEMA_VERSION, start_date=start, end_date=end,
        filings_found=len(newest), filings_read=len(batch),
        filings_unread=sum(r.text_scope == NO_TEXT for r in records),
        noise=sum(r.pile == NOISE for r in records),
        next_skip=skip + len(batch) if skip + len(batch) < len(newest) else None,
        agreements=tuple(sorted((r for r in records if r.pile != NOISE or include_noise), key=place)),
    )


def read_filing(accession: str) -> tuple[Agreement, str]:
    """One 8-K by accession number: its record, and the text that the tags point into."""
    if not ACCESSION.fullmatch(accession):
        raise UsageError(f"an accession number looks like 0001829126-26-005453, got {accession!r}")
    _connect()
    # Other filings can quote this number, so the match has to be exact.
    result = next((r for r in _search(_Patience(), q=f'"{accession}"') if r.accession == accession), None)
    if result is None:
        raise UsageError(f"EDGAR full-text search has no 8-K with the accession number {accession}")
    if result.items and ITEM not in result.items:
        raise UsageError(f"{accession} does not report Item {ITEM}. Its items are: {', '.join(result.items)}")
    record, text = _read(result)
    if record.text_scope == NO_TEXT:
        raise EdgarSearchError(f"the text of {accession} could not be read. Try again, or open {record.url}")
    return record, text
