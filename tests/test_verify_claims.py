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


def test_the_documented_limits_are_real(case):
    assert case("It is worth $5 million.") == 0
    assert case("It is worth $15 trillion.") == 0
    assert case("It is worth $15MM.") == 1


def test_a_missing_folder_is_explained(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["verify_claims.py", "--case", "no-such-case"])
    assert verify_claims.main() == 2
    assert "You have to make it" in capsys.readouterr().err


# ---- what is checked ----

@pytest.mark.parametrize("text", [
    "The discount is 45% of the price.", "The discount is 45%.", "The discount is 45 %, not less.", "(45%)", "45.5%",
    "The price rose by 45 pp.", "The rate is 45 bps.", "It covers 9,000,000 wafers.", "It is worth $90M.",
    "It is worth $90bn.", "It is worth $90MM.", "It is worth $90 mn.", "It is worth $90mln.", "It is worth $ 90 million.",
    "It is worth $15 bn.", "It is worth $15bln.", "It is worth $90, not less.",
])
def test_a_wrong_number_of_a_checked_kind_fails(case, capsys, text):
    assert case(text) == 1
    assert "UNATTRIBUTED tokens=1" in capsys.readouterr().out


def test_a_right_percentage_passes(case):
    assert case("The discount is 5 % of the price, so 5%.") == 0


@pytest.mark.parametrize("source, text", [
    ('<p>Interest is <ix:nonFraction name="rate">8.50</ix:nonFraction>% a year.</p>', "Interest is 8.50% a year."),
    ("<table><tr><td>4.5</td><td>%</td></tr></table>", "It is 4.5%."),
    ("<table><tr><td>$</td><td>15</td><td>million</td></tr></table>", "It is worth $15 million."),
])
def test_a_right_number_passes_if_the_source_has_it_in_several_elements(case, tmp_path, source, text):
    (tmp_path / "cases/my-case/inputs/sec_filings/filing.htm").write_text(SOURCE + source, encoding="utf-8")
    assert case(text) == 0


@pytest.mark.parametrize("source", [
    "<table><tr><td>1</td><td>7%</td></tr></table>", "<p>The rate of loan 1\n   7% a year.</p>",
])
def test_two_numbers_side_by_side_are_not_one_number(case, tmp_path, source):
    (tmp_path / "cases/my-case/inputs/sec_filings/filing.htm").write_text(SOURCE + source, encoding="utf-8")
    assert case("It is 17%.") == 1


@pytest.mark.parametrize("text", [
    "It covers 90,000 wafers a month.", "It covers 400 MW.", "It runs until 2055.", "The discount is 45 percent.",
    "The filing says: \"runs for nine years\".",
])
def test_what_the_script_says_it_does_not_check(case, text):
    assert case(text) == 0


# ---- a run that checked nothing is an error ----

@pytest.mark.parametrize("registry", [None, "claims: [", "- a list", "case: {}", "claims: [{id: C1}]", b"claims: \xff"])
def test_a_missing_or_malformed_registry_exits_with_2(case, tmp_path, capsys, registry):
    path = tmp_path / "cases" / "my-case" / "verify_registry.yaml"
    path.unlink() if registry is None else path.write_bytes(registry if isinstance(registry, bytes) else registry.encode())
    with pytest.raises(SystemExit) as stop:
        case("It is worth $15 million.")
    assert stop.value.code == 2
    assert "ERROR" in capsys.readouterr().err


def change_registry(tmp_path, *changes: tuple[str, str], add: str = "") -> None:
    path = tmp_path / "cases" / "my-case" / "verify_registry.yaml"
    text = path.read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    path.write_text(text + add, encoding="utf-8")


@pytest.mark.parametrize("line, message", [
    ("allowed_derived: 5", "`allowed_derived:` must be a list"), ("allowed_derived: [{token: 5}]", "`token:` must be a str"),
    ('source_corpus: "inputs/sec_filings/*.htm"', "`source_corpus:` must be a list"),
    ("source_corpus: [5]", "`source_corpus:` must be a list of texts"),
    ("form4_glob: [5]", "`form4_glob:` must be a str"), ("report: [5]", "`report:` must be a dict"),
])
def test_a_key_of_the_wrong_type_exits_with_2(case, tmp_path, capsys, line, message):
    change_registry(tmp_path, add=line + "\n")
    with pytest.raises(SystemExit) as stop:
        case("It is worth $15 million.")
    assert stop.value.code == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("key", ["allowed_derived", "source_corpus", "form4_glob", "report"])
def test_an_empty_key_counts_as_not_given(case, tmp_path, key):
    change_registry(tmp_path, add=f"{key}:\n")
    assert case("It is worth $15 million.") == 0


@pytest.mark.parametrize("changes, message", [
    ([("literal", "regex"), ("five years", "(nine years")], "`(nine years` is not a regular expression"),
    ([("five years", "")], "`text:` must be a list of texts"),
])
def test_a_claim_that_cannot_be_looked_up_exits_with_2(case, tmp_path, capsys, changes, message):
    change_registry(tmp_path, *changes)
    with pytest.raises(SystemExit) as stop:
        case("It is worth $15 million.")
    assert stop.value.code == 2
    assert message in capsys.readouterr().err


FORM_4 = """<ownershipDocument><nonDerivativeTable><nonDerivativeTransaction><transactionAmounts>
<transactionShares><value>100</value></transactionShares>
<transactionPricePerShare><value>12.5</value></transactionPricePerShare>
</transactionAmounts></nonDerivativeTransaction></nonDerivativeTable></ownershipDocument>"""


def test_form_4_files_can_be_the_only_source(case, tmp_path):
    folder = tmp_path / "cases" / "my-case" / "inputs" / "sec_filings"
    (folder / "filing.htm").unlink()
    (folder / "doe_4_1.xml").write_text(FORM_4, encoding="utf-8")
    change_registry(tmp_path, add='source_corpus: ["inputs/sec_filings/*.htm"]\n')
    assert case("She sold shares for $1,250.") == 0
    assert case("She sold shares for $9,250.") == 1


@pytest.mark.parametrize("folder, message", [("extracts", "no write-up"), ("sec_filings", "no source file")])
@pytest.mark.parametrize("missing", [True, False], ids=["missing", "empty"])
def test_a_missing_or_empty_inputs_folder_exits_with_2(case, tmp_path, capsys, folder, message, missing):
    assert case("It is worth $15 million.") == 0
    [file] = (tmp_path / "cases" / "my-case" / "inputs" / folder).iterdir()
    file.unlink()
    if missing:
        file.parent.rmdir()
    assert verify_claims.main() == 2
    assert message in capsys.readouterr().err
