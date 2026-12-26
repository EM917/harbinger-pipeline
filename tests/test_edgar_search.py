"""Finding and reading filings through edgartools, with SEC's answers replaced by synthetic ones."""

from __future__ import annotations

from contextlib import suppress
from datetime import date, timedelta
from pathlib import Path

import httpx2
import pytest
import stamina

from harbinger.edgar_search import find_agreements, read_filing
from harbinger.sec import EdgarSearchError, UsageError, filing_url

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


def test_a_zero_width_space_between_two_words_does_not_hide_a_contract(sec):
    sec.add_filing(SUPPLY, HEADER + "The Credit Agreement was amended. The Company signed a&#8203;supply&#8203;agreement.")
    [record] = find_agreements(*WEEK).agreements
    assert [t.phrase for t in record.tags if t.tag == "supply"] == ["supply\u200bagreement"]


def test_the_link_to_a_filing_has_no_leading_zeros():
    link = "https://www.sec.gov/Archives/edgar/data/1282631/000000000126000001/0000000001-26-000001-index.htm"
    assert filing_url("0001282631", "0000000001-26-000001") == filing_url("1282631", "0000000001-26-000001") == link


def test_the_contact_wins_over_an_older_one_of_edgartools(sec, monkeypatch):
    monkeypatch.setenv("EDGAR_IDENTITY", "Older Client contact@test.invalid")
    sec.add_filing(SUPPLY)
    find_agreements(*WEEK)
    assert {r.headers["User-Agent"] for r in sec.requests} == {"Test Client contact@test.invalid"}


@pytest.mark.parametrize("items", [None, [], [None], "", "2.02", ["Item 1.01"], ["101"], ...])
def test_a_filing_without_a_usable_item_list_is_read(sec, items):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement.")
    source = sec.hits[0]["_source"]
    source["items"] = items
    if items is ...:
        del source["items"]
    assert [a.accession for a in find_agreements(*WEEK).agreements] == [SUPPLY]
    assert read_filing(SUPPLY)[0].pile == "worth_reading"


def test_filings_that_only_mention_item_101_are_announced(sec, caplog):
    sec.add_filing(EARNINGS, "Item 2.02 Results. See Item 1.01.", items=("2.02", "9.01"))
    assert find_agreements(*WEEK).filings_found == 0
    assert caplog.messages == ["The search found filings (1), but none of them reports Item 1.01. They only mention it."]
    caplog.clear()
    sec.add_filing(SUPPLY)
    assert find_agreements(*WEEK).filings_found == 1
    assert not any("only mention it" in message for message in caplog.messages)


def test_the_record_of_a_filing(sec):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement.")
    [record] = find_agreements(*WEEK).agreements
    assert (record.company, record.ticker, record.cik, record.form, record.filed_date) == (
        "NETLIST INC", "NLST", "1282631", "8-K", "2026-08-05")
    assert record.url == f"https://www.sec.gov/Archives/edgar/data/1282631/000000000126000001/{SUPPLY}-index.htm"
    assert (record.pile, record.reason, record.text_scope) == ("worth_reading", "commercial_tag", "full_text")
    assert record.items == ("1.01", "9.01")


def test_a_subsidiary_of_the_company_is_not_the_other_side(sec):
    sec.add_filing(SUPPLY, HEADER + "Netlist entered into a Supply Agreement with Netlist Asia, Ltd. and Sample Wafers, Inc.")
    for record in (*find_agreements(*WEEK).agreements, read_filing(SUPPLY)[0]):
        assert [name.text for signing in record.signings for name in signing.names] == ["Sample Wafers, Inc."]


def test_worth_reading_comes_first_and_the_newest_first_among_equals(sec):
    names = ["Credit Agreement", "Supply Agreement", "Settlement Agreement"]
    for n, day in enumerate([4, 5, 6, 7, 4, 5]):
        sec.add_filing(accession(n), HEADER + f"the Company entered into a {names[n % 3]}.", filed=f"2026-08-0{day}")
    result = find_agreements(*WEEK, include_noise=True)
    assert [(a.pile, a.filed_date[-1]) for a in result.agreements] == [
        ("worth_reading", "5"), ("worth_reading", "4"), ("unsure", "6"), ("unsure", "5"), ("noise", "7"), ("noise", "4")]


def test_a_new_contract_stands_in_front_of_a_newer_change(sec):
    sec.add_filing(accession(0), HEADER + "the Company entered into a Supply Agreement.", filed="2026-08-03")
    sec.add_filing(accession(1), HEADER + "the Company entered into an amendment to the Supply Agreement.", filed="2026-08-07")
    assert [a.filed_date for a in find_agreements(*WEEK).agreements] == ["2026-08-03", "2026-08-07"]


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
    assert find_agreements(*WEEK, limit=1, skip=1).next_skip == 2
    rest = find_agreements(*WEEK, limit=2, skip=first.next_skip)
    assert [a.filed_date for a in rest.agreements] == ["2026-08-04"]
    assert rest.next_skip is None


