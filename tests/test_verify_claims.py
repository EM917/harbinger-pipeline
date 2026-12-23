"""The example case at the top of scripts/verify_claims.py works as written."""

from __future__ import annotations

import re
import sys
from textwrap import dedent

import pytest

import verify_claims

SOURCE = "<p>The Supply Agreement runs for five years and is worth $15 million.</p>"


@pytest.fixture
def case(monkeypatch, tmp_path):
    """Build the documented case in a throwaway folder and return a function that checks it."""
    doc = verify_claims.__doc__
    filing, write_up, registry = [tmp_path / path for path in re.findall(r"^    (cases/my-case/\S+)", doc, re.M)]
    for path in (filing, write_up):
        path.parent.mkdir(parents=True)
    filing.write_text(SOURCE, encoding="utf-8")
    registry.write_text(dedent(re.search(r"^        claims:\n(?:          .*\n)+", doc, re.M).group()), encoding="utf-8")
    monkeypatch.setattr(verify_claims, "__file__", str(tmp_path / "scripts" / "verify_claims.py"))
    monkeypatch.setattr(sys, "argv", ["verify_claims.py", "--case", "my-case"])

    def check(text: str) -> int:
        write_up.write_text(text, encoding="utf-8")
        return verify_claims.main()

    return check


def test_the_example_passes_and_writes_a_report(case, tmp_path):
    assert case("It is worth $15 million.") == 0
    assert "VERIFIED" in (tmp_path / "cases" / "my-case" / "verify_report.md").read_text(encoding="utf-8")


def test_a_number_that_is_not_in_the_source_fails(case, capsys):
    assert case("It is worth $90 million.") == 1
    assert "UNATTRIBUTED tokens=1" in capsys.readouterr().out


def test_the_documented_limit_is_real(case):
    assert case("It is worth $5 million.") == 0


def test_a_missing_folder_is_explained(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["verify_claims.py", "--case", "no-such-case"])
    assert verify_claims.main() == 2
    assert "You have to make it" in capsys.readouterr().err
