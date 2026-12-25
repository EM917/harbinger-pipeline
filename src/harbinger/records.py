"""
The records that every command and MCP tool returns.

These field names are the public JSON format. Adding a field is allowed. Renaming
or removing one, or changing what it means, needs a new SCHEMA_VERSION.
"""

from __future__ import annotations

from dataclasses import dataclass

from harbinger.piles import UNSURE, choose_pile
from harbinger.rule_engine import TRIAGE_METHOD, Tag, triage
from harbinger.sec import UsageError, filing_url
from harbinger.signings import Signing, find_signings

SCHEMA_VERSION = 2

# The version of the rules in every record. The first part is for the tags. The second part goes up
# when signings.py or piles.py gives another answer for the same text.
RULES = f"{TRIAGE_METHOD}+signings_v1"

# text_scope: how much of the filing the tags were read from.
FULL_TEXT = "full_text"
OPENING_LINES = "opening_lines"  # up to about 300 characters, all that the old log stored
NO_TEXT = "none"

TEXT_UNAVAILABLE = "text_unavailable"  # a reason next to those in rule_engine


@dataclass(frozen=True)
class Classification:
    schema_version: int
    pile: str                # worth_reading, unsure or noise
    why: str                 # the reason for the pile, in words
    reason: str              # which names the rules found: commercial_tag, no_tag, noise_only or text_unavailable
    tags: tuple[Tag, ...]    # start and end count characters in the text that was read
    signings: tuple[Signing, ...]  # the contracts that a sentence under Item 1.01 says were signed
    rules: str               # version of the rules


@dataclass(frozen=True)
class LoggedDecision:
    """What the scan database says, which may come from older rules."""
    surfaced: bool
    label: str | None
    method: str


@dataclass(frozen=True)
class Agreement(Classification):
    """One 8-K filing."""
    accession: str
    company: str
    ticker: str | None
    cik: str
    form: str                # 8-K, or 8-K/A for an amendment
    filed_date: str
    url: str
    text_scope: str
    items: tuple[str, ...]   # SEC's codes for what the filing reports, such as 1.01. Empty: not known
    logged_decision: LoggedDecision | None = None  # only in an export of a scan database


@dataclass(frozen=True)
class SearchResult:
    schema_version: int
    start_date: str
    end_date: str | None           # None: up to today
    filings_found: int             # Item 1.01 filings that match, before any limit
    filings_read: int              # how many of them this result covers
    filings_unread: int            # of those, how many had no readable text (they are in the pile "unsure")
    noise: int                     # of those, how many are in the pile "noise"
    next_skip: int | None          # pass this as skip to continue; None: nothing is left
    agreements: tuple[Agreement, ...]  # worth reading, unsure, noise. piles.place() has the order inside each


@dataclass(frozen=True)
class FilingText:
    """Part of one filing's text. start and end are positions in the full text, as in Tag."""
    schema_version: int
    agreement: Agreement
    text: str
    start: int
    end: int
    total_chars: int
    next_start: int | None         # pass this as start to continue; None: this is the end


def classify(text: str, company: str = "") -> Classification:
    """company is who filed. With it, a subsidiary of the company is not taken for the other side."""
    if not text.strip():
        raise UsageError("there is no text to classify")
    found = triage(text)
    signings = find_signings(text, company)
    pile, why = choose_pile(found.reason, found.tags, signings)
    return Classification(SCHEMA_VERSION, pile, why, found.reason, found.tags, signings, RULES)


def agreement(text: str | None, text_scope: str, cik: str, accession: str, company: str, **fields) -> Agreement:
    """The record for one filing. Without text the pile is "unsure", because nothing was read."""
    if not text or not text.strip():
        found = Classification(SCHEMA_VERSION, UNSURE, "The text could not be read", TEXT_UNAVAILABLE, (), (), RULES)
        text_scope = NO_TEXT
    else:
        found = classify(text, company)
    return Agreement(
        **vars(found), accession=accession, cik=str(int(cik)), url=filing_url(cik, accession),
        text_scope=text_scope, company=company, **fields,
    )