def test_a_filing_that_arrives_between_two_parts_is_shown_without_skip(sec):
    for n in range(4):
        sec.add_filing(accession(n), filed=f"2026-08-0{3 + n}")
    first = find_agreements(*WEEK, limit=2)
    sec.add_filing(SUPPLY, filed="2026-08-07")
    second = find_agreements(*WEEK, limit=2, skip=first.next_skip)
    assert SUPPLY not in [a.accession for a in second.agreements]  # the limit that the messages and the README name
    assert find_agreements(*WEEK, limit=2).agreements[0].accession == SUPPLY


def test_skipping_every_filing_is_an_error_that_names_their_number(sec):
    assert find_agreements(*WEEK, skip=1).filings_found == 0  # nothing to skip is an empty result
    sec.add_filing(SUPPLY)
    sec.add_filing(LOAN)
    for skip in (2, 99):
        with pytest.raises(UsageError, match="only 2 "):
            find_agreements(*WEEK, skip=skip)


def test_one_company_by_ticker_or_cik(sec):
    sec.add_filing(SUPPLY)
    assert find_agreements(*WEEK, ticker="nlst").agreements[0].ticker == "NLST"
    find_agreements(*WEEK, cik="1282631")
    assert [s["ciks"] for s in sec.searches] == ["0001282631"] * 2


@pytest.mark.parametrize("arguments", [
    {"ticker": "NLST", "cik": "1282631"}, {"cik": "Netlist"}, {"cik": "\u00b2"}, {"end_date": date(2026, 8, 1)},
    {"ticker": ""}, {"cik": ""}, {"ticker": " "}, {"ticker": "", "cik": "1282631"},
    {"start_date": date.today() + timedelta(days=1)},
])
def test_a_wrong_request_is_refused_before_anything_is_sent(sec, arguments):
    with pytest.raises(UsageError):
        find_agreements(**{"start_date": date(2026, 8, 3), **arguments})
    assert sec.requests == []


@pytest.mark.parametrize("ticker", ["BRK-B", "BRK.B", "brk.b"])
def test_the_ticker_in_the_record_is_the_one_that_sec_lists(sec, ticker):
    sec.add_filing(SUPPLY, cik="0001067983")
    assert find_agreements(*WEEK, ticker=ticker).agreements[0].ticker == "BRK-B"
    assert [s["ciks"] for s in sec.searches] == ["0001067983"]


@pytest.mark.parametrize("ticker", ["NOSUCHTICKER", "1282631"])
def test_an_unknown_ticker_is_an_error_not_an_empty_list(sec, ticker):
    with pytest.raises(UsageError, match=f"no company with the ticker '{ticker}'"):
        find_agreements(*WEEK, ticker=ticker)
    assert sec.searches == []


def test_a_ticker_that_moved_is_looked_up_again_each_time(sec):
    for cik in (1593538, 2152623):  # Navient. The list inside edgartools 6.7.0 has the first one
        sec.tickers["NAVI"] = cik
        find_agreements(*WEEK, ticker="NAVI")
        assert int(sec.searches[-1]["ciks"]) == cik


def test_a_ticker_is_found_again_in_a_list_that_did_not_change(sec):
    def answer(request):
        if request.url.path != "/files/company_tickers.json":
            return sec.normal_answer(request)
        if "If-Modified-Since" in request.headers:  # edgartools has a copy, so SEC does not send the list
            return httpx2.Response(304)
        tickers = sec.normal_answer(request)
        tickers.headers["Last-Modified"] = "Tue, 04 Aug 2026 12:00:00 GMT"
        return tickers

    sec.add_filing(SUPPLY)
    sec.answer = answer
    for _ in range(2):
        assert find_agreements(*WEEK, ticker="NLST").filings_found == 1


def no_answer(request):
    raise httpx2.ConnectError("no route to host")


