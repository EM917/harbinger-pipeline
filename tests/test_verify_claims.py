"""The example case at the top of scripts/verify_claims.py works as written."""

from __future__ import annotations

import re
import sys
from textwrap import dedent

import pytest

import verify_claims

SOURCE = ("<p>The Supply Agreement runs for five years and is worth $15 million, with a discount of 5%. It covers 12,000 "
          "wafers a month.</p>")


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


# ---- what is checked ----

@pytest.mark.parametrize("text", [
    "The discount is 45% of the price.", "The discount is 45%.", "The discount is 45 %, not less.", "(45%)", "45.5%",
    "The price rose by 45 pp.", "The rate is 45 bps.", "It covers 9,000,000 wafers.", "It is worth $90M.",
])
def test_a_wrong_number_of_a_checked_kind_fails(case, capsys, text):
    assert case(text) == 1
    assert "UNATTRIBUTED tokens=1" in capsys.readouterr().out


def test_a_right_percentage_passes(case):
    assert case("The discount is 5 % of the price, so 5%.") == 0


@pytest.mark.parametrize("text", [
    "It covers 90,000 wafers a month.", "It covers 400 MW.", "It runs until 2055.", "The discount is 45 percent.",
    "The filing says: \"runs for nine years\".",
])
def test_what_the_script_says_it_does_not_check(case, text):
    assert case(text) == 0
