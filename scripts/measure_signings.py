#!/usr/bin/env python3
"""
measure_signings.py - compare the names and the piles that the rules give with a reading of the same filings.

    python scripts/measure_signings.py REFERENCE TEXTS [--part dev]

TEXTS is a JSON list of filings: accession, company, text. REFERENCE is a JSON object with one reading for each
accession: part, verdict ("business" or "not_business"), counterparties [{"name"}] and amounts [{"text"}].
The files are not in the repository. AI readers made the reading and no person confirmed it, so the counts say how far
the rules agree with it, not how often they are right. No network.

A name is right if the reading has it for that filing. Capital letters, spaces and a full stop at the end do not
matter, but a part of a name is wrong. A filing with a business contract belongs in "worth reading", any other in "noise".
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path

from harbinger.piles import NOISE, PILE_WORDS, PILES, WORTH_READING
from harbinger.records import classify


def plain(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip(".")


def compare(found: set[str], expected: set[str], counts: Counter) -> set[str]:
    """Count right, wrong and missed. Gives back the wrong ones."""
    counts["right"] += len(found & expected)
    counts["wrong"] += len(found - expected)
    counts["missed"] += len(expected - found)
    return found - expected


def line(counts: Counter) -> str:
    return "  ".join(f"{result} {counts[result]}" for result in ("right", "wrong", "missed"))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Compare the names and the piles that the rules give with a reading.")
    parser.add_argument("reference", type=Path)
    parser.add_argument("texts", type=Path)
    parser.add_argument("--part", help="only the filings of this part, such as dev")
    args = parser.parse_args(argv)
    reference = json.loads(args.reference.read_text(encoding="utf-8"))
    filings = [f for f in json.loads(args.texts.read_text(encoding="utf-8"))
               if f["accession"] in reference and args.part in (None, reference[f["accession"]]["part"])]

    names, piles = ({True: Counter(), False: Counter()} for _ in range(2))  # True: the filing has a business contract
    amounts, slowest = Counter(), 0.0
    for filing in filings:
        reading = reference[filing["accession"]]
        business = reading["verdict"] == "business"
        start = time.process_time()
        found = classify(filing["text"], filing["company"])
        slowest = max(slowest, time.process_time() - start)
        label = f"{filing['accession']} {filing['company']}"

        given = {plain(n.text): (n, s) for s in found.signings for n in s.names}
        for key in sorted(compare(given.keys(), {plain(c["name"]) for c in reading["counterparties"]}, names[business])):
            name, signing = given[key]
            print(f"WRONG NAME  {label}: {name.text!r} in the {signing.status} {signing.contract!r}")
        if business:
            compare({plain(a.text) for s in found.signings for a in s.amounts},
                    {plain(a["text"]) for a in reading["amounts"]}, amounts)
        piles[business][found.pile] += 1
        if found.pile != (WORTH_READING if business else NOISE):
            print(f"{'BUSINESS' if business else 'OTHER'} IN {PILE_WORDS[found.pile].upper()}  {label}: {found.why}")

    print(f"\n{len(filings)} filings: {piles[True].total()} with a business contract, {piles[False].total()} without")
    for business, title in ((True, "Business contract:"), (False, "Other filings:")):
        print(f"{title:<19}{', '.join(f'{piles[business][pile]} {PILE_WORDS[pile]}' for pile in PILES)}")
        print(f"{'  names':<19}{line(names[business])}")
        if business:
            print(f"{'  amounts':<19}{line(amounts)}")
    print(f"Slowest text: {slowest:.2f} seconds")


if __name__ == "__main__":
    main()
