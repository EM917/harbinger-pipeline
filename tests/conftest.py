"""An offline stand-in for EDGAR, so the runner can be tested end to end."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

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


class FakeEdgar:
    """Serves search pages and filings from memory. Set `search` to change the answer."""

    def __init__(self):
        self.filings: dict[str, tuple[dict, str]] = {}
        self.search = self.normal_search
        self.search_calls = 0

    def add_filing(self, accession: str, body: str, ticker: str = "TEST", items=("1.01", "9.01")) -> None:
        source = {
            "adsh": accession, "items": list(items), "sics": ["3674"], "ciks": ["0000000001"],
            "display_names": [f"Test Filer Inc.  ({ticker})  (CIK 0000000001)"],
            "file_date": "2026-09-29", "file_type": "8-K",
        }
        self.filings[accession] = (source, body)

    def normal_search(self, params: dict) -> Response:
        hits = [{"_source": source} for source, _ in self.filings.values()]
        page = hits[params["from"]:params["from"] + edgar_monitor.PAGINATION_PAGE_SIZE]
        return Response(body=json.dumps({"hits": {"total": {"value": len(hits)}, "hits": page}}))

    def get(self, url, params=None, headers=None, timeout=None) -> Response:
        if url == edgar_monitor.EDGAR_FTS_URL:
            self.search_calls += 1
            return self.search(params)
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