@pytest.mark.parametrize("answer, reason", [
    (lambda r: httpx2.Response(403), "refused the request with HTTP 403"),
    (lambda r: httpx2.Response(429), "refused the request with HTTP 429"),
    (lambda r: httpx2.Response(503), "HTTP 503"),
    (no_answer, "no route to host"),
    (lambda r: httpx2.Response(200, html="<html>Under maintenance</html>"), "Under maintenance"),
    (lambda r: httpx2.Response(200, text='{"0":{"cik_str":1282631,"ticker":"NLST","ti'), "list of tickers cannot be used"),
    (lambda r: httpx2.Response(200, json={"message": "Internal server error"}), "Internal server error"),
    (lambda r: httpx2.Response(200, json={"0": {"cik_str": None, "ticker": "NLST"}}), "list of tickers cannot be used"),
    (lambda r: httpx2.Response(200, json=[]), "list of tickers cannot be used"),
    (lambda r: httpx2.Response(200, json={}), "no companies"),
], ids=["403", "429", "503", "no answer", "maintenance", "cut", "message", "no CIK", "other JSON", "empty"])
@pytest.mark.parametrize("ticker", ["NLST", "NOSUCHTICKER"])
def test_without_a_good_list_of_tickers_nothing_is_searched(sec, ticker, answer, reason):
    find_agreements(*WEEK, ticker="NLST")  # an earlier list must not be used
    sec.requests.clear()
    sec.answer = lambda r: answer(r) if r.url.path == "/files/company_tickers.json" else sec.normal_answer(r)
    with pytest.raises(EdgarSearchError, match=reason):
        find_agreements(*WEEK, ticker=ticker)
    assert sec.searches == []
    sec.answer = sec.normal_answer
    assert find_agreements(*WEEK, ticker="NLST").filings_found == 0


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
    assert record.pile == "worth_reading"


def test_a_mention_of_a_loan_does_not_hide_a_supply_agreement(sec):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement. Its existing Credit Agreement is unchanged.")
    sec.add_filing(LOAN, HEADER + "the Company entered into a Credit Agreement with a bank.")
    result = find_agreements(*WEEK)
    assert [(a.accession, {t.tag for t in a.tags}) for a in result.agreements] == [(SUPPLY, {"supply", "debt"})]
    assert result.noise == 1
    everything = find_agreements(*WEEK, include_noise=True)
    assert [(a.accession, a.pile) for a in everything.agreements] == [(SUPPLY, "worth_reading"), (LOAN, "noise")]


# ---- an incomplete answer is never a short list ----

def error_in_json(request, start):
    return httpx2.Response(200, json={"message": "Internal server error"})


def no_connection(request, start):
    raise httpx2.ConnectError("no route to host")


@pytest.mark.parametrize("outage, reason", [(error_in_json, "Internal server error"), (no_connection, "no route to host")])
def test_a_search_outage_is_an_error(sec, outage, reason):
    sec.answer = lambda request: outage(request, 0)
    with pytest.raises(EdgarSearchError, match=reason):
        find_agreements(*WEEK)


def answer_pages(sec, page):
    """Answer the search with page(start, number of the sweep), which gives a total and filing numbers."""
    for n in range(300):
        sec.add_filing(accession(n))
    hits, sweeps = sec.hits, []

    def answer(request):
        if request.url.host != "efts.sec.gov":
            return sec.normal_answer(request)
        start = int(request.url.params.get("from", 0))
        if start == 0:
            sweeps.append(start)
        total, numbers = page(start, len(sweeps))
        return httpx2.Response(200, json={"hits": {"total": {"value": total}, "hits": [hits[n] for n in numbers]}})
    sec.answer = answer
    return sweeps


@pytest.mark.parametrize("page, total, given", [
    (lambda start, sweep: (12, []), 12, 0),
    (lambda start, sweep: (150, range(100) if start == 0 else []), 150, 100),
    (lambda start, sweep: (150, range(100 if start == 0 else 50)), 150, 100),
    (lambda start, sweep: (250 if start == 0 else 200, range(start, min(start + 100, 200))), 250, 200),
    (lambda start, sweep: (150, range(100)) if start == 0 else (0, []), 150, 100),
], ids=["no results", "page 2 is empty", "page 2 repeats page 1", "the total shrinks", "the total becomes 0"])
def test_missing_results_are_an_error_that_names_both_numbers(sec, page, total, given):
    sweeps = answer_pages(sec, page)
    with pytest.raises(EdgarSearchError, match=f"reported {total} search results but gave only {given} different"):
        find_agreements(*WEEK)
    assert len(sweeps) == 3


@pytest.mark.parametrize("page, total, last", [
    (lambda start, sweep: (0, range(100)), 0, 100),
    (lambda start, sweep: (60, range(100)), 60, 100),
    (lambda start, sweep: (150, range(start, start + 100)), 150, 200),
], ids=["no results", "fewer than on page 1", "fewer than on two pages"])
def test_more_results_than_reported_is_an_error(sec, page, total, last):
    answer_pages(sec, page)
    with pytest.raises(EdgarSearchError, match=f"reported {total} search results but gave number {last}"):
        find_agreements(*WEEK)


def test_a_later_page_that_fails_is_an_error(sec):
    answer_pages(sec, lambda start, sweep: (150, range(100)))
    pages = sec.answer
    sec.answer = lambda request: httpx2.Response(500) if "from" in request.url.params else pages(request)
    with pytest.raises(EdgarSearchError, match="HTTP 500"):
        find_agreements(*WEEK)


