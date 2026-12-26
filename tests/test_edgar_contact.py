"""Network commands must not reach SEC without a contact in EDGAR_USER_AGENT."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import edgar_monitor  # noqa: E402
import run_weekly_scan  # noqa: E402

COMMANDS = [
    (edgar_monitor, ["edgar_monitor.py", "--execute", "--output", "{tmp}/digest.md"]),
    (run_weekly_scan, ["run_weekly_scan.py", "--week", "2026-W40", "--execute", "--db-path", "{tmp}/scan.db"]),
]


class NoNetwork:
    """Stands in for requests.Session; any request is a test failure."""

    def get(self, *args, **kwargs):
        raise AssertionError("a request was sent without a contact")


@pytest.mark.parametrize("value", [
    None, "", "   ", "Your Name you@example.com",
    "Your Name you@your-domain",  # copied from the README
    "${EDGAR_USER_AGENT}",        # what an MCP client passes on when the variable is not set
])
@pytest.mark.parametrize("module, argv", COMMANDS, ids=["edgar_monitor", "run_weekly_scan"])
def test_execute_stops_without_a_contact(module, argv, value, monkeypatch, tmp_path, capsys):
    if value is None:
        monkeypatch.delenv("EDGAR_USER_AGENT", raising=False)
    else:
        monkeypatch.setenv("EDGAR_USER_AGENT", value)
    monkeypatch.setattr("requests.Session", NoNetwork)
    monkeypatch.setattr(sys, "argv", [a.format(tmp=tmp_path) for a in argv])

    assert module.main() == 2
    assert "EDGAR_USER_AGENT" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_the_contact_is_sent_as_the_user_agent(monkeypatch):
    sent = {}

    class Session:
        def get(self, url, params=None, headers=None, timeout=None):
            sent.update(headers)
            return type("R", (), {"status_code": 200, "headers": {}, "content": b""})()

    monkeypatch.setenv("EDGAR_USER_AGENT", "Test Client contact@test.invalid")
    edgar_monitor._http_get_with_retries(Session(), "https://www.sec.gov/x", None, logging.getLogger("t"))
    assert sent["User-Agent"] == "Test Client contact@test.invalid"
