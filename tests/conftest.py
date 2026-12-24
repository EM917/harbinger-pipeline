"""Offline stand-ins for EDGAR: one for the scripts, one for the installed package."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx2
import pytest
import stamina

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import edgar_monitor  # noqa: E402
import run_weekly_scan  # noqa: E402


class Response:
    def __init__(self, status: int = 200, body: str = "", content_type: str = "text/html"):
        self.status_code = status
        self.text = body
        self.content = body.encode("utf-8")
        self.headers = {"Content-Type": content_type}

    def json(self):
        return json.loads(self.text)


def search_answer(total, hits: list[dict], **more) -> Response:
    """A page of search results. A total that is not a number is sent as it is."""
    total = {"value": total, "relation": "eq"} if isinstance(total, int) else total
    return Response(body=json.dumps({"hits": {"total": total, "hits": hits}, **more}))


class FakeEdgar:
    """Serves search pages and filings from memory. Set `search` to change the answer,
    or `documents` to change the answer for everything that is not a search."""

    def __init__(self):
        self.filings: dict[str, tuple[dict, str]] = {}
        self.search = self.normal_search
        self.search_calls = 0
        self.documents = self.normal_document
        self.document_urls: list[str] = []

    def add_filing(self, accession: str, body: str, ticker: str = "TEST", items=("1.01", "9.01"), **fields) -> None:
        source = {
            "adsh": accession, "items": list(items), "sics": ["3674"], "ciks": ["0000000001"],
            "display_names": [f"Test Filer Inc.  ({ticker})  (CIK 0000000001)"],
            "file_date": "2026-09-29", "form": "8-K", "file_type": "8-K", **fields,
        }
        self.filings[accession] = (source, body)

    def normal_search(self, params: dict) -> Response:
        hits = [{"_id": f"{source['adsh']}:body.htm", "_source": source} for source, _ in self.filings.values()
                if params["startdt"] <= source["file_date"] <= params["enddt"]]
        page = hits[params["from"]:params["from"] + edgar_monitor.PAGINATION_PAGE_SIZE]
        return search_answer(len(hits), page)

    def get(self, url, params=None, headers=None, timeout=None) -> Response:
        if url == edgar_monitor.EDGAR_FTS_URL:
            self.search_calls += 1
            return self.search(params)
        self.document_urls.append(url)
        return self.documents(url)

    def normal_document(self, url: str) -> Response:
        accession = next(a for a in self.filings if a.replace("-", "") in url)
        if url.endswith("-index.htm"):
            return Response(body="<table><tr><td>1</td><td>8-K</td><td>body.htm</td><td>8-K</td><td>9</td></tr></table>")
        return Response(body=f"<p>{self.filings[accession][1]}</p>")


def no_cap_lookup(*args, **kwargs):
    raise AssertionError("market cap looked up although no limit was set")


@pytest.fixture
def edgar(monkeypatch, tmp_path) -> FakeEdgar:
    fake = FakeEdgar()
    monkeypatch.setenv("EDGAR_USER_AGENT", "Test Client contact@test.invalid")
    monkeypatch.setattr("requests.Session", lambda: fake)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    monkeypatch.setattr(run_weekly_scan, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(run_weekly_scan, "get_market_cap_mm", no_cap_lookup)
    return fake


@pytest.fixture
def scan(monkeypatch, tmp_path):
    """Run the weekly scan against a throwaway database. Returns (exit code, db path)."""
    db_path = tmp_path / "scan.db"

    def run(*args: str) -> tuple[int, Path]:
        argv = ["run_weekly_scan.py", "--db-path", str(db_path), "--cache-path", str(tmp_path / "caps.json"),
                "--execute", *args]
        monkeypatch.setattr(sys, "argv", argv)
        return run_weekly_scan.main(), db_path

    return run


class Body(httpx2.SyncByteStream):
    """The body of an answer as it comes from the network, so that edgartools can keep a copy of it."""

    def __init__(self, content: bytes):
        self.content = content

    def __iter__(self):
        yield self.content


class FakeSec:
    """Stands in for SEC's servers below edgartools, so that its own code runs in the tests.

    That includes the copies that edgartools keeps of every answer. The answers are synthetic
    and have the shape that edgartools reads. Set `answer` to a function to change them.
    """

    def __init__(self):
        self.hits: list[dict] = []
        self.bodies: dict[str, str] = {}
        self.tickers = {"NLST": 1282631, "BRK-B": 1067983}
        self.requests: list[httpx2.Request] = []
        self.waits: list[int] = []  # the seconds that harbinger waited before it asked again
        self.answer = self.normal_answer

    def add_filing(self, accession: str, body: str = "Item 1.01", items=("1.01", "9.01"), cik: str = "0001282631",
                   company: str = "NETLIST INC", filed: str = "2026-08-05", document: str = "body.htm") -> None:
        self.bodies[accession] = body
        self.hits.append({"_id": f"{accession}:{document}", "_source": {
            "adsh": accession, "ciks": [cik], "display_names": [f"{company}  (TICK)  (CIK {cik})"],
            "form": "8-K", "file_type": "8-K", "file_date": filed, "items": list(items), "sics": ["3674"],
        }})

    @property
    def searches(self) -> list[dict]:
        return [dict(r.url.params) for r in self.requests if r.url.host == "efts.sec.gov"]

    @property
    def downloads(self) -> list[str]:
        """The accession numbers of the filings that were asked for."""
        return [r.url.path.rpartition("/")[2].removesuffix(".txt") for r in self.requests if "/Archives/" in r.url.path]

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        """Takes the place of httpx2.HTTPTransport.handle_request, where a request would leave the computer."""
        self.requests.append(request)
        answer = self.answer(request)
        headers = {**answer.headers, "Date": "Wed, 05 Aug 2026 12:00:00 GMT"}  # without a date, no copy is kept
        return httpx2.Response(answer.status_code, headers=headers, stream=Body(answer.content), request=request)

    def normal_answer(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.host == "efts.sec.gov":
            start, cik = int(request.url.params.get("from", 0)), request.url.params.get("ciks")
            found = [h for h in self.hits if not cik or cik in h["_source"]["ciks"]]
            hits = {"total": {"value": len(found), "relation": "eq"}, "hits": found[start:start + 100]}
            return httpx2.Response(200, json={"hits": hits})
        if request.url.path == "/files/company_tickers.json":
            return httpx2.Response(200, json={str(n): {"cik_str": cik, "ticker": ticker, "title": "A COMPANY"}
                                              for n, (ticker, cik) in enumerate(self.tickers.items())})
        accession = request.url.path.rpartition("/")[2].removesuffix(".txt")
        if accession not in self.bodies:
            return httpx2.Response(404)
        return httpx2.Response(200, text=(
            f"<SEC-DOCUMENT>{accession}.txt : 20260805\n<SEC-HEADER>{accession}.hdr.sgml : 20260805\n"
            f"ACCESSION NUMBER:\t\t{accession}\nCONFORMED SUBMISSION TYPE:\t8-K\nFILED AS OF DATE:\t\t20260805\n"
            "</SEC-HEADER>\n<DOCUMENT>\n<TYPE>8-K\n<SEQUENCE>1\n<FILENAME>body.htm\n<TEXT>\n"
            f"<html><body><p>{self.bodies[accession]}</p></body></html>\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>\n"
        ))


@pytest.fixture
def sec(monkeypatch, tmp_path) -> FakeSec:
    monkeypatch.setenv("EDGAR_LOCAL_DATA_DIR", str(tmp_path / "edgartools"))  # before the import: it makes a cache folder
    monkeypatch.setenv("EDGAR_USER_AGENT", "Test Client contact@test.invalid")
    monkeypatch.setenv("EDGAR_IDENTITY", "")
    from edgar import httpclient

    fake = FakeSec()
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", lambda transport, request: fake.handle(request))
    monkeypatch.setattr("harbinger.edgar_search.sleep", fake.waits.append)
    monkeypatch.setattr(httpclient.HTTP_MGR, "cache_dir", tmp_path / "copies")
    monkeypatch.setattr(httpclient.HTTP_MGR, "rate_limiter_enabled", False)  # nothing is sent, so there is no need to wait
    httpclient.close_clients()
    stamina.set_testing(True, attempts=1)  # retry without waiting
    yield fake
    stamina.set_testing(False)
    httpclient.close_clients()