def test_results_that_change_places_between_two_pages_are_found_by_reading_again(sec):
    # In the first round, filings 90 to 99 move to page 2 after page 1 was read, and 100 to 109 are never seen.
    sweeps = answer_pages(sec, lambda start, sweep: (
        150, range(100) if start == 0 else [*range(90, 100), *range(110, 150)] if sweep == 1 else range(100, 150)))
    result = find_agreements(*WEEK, limit=1)
    assert (result.filings_found, len(sweeps)) == (150, 2)


def test_two_incomplete_rounds_are_put_together(sec):
    rounds = [{0: range(100), 100: range(50)}, {0: range(50, 150), 100: range(50, 100)}]  # 100 different ones in each
    answer_pages(sec, lambda start, sweep: (150, rounds[sweep - 1][start]))
    assert find_agreements(*WEEK, limit=1).filings_found == 150


def test_a_filing_that_arrives_during_the_search_is_included(sec):
    answer_pages(sec, lambda start, sweep: (150, range(100)) if start == 0 else (151, range(100, 151)))
    assert find_agreements(*WEEK, limit=1).filings_found == 151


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


def fail_at_first(sec, url_part, *failures):
    """These answers come first, one after another, for the addresses with url_part."""
    left = list(failures)

    def answer(request):
        if url_part not in str(request.url) or not left:
            return sec.normal_answer(request)
        failure = left.pop(0)
        return failure(request) if callable(failure) else failure
    sec.answer = answer


SEARCH, TICKERS = "efts.sec.gov", "company_tickers.json"
BROKEN = [
    httpx2.Response(500), httpx2.Response(502), httpx2.Response(503, html="<html>Service Unavailable</html>"),
    httpx2.Response(504), httpx2.Response(200, json={"message": "Internal server error"}),
    httpx2.Response(200, html="<html>Under maintenance</html>"), httpx2.Response(200, text='{"hits": {"total": '),
]


@pytest.mark.parametrize("failures", [1, 3])
@pytest.mark.parametrize("broken", BROKEN)
@pytest.mark.parametrize("part", [SEARCH, TICKERS])
def test_after_a_broken_answer_sec_is_asked_again(sec, caplog, part, broken, failures):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement.")
    fail_at_first(sec, part, *[broken] * failures)
    result = find_agreements(*WEEK, ticker="NLST")
    assert [a.accession for a in result.agreements] == [SUPPLY]
    assert sum(part in str(r.url) for r in sec.requests) == failures + 1
    assert sec.waits == [2, 5, 10][:failures]
    assert [r.message.rpartition(". ")[2] for r in caplog.records if r.levelname == "WARNING"] == [
        f"Asking again in {wait} seconds" for wait in sec.waits]


@pytest.mark.parametrize("answer", [
    httpx2.Response(200, json={"timed_out": True, "hits": NOTHING}),
    httpx2.Response(200, json={"_shards": {"total": 5, "successful": 2, "failed": 3}, "hits": NOTHING}),
    httpx2.Response(200, json={"hits": {"total": {"value": 1}, "hits": [{"_id": "x"}]}}),
], ids=["timed out", "a part failed", "unusable result"])
def test_after_a_part_of_an_answer_sec_is_asked_again(sec, answer):
    sec.add_filing(SUPPLY)
    fail_at_first(sec, SEARCH, answer)
    assert (find_agreements(*WEEK).filings_found, sec.waits) == (1, [2])


def test_the_list_of_tickers_is_asked_for_again_without_a_connection(sec):
    sec.add_filing(SUPPLY)
    fail_at_first(sec, TICKERS, no_answer, no_answer)
    assert (find_agreements(*WEEK, ticker="NLST").filings_found, sec.waits) == (1, [2, 5])


def test_only_the_page_that_failed_is_asked_for_again(sec):
    for n in range(150):
        sec.add_filing(accession(n))
    fail_at_first(sec, "from=100", httpx2.Response(500))
    assert find_agreements(*WEEK, limit=1).filings_found == 150
    assert [s.get("from") for s in sec.searches] == [None, "100", "100"]


@pytest.mark.parametrize("part", [SEARCH, TICKERS])
def test_an_outage_that_lasts_is_an_error_after_four_tries(sec, part):
    fail_at_first(sec, part, *[httpx2.Response(500)] * 9)
    with pytest.raises(EdgarSearchError, match=r"tries: 4\)\. Try again later\. SEC answered with HTTP 500 to https://"):
        find_agreements(*WEEK, ticker="NLST")
    assert sum(part in str(r.url) for r in sec.requests) == 4
    assert sec.waits == [2, 5, 10]


@pytest.fixture
def clock(sec, monkeypatch):
    """Answers and waits take no time, but this clock counts them. clock["answer"] is the time for one answer."""
    clock = {"now": 0, "answer": 0}
    handle = sec.handle

    def slow(request):
        clock["now"] += clock["answer"]
        return handle(request)

    def wait(seconds):
        clock["now"] += seconds
        sec.waits.append(seconds)
    sec.handle = slow
    monkeypatch.setattr("harbinger.edgar_search.monotonic", lambda: clock["now"])
    monkeypatch.setattr("harbinger.edgar_search.sleep", wait)
    return clock


