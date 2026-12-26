"""The counts of scripts/measure_signings.py, on made-up filings."""

from __future__ import annotations

import json

import measure_signings

FILINGS = {  # accession: (part, verdict, the names in the reading, the text)
    "1": ("dev", "business", ["Sample Wafers, Inc"],
          "The Company entered into a Supply Agreement with SAMPLE WAFERS, INC. for $5 million."),
    "2": ("dev", "business", ["Beta Corp."], "The Company has a Supply Agreement."),
    "3": ("dev", "not_business", ["First Bank, N.A."], "The Company entered into a Credit Agreement with Other Bank, N.A."),
    "4": ("held", "not_business", [], "The Company entered into a Supply Agreement with Held Back, Inc."),
}


def test_the_counts_and_each_wrong_case(tmp_path, capsys):
    reference, texts = tmp_path / "reference.json", tmp_path / "texts.json"
    reference.write_text(json.dumps({
        accession: {"part": part, "verdict": verdict, "counterparties": [{"name": n} for n in names], "amounts": []}
        for accession, (part, verdict, names, _) in FILINGS.items()}))
    texts.write_text(json.dumps([{"accession": a, "company": "Example Chips, Inc.", "text": f[3]} for a, f in FILINGS.items()]))
    measure_signings.main([str(reference), str(texts), "--part", "dev"])
    out = capsys.readouterr().out
    assert "WRONG NAME  3 Example Chips, Inc.: 'Other Bank, N.A.' in the signed 'Credit Agreement'" in out
    assert "BUSINESS IN UNSURE  2 Example Chips, Inc.: Names a contract" in out
    assert out.count(" IN ") == 1 and "Held Back" not in out  # nothing from the other part
    assert [line.split() for line in out.splitlines()[-7:-1]] == [
        "3 filings: 2 with a business contract, 1 without".split(),
        "Business contract: 1 worth reading, 1 unsure, 0 noise".split(), "names right 1 wrong 0 missed 1".split(),
        "amounts right 0 wrong 1 missed 0".split(),
        "Other filings: 0 worth reading, 0 unsure, 1 noise".split(), "names right 0 wrong 1 missed 1".split()]
