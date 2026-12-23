"""Finding and reading filings through edgartools, with SEC's answers replaced by synthetic ones."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import httpx2
import pytest

from harbinger.edgar_search import find_agreements, read_filing
from harbinger.sec import EdgarSearchError, UsageError

FIXTURES = Path(__file__).resolve().parent / "fixtures"
HEADER = "Item 1.01 Entry into a Material Definitive Agreement. On August 4, 2026, "
SUPPLY = "0000000001-26-000001"
LOAN = "0000000001-26-000002"
EARNINGS = "0000000001-26-000003"
WEEK = date(2026, 8, 3), date(2026, 8, 7)


def accession(n: int) -> str:
    return f"0000000009-26-{n:06d}"


# ---- what is asked and what is kept ----

def test_only_item_101_filings_are_kept_and_the_items_filter_is_not_used(sec):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement.")
    sec.add_filing(EARNINGS, "Item 2.02 Results. See Item 1.01.", items=("2.02", "9.01"))
    result = find_agreements(*WEEK)
    assert [a.accession for a in result.agreements] == [SUPPLY]
    assert (result.filings_found, result.filings_read, result.next_skip) == (1, 1, None)
    assert sec.searches == [{"q": '"Item 1.01"', "forms": "8-K", "dateRange": "custom",
                             "startdt": "2026-08-03", "enddt": "2026-08-07"}]
    assert {r.headers["User-Agent"] for r in sec.requests} == {"Test Client contact@test.invalid"}


def test_the_record_of_a_filing(sec):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement.")
    [record] = find_agreements(*WEEK).agreements
    assert (record.company, record.ticker, record.cik, record.form, record.filed_date) == (
        "NETLIST INC", "NLST", "1282631", "8-K", "2026-08-05")
    assert record.url == f"https://www.sec.gov/Archives/edgar/data/1282631/000000000126000001/{SUPPLY}-index.htm"
    assert (record.surfaced, record.reason, record.text_scope) == (True, "commercial_tag", "full_text")


def test_every_page_is_read_and_a_filing_is_listed_once(sec):
    for n in range(230):
        sec.add_filing(accession(n), filed=f"2026-08-0{3 + n % 5}")
    sec.add_filing(accession(0), filed="2026-08-03", document="ex10.htm")
    result = find_agreements(*WEEK, limit=1)
    assert result.filings_found == 230
    assert [s.get("from") for s in sec.searches] == [None, "100", "200"]


def test_newest_first_and_continued_with_skip(sec):
    for n, day in enumerate(["04", "06", "05"]):
        sec.add_filing(accession(n), filed=f"2026-08-{day}")
    first = find_agreements(*WEEK, limit=2)
    assert [a.filed_date for a in first.agreements] == ["2026-08-06", "2026-08-05"]
    assert (first.filings_found, first.filings_read, first.next_skip) == (3, 2, 2)
    rest = find_agreements(*WEEK, limit=2, skip=first.next_skip)
    assert [a.filed_date for a in rest.agreements] == ["2026-08-04"]
    assert rest.next_skip is None


def test_one_company_by_ticker_or_cik(sec):
    sec.add_filing(SUPPLY)
    assert find_agreements(*WEEK, ticker="nlst").agreements[0].ticker == "NLST"
    find_agreements(*WEEK, cik="1282631")
    assert [s["ciks"] for s in sec.searches] == ["0001282631"] * 2


@pytest.mark.parametrize("arguments", [
    {"ticker": "NLST", "cik": "1282631"}, {"cik": "Netlist"}, {"end_date": date(2026, 8, 1)},
])
def test_a_wrong_request_is_refused_before_anything_is_sent(sec, arguments):
    with pytest.raises(UsageError):
        find_agreements(**{"start_date": date(2026, 8, 3), **arguments})
    assert sec.requests == []


def test_an_unknown_ticker_is_an_error_not_an_empty_list(sec):
    with pytest.raises(UsageError, match="NOSUCHTICKER"):
        find_agreements(*WEEK, ticker="NOSUCHTICKER")


def test_a_ticker_that_cannot_be_looked_up_is_an_outage(sec):
    from edgar.reference.tickers import get_mutual_fund_tickers

    get_mutual_fund_tickers.cache_clear()  # edgartools asks for this list once per process
    sec.answer = lambda request: httpx2.Response(503)
    with pytest.raises(EdgarSearchError, match="'NOSUCHTICKER' could not be looked up"):
        find_agreements(*WEEK, ticker="NOSUCHTICKER")


# ---- tags ----

def test_several_agreements_in_one_filing_each_with_phrase_and_position(sec):
    text = (FIXTURES / "synthetic" / "three_agreements_in_one_filing.txt").read_text(encoding="utf-8")
    sec.add_filing(SUPPLY, text, items=("1.01", "3.02", "9.01"))
    record, read = read_filing(SUPPLY)
    assert {t.tag: t.phrase for t in record.tags} == {
        "license": "Patent Cross License Agreement",
        "supply": "Supply Agreement",
        "equity_financing": "Securities Purchase Agreement",
    }
    assert all(read[t.start:t.end] == t.phrase for t in record.tags)
    assert record.surfaced


def test_a_mention_of_a_loan_does_not_hide_a_supply_agreement(sec):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement. Its existing Credit Agreement is unchanged.")
    sec.add_filing(LOAN, HEADER + "the Company entered into a Credit Agreement with a bank.")
    result = find_agreements(*WEEK)
    assert [(a.accession, {t.tag for t in a.tags}) for a in result.agreements] == [(SUPPLY, {"supply", "debt"})]
    assert result.held_back == 1
    everything = find_agreements(*WEEK, include_held_back=True)
    assert [(a.accession, a.surfaced) for a in everything.agreements] == [(LOAN, False), (SUPPLY, True)]


# ---- an incomplete answer is never a short list ----

def error_in_json(request, start):
    return httpx2.Response(200, json={"message": "Internal server error"})


def no_connection(request, start):
    raise httpx2.ConnectError("no route to host")


def empty_despite_total(request, start):
    return httpx2.Response(200, json={"hits": {"total": {"value": 12}, "hits": []}})


def second_page_is_empty(request, start):
    hits = [{"_source": {"adsh": accession(n), "items": ["1.01"]}} for n in range(100)] if start == 0 else []
    return httpx2.Response(200, json={"hits": {"total": {"value": 150}, "hits": hits}})


def second_page_fails(request, start):
    return second_page_is_empty(request, start) if start == 0 else httpx2.Response(500)


@pytest.mark.parametrize("outage", [
    error_in_json, no_connection, empty_despite_total, second_page_is_empty, second_page_fails,
])
def test_a_search_outage_is_an_error(sec, outage):
    sec.answer = lambda request: outage(request, int(request.url.params.get("from", 0)))
    with pytest.raises(EdgarSearchError):
        find_agreements(*WEEK)


NOTHING = {"total": {"value": 0, "relation": "eq"}, "hits": []}


@pytest.mark.parametrize("answer, reason", [
    (httpx2.Response(403, html="<html>Undeclared Automated Tool</html>"), "HTTP 403"),
    (httpx2.Response(429), "429"),
    (httpx2.Response(500, json={"hits": NOTHING}), "HTTP 500"),
    (httpx2.Response(503, html="<html>Service Unavailable</html>"), "HTTP 503"),
    (httpx2.Response(200, html="<html>Under maintenance</html>"), "not JSON.*Under maintenance"),
    (httpx2.Response(200, text='{"hits": {"total": '), "not JSON"),
    (httpx2.Response(200, json=[]), "without results"),
    (httpx2.Response(200, json={"hits": {}}), "without results"),
    (httpx2.Response(200, json={"hits": {"hits": []}}), "without results"),
    (httpx2.Response(200, json={"hits": {"total": 0, "hits": []}}), "without results"),
    (httpx2.Response(200, json={"hits": {"total": {"value": None}, "hits": []}}), "without results"),
    (httpx2.Response(200, json={"hits": {"total": {"value": 0}, "hits": None}}), "without results"),
    (httpx2.Response(200, json={"hits": {"total": {"value": 0, "relation": "gte"}, "hits": []}}), "only a part"),
    (httpx2.Response(200, json={"timed_out": True, "hits": NOTHING}), "only a part"),
    (httpx2.Response(200, json={"_shards": {"total": 5, "successful": 2, "failed": 3}, "hits": NOTHING}), "only a part"),
])
def test_a_broken_answer_is_an_error_that_names_the_reason(sec, answer, reason):
    sec.answer = lambda request: answer
    with pytest.raises(EdgarSearchError, match=reason):
        find_agreements(*WEEK)


def test_the_search_fails_if_edgartools_no_longer_has_what_it_needs(sec, monkeypatch):
    monkeypatch.delattr("edgar.httprequests.get_with_retry")
    with pytest.raises(EdgarSearchError, match="ImportError"):
        find_agreements(*WEEK)


@pytest.mark.parametrize("field, value", [
    ("adsh", None), ("adsh", ""), ("ciks", None), ("ciks", []), ("ciks", ["x"]), ("form", None),
    ("file_date", None), ("file_date", ""), *((field, ...) for field in ("adsh", "ciks", "form", "file_date")),
])
def test_a_result_without_what_every_filing_has_is_an_error(sec, field, value):
    sec.add_filing(SUPPLY)
    sec.add_filing(LOAN)
    source = sec.hits[1]["_source"]
    source[field] = value
    if value is ...:
        del source[field]
    with pytest.raises(EdgarSearchError, match="search result that cannot be used"):
        find_agreements(*WEEK)


def test_a_filing_without_a_company_name_is_listed_by_its_number(sec):
    sec.add_filing(SUPPLY)
    del sec.hits[0]["_source"]["display_names"]
    assert find_agreements(*WEEK).agreements[0].company == "CIK 1282631"


def test_a_search_without_an_end_date_has_both_dates(sec):
    find_agreements(WEEK[0])
    [asked] = sec.searches
    assert (asked["startdt"], asked["enddt"]) == ("2026-08-03", str(date.today() + timedelta(days=1)))


def test_no_filings_is_an_empty_result(sec):
    result = find_agreements(*WEEK)
    assert (result.filings_found, result.agreements) == (0, ())


def test_more_results_than_edgar_lists_is_an_error(sec):
    sec.answer = lambda request: httpx2.Response(200, json={"hits": {"total": {"value": 10_000}, "hits": [
        {"_source": {"adsh": accession(1), "items": ["1.01"]}}]}})
    with pytest.raises(UsageError, match="fewer days"):
        find_agreements(*WEEK)


def test_a_filing_that_cannot_be_read_is_surfaced_next_to_the_others(sec):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement.")
    sec.add_filing(LOAN)
    del sec.bodies[LOAN]
    result = find_agreements(*WEEK)
    assert [(a.accession, a.reason, a.text_scope) for a in result.agreements] == [
        (LOAN, "text_unavailable", "none"), (SUPPLY, "commercial_tag", "full_text")]
    assert result.filings_unread == 1


@pytest.mark.parametrize("refusal", [
    httpx2.Response(429), httpx2.Response(403, html="<html>Your Request Originates from an Undeclared Automated Tool</html>"),
], ids=["429", "403"])
def test_reading_stops_when_sec_refuses(sec, refusal):
    sec.add_filing(SUPPLY)
    sec.add_filing(LOAN)
    sec.answer = lambda r: sec.normal_answer(r) if r.url.host == "efts.sec.gov" else refusal
    with pytest.raises(EdgarSearchError, match="refused"):
        find_agreements(*WEEK)


# ---- one filing ----

def test_a_filing_that_only_quotes_the_number_is_not_returned(sec):
    sec.add_filing(LOAN, f"Item 1.01. This amends {SUPPLY}.")
    with pytest.raises(UsageError, match="no 8-K"):
        read_filing(SUPPLY)


def test_a_filing_without_item_101_is_refused(sec):
    sec.add_filing(EARNINGS, "Item 2.02 Results.", items=("2.02", "9.01"))
    with pytest.raises(UsageError, match="2.02, 9.01"):
        read_filing(EARNINGS)


def test_a_filing_without_text_is_an_error_when_its_text_was_asked_for(sec):
    sec.add_filing(SUPPLY, " ")
    with pytest.raises(EdgarSearchError, match="could not be read"):
        read_filing(SUPPLY)