@pytest.mark.parametrize("seconds, tries", [(0, 4), (28, 2), (29, 1)])
def test_a_new_try_has_to_fit_into_30_seconds(sec, clock, seconds, tries):
    clock["answer"] = seconds
    fail_at_first(sec, SEARCH, *[httpx2.Response(504)] * 9)
    with pytest.raises(EdgarSearchError, match=f"tries: {tries}\\).*HTTP 504"):
        find_agreements(*WEEK)
    assert len(sec.searches) == tries


def test_the_30_seconds_are_for_all_requests_together(sec, clock):
    for n in range(300):
        sec.add_filing(accession(n))
    failures = {}  # every address fails three times before it answers

    def answer(request):
        failures[request.url] = failures.get(request.url, 0) + 1
        return httpx2.Response(500) if failures[request.url] <= 3 else sec.normal_answer(request)
    sec.answer = answer
    with pytest.raises(EdgarSearchError, match=r"tries: 3\).*HTTP 500"):
        find_agreements(*WEEK, ticker="NLST")
    assert (sec.waits, clock["now"]) == ([2, 5, 10, 2, 5], 24)


def test_good_answers_that_take_long_leave_the_time_for_new_tries(sec, clock):
    for n in range(300):
        sec.add_filing(accession(n))
    clock["answer"] = 20
    fail_at_first(sec, "from=200", httpx2.Response(500))
    assert find_agreements(*WEEK, limit=1).filings_found == 300
    assert sec.waits == [2]


THREE = [{"_id": f"{accession(n)}:body.htm", "_source": {
    "adsh": accession(n), "ciks": ["1282631"], "form": "8-K", "file_date": "2026-08-05", "items": ["1.01"]}} for n in range(3)]


@pytest.mark.parametrize("first", [
    {"timed_out": True, "hits": {"total": {"value": 3}, "hits": THREE}},
    {"_shards": {"failed": 1}, "hits": {"total": {"value": 3}, "hits": []}},
    {"hits": {"total": {"value": 3, "relation": "gte"}, "hits": THREE}},
    {"hits": {"total": {"value": 3}, "hits": [*THREE[:2], {"_id": "x"}]}},
    {"hits": {"total": {"value": 3}, "hits": None}},
    {"hits": {"total": {"value": 1}, "hits": THREE}},
    {"hits": {"total": None, "hits": THREE}},
    {"hits": {"hits": THREE}},
    {"hits": {"total": 3, "hits": []}},
    '{"timed_out":false,"_shards":{"total":50},"hits":{"total":{"value":3,"relation":"eq"},"hits":[{"_id":',
], ids=["timed out", "a part failed", "at least 3", "unusable result", "no list", "more than reported", "no total", "no number", "a plain number",
        "broke off"])
@pytest.mark.parametrize("found", [0, 2, 3])
def test_a_new_try_with_fewer_results_does_not_pass_for_all_of_them(sec, first, found):
    for n in range(found):
        sec.add_filing(accession(n))
    first = httpx2.Response(200, text=first) if isinstance(first, str) else httpx2.Response(200, json=first)
    fail_at_first(sec, SEARCH, first)
    if found == 3:
        assert find_agreements(*WEEK).filings_found == 3
    else:
        with pytest.raises(EdgarSearchError, match=f"reported 3 search results but gave only {found} different"):
            find_agreements(*WEEK)
        with pytest.raises(EdgarSearchError, match="reported 3 search results"):  # and not "there is no such filing"
            fail_at_first(sec, SEARCH, first)
            read_filing(accession(9))


def test_a_filing_that_only_a_broken_answer_had_is_missed(sec):
    sec.add_filing(SUPPLY)
    broken = {"timed_out": True, "hits": {"total": {"value": 1}, "hits": THREE[:1]}}
    fail_at_first(sec, SEARCH, httpx2.Response(200, json=broken))
    with pytest.raises(EdgarSearchError, match="reported 2 search results but gave only 1 different"):
        find_agreements(*WEEK)
    fail_at_first(sec, SEARCH, httpx2.Response(200, json=broken))
    with pytest.raises(EdgarSearchError):  # and not "there is no such filing"
        read_filing(accession(0))


def test_a_page_that_is_repeated_once_does_not_end_the_search(sec):
    for n in range(150):
        sec.add_filing(accession(n))
    fail_at_first(sec, "from=100", httpx2.Response(200, json={"hits": {"total": {"value": 150}, "hits": sec.hits[:100]}}))
    assert find_agreements(*WEEK, limit=1).filings_found == 150
    assert (len(sec.searches), sec.waits) == (3, [2])


