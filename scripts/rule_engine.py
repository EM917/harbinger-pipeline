#!/usr/bin/env python3
"""
rule_engine.py - tag the agreement types named in an 8-K and decide whether to surface it.

    triage(body_text) -> TriageResult

A filing can report several agreements at once, so it gets every tag whose
wording is found, not one label. Each tag carries the exact phrase and its
position: body_text[tag.start:tag.end] == tag.phrase.

The decision is one rule: surface a filing that has a commercial tag, or that
has no tag at all. Only a filing with noise tags and nothing else is held back.
So a loan mentioned in passing cannot hide a supply agreement, and an agreement
type the rules do not know goes to a person instead of disappearing.

Fixed patterns only. No model, no network, no clock: the same text always gives
the same answer. RULES.md explains the wording, the evidence and the known limits.

CLI:
    python scripts/rule_engine.py --body-file filing.txt
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

TRIAGE_METHOD = "agreement_tags_v2"

COMMERCIAL = "commercial"
NOISE = "noise"

# Reasons for the decision.
HAS_COMMERCIAL_TAG = "commercial_tag"
NO_TAG = "no_tag"
NOISE_ONLY = "noise_only"
OVER_MARKET_CAP = "over_market_cap"

# ---------------------------------------------------------------------------
# Pattern helpers
# ---------------------------------------------------------------------------

# A phrase may start at a word start, or where HTML cleaning glued two words
# together ("Definitive AgreementSupply Agreement"). It may not start inside a
# word, so "Release Agreement" is not a "lease agreement".
_START = r"(?:(?<![A-Za-z])|(?<=[a-z])(?=[A-Z]))"
_GAP = r"[\s\-\u2010-\u2015]+"
_NAME_WORDS = (
    r"supply|licen[cs]e|distribution|manufacturing|collaboration|services|development|"
    r"commerciali[sz]ation|marketing|purchase|release|option"
)


def _phrases(*phrases: str) -> list[str]:
    """Any letter case, any dash or space between words, singular or plural.
    A look-behind needs a fixed width, so its spaces are written as \\s."""
    return [f"{_START}(?i:{p.replace(' ', _GAP)}s?)" for p in phrases]


def _agreements(*kinds: str) -> list[str]:
    """Agreement names: "Supply Agreement", and joined names such as
    "Supply, License and Release Agreement" or "supply and distribution agreement"."""
    joined = r"(?:,\s*(?:and\s+)?|\s+(?:and|&)\s+|/)"
    end = "(?i:agreement)s?"
    out = []
    for kind in kinds:
        kind = kind.replace(" ", _GAP)
        out += [
            f"{_START}(?i:{kind}){_GAP}{end}",
            rf"{_START}(?=[A-Z])(?i:{kind}){joined}(?:[A-Z][\w&-]*(?:{joined}|\s+)){{1,5}}?{end}",
            rf"{_START}(?i:{kind}){joined}(?:(?i:{_NAME_WORDS})(?:{joined}|\s+)){{1,3}}?{end}",
        ]
    return out


# ---------------------------------------------------------------------------
# Tags. RULES.md lists the wording with an example filing for each tag.
# ---------------------------------------------------------------------------

_TAGS: dict[str, tuple[str, list[str]]] = {
    "supply": (COMMERCIAL, [
        *_agreements("supply", "supplier", "capacity reservation", "off-?take"),
        *_phrases("supply contract"),
    ]),
    "license": (COMMERCIAL, [
        *_agreements(r"(?:patent\s+)?(?:(?:cross|sub)[\s-]?)?licen[cs](?:e|ing)"),
        *_phrases("cross licen[cs]e"),
    ]),
    "distribution": (COMMERCIAL, [
        *_agreements("distribution", "distributor(?:ship)?", "reseller"),
    ]),
    "collaboration": (COMMERCIAL, [
        *_agreements("collaboration", "partnership", "strategic", "joint venture",
                     "(?:joint|master) development", "co-?development"),
        *_phrases("strategic (?:collaboration|cooperation|partnership|alliance|commercial relationship)"),
    ]),
    "customer_services": (COMMERCIAL, [
        *_agreements("master services?", "services", "customer", "commercial", "purchasing",
                     "(?:product|equipment) sales"),
        *_phrases("statements? of work"),
    ]),
    "manufacturing": (COMMERCIAL, [
        *_agreements("manufacturing(?: services)?"),
    ]),
    "debt": (NOISE, _phrases(
        r"(?<!equity\sline\sof\s)credit agreement", "credit facilit(?:y|ie)", "credit increase", "credit line",
        r"(?<!equity\s)line of credit", "(?:loan|financing) agreement", "loan and security agreement",
        "senior(?: secured| unsecured)? note", "convertible(?: promissory)? note", "promissory note",
        "note purchase agreement", "notes offering", "bridge (?:loan|note)", "debenture", "indenture",
        "delayed draw", "securitization facility",
    )),
    "equity_financing": (NOISE, _phrases(
        "underwriting agreement", "securities purchase agreement", "(?:common|preferred) stock purchase agreement",
        "private placement", "registered direct", "placement agen(?:t|cy)", "pre funded warrant",
        "at the market", "at market issuance", "common stock sales agreement", "equity distribution agreement", "equity line",
        "any market purchase agreement", r"(?<!master\s)subscription agreement",
        "(?:registration |investor |preferred stock )?rights agreement",
        # A bare "Sales Agreement" is an at-the-market share sale only if it sells registered shares.
        r"(?<!product\s)(?<!equipment\s)sales agreement(?=.{0,300}registration statement)",
        "equity purchase agreement(?=.{0,300}investor)",
    )),
    "merger_acquisition": (NOISE, _phrases(
        "merger agreement", "plan of (?:merger|reorganization)", "reorganization agreement",
        "business combination agreement", "(?:asset|share|unit|intellectual property) purchase agreement",
        r"(?<!common\s)(?<!preferred\s)stock purchase agreement", "membership interest purchase",
        "equity purchase agreement(?!.{0,300}investor)", "acquisition agreement", "share exchange agreement",
        "sale and purchase agreement", "purchase and sale agreement", "share sale deed", "put option agreement",
    )),
    "spac": (NOISE, _phrases(
        "sponsor (?:earnout|letter agreement|support agreement)", "founder share",
    )),
    "lease": (NOISE, _phrases(
        "lease agreement", "office lease", "sublease", "lease amendment", "amendment to lease",
    )),
    "employment": (NOISE, _phrases(
        "employment agreement", "separation agreement", "severance agreement",
        r"(?<!inducement\s)offer letter",
    )),
    "warrant_exchange": (NOISE, _phrases(
        "exchange agreement", "inducement (?:letter|agreement|offer)",
        "warrant inducement", "warrant exercise agreement",
    )),
}
_COMPILED = {tag: re.compile("|".join(patterns), re.DOTALL) for tag, (_, patterns) in _TAGS.items()}

COMMERCIAL_TAGS = tuple(t for t, (group, _) in _TAGS.items() if group == COMMERCIAL)
NOISE_TAGS = tuple(t for t, (group, _) in _TAGS.items() if group == NOISE)

# Full names that contain a tag's wording but mean something else, with the short
# name that filings often define for them: 'Equity Distribution Agreement (the
# "Distribution Agreement")' is a share sale, not a distribution deal.
_LOOKALIKES = {
    "distribution": [
        ("equity distribution agreement", "distribution agreement"),
        ("separation and distribution agreement", "distribution agreement"),
    ],
    "customer_services": [("transition(?:al)? services agreement", "services agreement")],
    "collaboration": [("limited partnership agreement", "partnership agreement")],
    "warrant_exchange": [("(?:share|stock) exchange agreement", "exchange agreement")],
}


def _hide_lookalikes(tag: str, body_text: str) -> str:
    """Blank out the tag's look-alike names, keeping every other character in place."""
    for full_name, short_name in _LOOKALIKES.get(tag, ()):
        [full], [short] = _phrases(full_name), _phrases(short_name)
        defines_short = re.search(rf"{full}.{{0,300}}?[\u201c\"]{short}[\u201d\"]", body_text, re.DOTALL)
        names = f"{full}|{short}" if defines_short else full
        body_text = re.sub(names, lambda m: " " * len(m.group()), body_text, flags=re.DOTALL)
    return body_text