@pytest.mark.parametrize("field, other", [("ciks", ["0001067983"]), ("file_date", "2025-08-05")])
def test_the_answer_to_another_search_does_not_count(sec, field, other):
    sec.add_filing(SUPPLY)
    wrong = {"_id": "x", "_source": {**THREE[0]["_source"], field: other}}
    fail_at_first(sec, SEARCH, httpx2.Response(200, json={"hits": {"total": {"value": 40}, "hits": [wrong] * 40}}))
    assert (find_agreements(*WEEK, cik="1282631").filings_found, sec.waits) == (1, [2])


def test_a_list_of_tickers_that_does_not_come_is_asked_for_again(sec, clock):
    sec.add_filing(SUPPLY)

    def stall(request):
        clock["now"] += request.extensions["timeout"]["read"]
        raise httpx2.ReadTimeout("no data")
    fail_at_first(sec, TICKERS, stall, stall)
    assert (find_agreements(*WEEK, ticker="NLST").filings_found, sec.waits) == (1, [2, 5])


def test_edgartools_repeats_a_search_without_a_connection(sec):
    stamina.set_testing(True, attempts=2)
    sec.add_filing(SUPPLY)
    fail_at_first(sec, SEARCH, no_answer)
    assert (find_agreements(*WEEK).filings_found, len(sec.searches), sec.waits) == (1, 2, [])


def bad_certificate(request):
    raise httpx2.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")


def bad_proxy(request):
    raise ValueError("Unknown scheme for proxy URL")


@pytest.mark.parametrize("answer, error", [
    (httpx2.Response(400), "HTTP 400"), (httpx2.Response(404), "HTTP 404"), (httpx2.Response(410), "HTTP 410"),
    (bad_certificate, "CERTIFICATE_VERIFY_FAILED"), (bad_proxy, "Unknown scheme"),
], ids=["400", "404", "410", "certificate", "proxy"])
@pytest.mark.parametrize("part", [SEARCH, TICKERS])
def test_an_error_that_would_come_again_is_not_repeated(sec, part, answer, error):
    fail_at_first(sec, part, answer)
    with pytest.raises(EdgarSearchError, match=f"^(?!no usable answer).*{error}"):
        find_agreements(*WEEK, ticker="NLST")
    assert (sum(part in str(r.url) for r in sec.requests), sec.waits) == (1, [])


@pytest.mark.parametrize("refusal", [
    httpx2.Response(403), httpx2.Response(429),
    httpx2.Response(200, html="<html>Your Request Originates from an Undeclared Automated Tool</html>"),
], ids=["403", "429", "a page that says so"])
@pytest.mark.parametrize("before", [[], [httpx2.Response(500)]], ids=["at once", "after a broken answer"])
@pytest.mark.parametrize("part", [SEARCH, TICKERS])
def test_after_a_refusal_nothing_more_is_sent(sec, part, before, refusal):
    fail_at_first(sec, part, *before, refusal)
    with pytest.raises(EdgarSearchError, match="^SEC refused the request.*EDGAR_USER_AGENT"):
        find_agreements(*WEEK, ticker="NLST")
    assert part in str(sec.requests[-1].url)
    assert sum(part in str(r.url) for r in sec.requests) == len(before) + 1


@pytest.mark.parametrize("answer, error", [
    (no_answer, "no route to host"),
    (httpx2.Response(200, json={"hits": {"total": {"value": 10_000}, "hits": []}}), "fewer days"),
], ids=["no connection, which edgartools tries again itself", "too many results"])
def test_a_search_that_would_fail_again_is_not_repeated(sec, answer, error):
    fail_at_first(sec, SEARCH, answer)
    with pytest.raises((EdgarSearchError, UsageError), match=error):
        find_agreements(*WEEK)
    assert (len(sec.searches), sec.waits) == (1, [])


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


@pytest.mark.parametrize("filed", ["2026-08-02", "2026-08-08", "2025-08-05"])
def test_a_result_from_another_day_is_an_error(sec, filed):
    sec.add_filing(SUPPLY)
    sec.add_filing(LOAN, filed=filed)
    with pytest.raises(EdgarSearchError, match="its date was not asked for"):
        find_agreements(*WEEK)


def test_a_result_from_another_company_is_an_error(sec):
    sec.add_filing(SUPPLY)
    everything = sec.normal_answer(httpx2.Request("GET", "https://efts.sec.gov/LATEST/search-index"))
    sec.answer = lambda request: everything
    with pytest.raises(EdgarSearchError, match="it is not from CIK 1067983"):
        find_agreements(*WEEK, cik="1067983")