# ---------------------------------------------------------------------------
# Tagging and the decision
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Tag:
    tag: str      # a key of _TAGS
    group: str    # COMMERCIAL or NOISE
    phrase: str   # the words in the filing that triggered the tag
    start: int    # position of the phrase in the text that was tagged
    end: int


@dataclass(frozen=True)
class TriageResult:
    surfaced: bool
    reason: str                      # HAS_COMMERCIAL_TAG, NO_TAG, NOISE_ONLY or OVER_MARKET_CAP
    tags: tuple[Tag, ...]
    cap_resolved: bool | None = None  # None: no market-cap limit applied. False: limit set, cap unknown


def find_tags(body_text: str) -> tuple[Tag, ...]:
    """Every agreement type named in the text, each at its first mention, in text order."""
    found = []
    for tag, (group, _) in _TAGS.items():
        m = _COMPILED[tag].search(_hide_lookalikes(tag, body_text))
        if m:
            found.append(Tag(tag, group, m.group(), m.start(), m.end()))
    return tuple(sorted(found, key=lambda t: (t.start, t.tag)))


def triage(
    body_text: str, market_cap_mm: float | None = None, max_market_cap_mm: float | None = None,
) -> TriageResult:
    """Tag the text and decide. The market-cap limit applies only when max_market_cap_mm is given."""
    tags = find_tags(body_text)
    if any(t.group == COMMERCIAL for t in tags):
        reason = HAS_COMMERCIAL_TAG
    elif not tags:
        reason = NO_TAG
    else:
        return TriageResult(False, NOISE_ONLY, tags)

    if max_market_cap_mm is None:
        return TriageResult(True, reason, tags)
    if market_cap_mm is not None and market_cap_mm >= max_market_cap_mm:
        return TriageResult(False, OVER_MARKET_CAP, tags, cap_resolved=True)
    return TriageResult(True, reason, tags, cap_resolved=market_cap_mm is not None)


def main() -> int:
    ap = argparse.ArgumentParser(description="Tag the agreement types in the text of an 8-K.")
    ap.add_argument("--body-file", required=True, help="Plain-text file with the body of an 8-K.")
    args = ap.parse_args()
    result = triage(Path(args.body_file).read_text(encoding="utf-8"))
    print(f"surfaced: {'yes' if result.surfaced else 'no'} ({result.reason})")
    for t in result.tags:
        print(f"  {t.group:<10} {t.tag:<18} {t.phrase!r} at {t.start}-{t.end}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