def test_companies_that_file_together_are_not_mixed_up(sec):
    sec.add_filing(SUPPLY)
    source = sec.hits[0]["_source"]
    source["ciks"] = ["0000000777", "0001282631"]
    source["display_names"] = ["NETLIST SUBSIDIARY LLC  (CIK 0000000777)", "NETLIST INC  (NLST)  (CIK 0001282631)"]
    for asked, company, cik in [({"ticker": "NLST"}, "NETLIST INC", "1282631"), ({"cik": "1282631"}, "NETLIST INC", "1282631"),
                                ({"cik": "777"}, "NETLIST SUBSIDIARY LLC", "777"), ({}, "NETLIST SUBSIDIARY LLC", "777")]:
        [record] = find_agreements(*WEEK, **asked).agreements
        assert (record.company, record.cik, record.reason) == (company, cik, "no_tag")
        assert f"/{cik}/" in record.url
    assert find_agreements(*WEEK, cik="1282631").agreements[0].ticker == "NLST"


# Digimarc got a new CIK on 2026-05-18. edgartools ships a list of such pairs.
DIGIMARC, DIGIMARC_BEFORE = "0002119322", "0001438231"


@pytest.mark.parametrize("asked", [{"ticker": "DMRC"}, {"cik": "2119322"}, {"cik": "1438231"}])
def test_a_company_with_a_new_cik_is_searched_under_both(sec, asked):
    sec.tickers["DMRC"] = int(DIGIMARC)
    sec.add_filing(SUPPLY, cik=DIGIMARC, company="DIGIMARC HOLDINGS", filed="2026-08-05")
    sec.add_filing(LOAN, cik=DIGIMARC_BEFORE, company="DIGIMARC CORP", filed="2026-03-03")
    sec.add_filing(EARNINGS, filed="2026-08-05")  # another company
    result = find_agreements(date(2026, 1, 1), **asked)
    assert [(a.accession, a.company, a.cik) for a in result.agreements] == [
        (SUPPLY, "DIGIMARC HOLDINGS", "2119322"), (LOAN, "DIGIMARC CORP", "1438231")]
    assert result.filings_found == 2
    assert {s["ciks"] for s in sec.searches} == {DIGIMARC, DIGIMARC_BEFORE}
    if "ticker" in asked:
        assert {a.ticker for a in result.agreements} == {"DMRC"}


@pytest.mark.parametrize("asked", [DIGIMARC, DIGIMARC_BEFORE])
def test_a_filing_under_both_ciks_is_listed_once_with_the_one_that_was_asked_for(sec, asked):
    sec.add_filing(SUPPLY)
    sec.hits[0]["_source"]["ciks"] = [DIGIMARC_BEFORE, DIGIMARC]
    [record] = find_agreements(*WEEK, cik=asked).agreements
    assert record.cik == str(int(asked))


def test_an_outage_under_the_earlier_cik_is_an_error(sec):
    sec.add_filing(SUPPLY, cik=DIGIMARC)
    sec.answer = lambda r: httpx2.Response(503) if r.url.params.get("ciks") == DIGIMARC_BEFORE else sec.normal_answer(r)
    with pytest.raises(EdgarSearchError, match="HTTP 503"):
        find_agreements(*WEEK, cik=DIGIMARC)


def test_a_filing_without_a_company_name_is_listed_by_its_number(sec):
    sec.add_filing(SUPPLY)
    del sec.hits[0]["_source"]["display_names"]
    assert find_agreements(*WEEK).agreements[0].company == "CIK 1282631"


def test_a_search_without_an_end_date_has_both_dates(sec):
    find_agreements(WEEK[0])
    [asked] = sec.searches
    assert (asked["startdt"], asked["enddt"]) == ("2026-08-03", str(date.today() + timedelta(days=1)))


def test_a_search_can_start_today(sec):
    assert find_agreements(date.today()).filings_found == 0


def test_no_filings_is_an_empty_result(sec):
    result = find_agreements(*WEEK)
    assert (result.filings_found, result.agreements) == (0, ())


def test_more_results_than_edgar_lists_is_an_error(sec):
    sec.answer = lambda request: httpx2.Response(200, json={"hits": {"total": {"value": 10_000}, "hits": [
        {"_source": {"adsh": accession(1), "items": ["1.01"]}}]}})
    with pytest.raises(UsageError, match="fewer days"):
        find_agreements(*WEEK)


def test_a_filing_that_cannot_be_read_is_unsure_and_listed(sec):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement.")
    sec.add_filing(LOAN)
    del sec.bodies[LOAN]
    result = find_agreements(*WEEK)
    assert [(a.accession, a.pile, a.reason, a.text_scope) for a in result.agreements] == [
        (SUPPLY, "worth_reading", "commercial_tag", "full_text"), (LOAN, "unsure", "text_unavailable", "none")]
    assert result.filings_unread == 1


AUTOMATED_TOOL = "<html>Your Request Originates from an Undeclared Automated Tool</html>"


@pytest.mark.parametrize("refusal", [
    httpx2.Response(429), httpx2.Response(403), httpx2.Response(403, html=AUTOMATED_TOOL),
    httpx2.Response(403, html="<html>Access Denied</html>"),
    httpx2.Response(403, html="<html>Request Rate Threshold Exceeded</html>"),
    httpx2.Response(200, html=AUTOMATED_TOOL),
])
def test_reading_stops_when_sec_refuses(sec, refusal):
    for n in range(3):
        sec.add_filing(accession(n))
    read = []

    def answer(request):
        if request.url.host == "efts.sec.gov" or not read.append(request) and len(read) == 1:
            return sec.normal_answer(request)  # the first filing can still be read
        return refusal
    sec.answer = answer
    with pytest.raises(EdgarSearchError, match="reading stopped at .*(refused|identity)"):
        find_agreements(*WEEK)
    assert len(read) == 2


@pytest.mark.parametrize("outage", [
    httpx2.Response(404), httpx2.Response(500), httpx2.Response(503, html="<html>Service Unavailable</html>"),
    httpx2.Response(200, html="<html>Under maintenance</html>"), httpx2.Response(200),
])
def test_an_outage_while_reading_is_an_error(sec, outage):
    sec.add_filing(SUPPLY)
    sec.add_filing(LOAN)
    sec.answer = lambda r: sec.normal_answer(r) if r.url.host == "efts.sec.gov" else outage
    with pytest.raises(EdgarSearchError, match=f"none of the 2 filings could be read, for example https://.*{LOAN}"):
        find_agreements(*WEEK)


def test_a_filing_that_was_read_and_has_no_text_is_not_an_outage(sec):
    sec.add_filing(SUPPLY, " ")
    [found] = find_agreements(*WEEK).agreements
    assert (found.reason, found.text_scope) == ("text_unavailable", "none")


# edgartools keeps a copy of every answer with HTTP 200 and never asks for that filing again.

MAINTENANCE = httpx2.Response(200, html="<html><body>SEC.gov is under maintenance</body></html>")


def answer_filings_with(sec, answer):
    """The search works as usual, and every filing gets this answer."""
    sec.answer = lambda r: sec.normal_answer(r) if r.url.host == "efts.sec.gov" else answer(r)


@pytest.mark.parametrize("bad", [
    lambda text: "", lambda text: MAINTENANCE.text, lambda text: "404 Not Found", lambda text: AUTOMATED_TOOL,
    lambda text: text[:text.index("</SEC-HEADER>")], lambda text: text[:text.index("Supply")],
], ids=["empty", "maintenance", "not found", "refusal", "cut in the header", "cut in the text"])
def test_a_kept_answer_that_is_not_a_filing_is_asked_for_again(sec, bad):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement.")
    answer_filings_with(sec, lambda request: httpx2.Response(200, text=bad(sec.normal_answer(request).text)))
    with suppress(EdgarSearchError):  # an outage, except for the header, which is a filing without a document
        assert find_agreements(*WEEK).agreements[0].reason == "text_unavailable"
    sec.answer = sec.normal_answer
    [found] = find_agreements(*WEEK).agreements
    assert found.reason == "commercial_tag"
    assert read_filing(SUPPLY)[0].reason == "commercial_tag"
    assert {r.headers["User-Agent"] for r in sec.requests} == {"Test Client contact@test.invalid"}


def test_a_download_that_breaks_off_is_asked_for_again(sec):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement.")

    class HalfABody(httpx2.SyncByteStream):
        def __iter__(self):
            yield b"<SEC-DOCUMENT>"
            raise httpx2.ReadError("connection reset")

    handle, sec.handle = sec.handle, lambda request: (
        handle(request) if request.url.host == "efts.sec.gov" or SUPPLY in sec.downloads
        else httpx2.Response(200, headers=handle(request).headers, stream=HalfABody()))
    [found] = find_agreements(*WEEK).agreements
    assert (found.reason, sec.downloads) == ("commercial_tag", [SUPPLY] * 2)


def test_a_filing_that_was_read_is_not_downloaded_again(sec):
    sec.add_filing(SUPPLY, HEADER + "the Company entered into a Supply Agreement.")
    for _ in range(2):
        assert find_agreements(*WEEK).agreements[0].reason == "commercial_tag"
    assert sec.downloads == [SUPPLY]


def test_a_refusal_after_a_bad_kept_answer_stops_the_reading(sec):
    for n in range(3):
        sec.add_filing(accession(n))
    answer_filings_with(sec, lambda request: MAINTENANCE)
    with pytest.raises(EdgarSearchError, match="none of the 3"):
        find_agreements(*WEEK)
    sec.requests.clear()
    answer_filings_with(sec, lambda request: httpx2.Response(403))
    with pytest.raises(EdgarSearchError, match="reading stopped at"):
        find_agreements(*WEEK)
    assert len(sec.downloads) == 1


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
