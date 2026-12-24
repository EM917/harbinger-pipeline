"""
The records that every command and MCP tool returns.

These field names are the public JSON format. Adding a field is allowed. Renaming
or removing one, or changing what it means, needs a new SCHEMA_VERSION.
"""

from __future__ import annotations

from dataclasses import dataclass

from harbinger.rule_engine import TRIAGE_METHOD, Tag, triage
from harbinger.sec import UsageError, filing_url

SCHEMA_VERSION = 1

# text_scope: how much of the filing the tags were read from.
FULL_TEXT = "full_text"
OPENING_LINES = "opening_lines"  # up to about 300 characters, all that the old log stored
NO_TEXT = "none"

TEXT_UNAVAILABLE = "text_unavailable"  # a reason next to those in rule_engine


@dataclass(frozen=True)
class Classification:
    schema_version: int
    surfaced: bool           # False: the rules know only names of loans, share sales, mergers and similar in it
    reason: str              # commercial_tag, no_tag, noise_only or text_unavailable
    tags: tuple[Tag, ...]    # start and end count characters in the text that was read
    rules: str               # version of the rules that chose the tags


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
    logged_decision: LoggedDecision | None = None  # only in an export of a scan database


@dataclass(frozen=True)
class SearchResult:
    schema_version: int
    start_date: str
    end_date: str | None           # None: up to today
    filings_found: int             # Item 1.01 filings that match, before any limit
    filings_read: int              # how many of them this result covers
    filings_unread: int            # of those, how many had no readable text (they are surfaced)
    held_back: int                 # of those, how many were held back
    next_skip: int | None          # pass this as skip to continue; None: nothing is left
    agreements: tuple[Agreement, ...]  # newest first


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


def classify(text: str) -> Classification:
    if not text.strip():
        raise UsageError("there is no text to classify")
    result = triage(text)
    return Classification(SCHEMA_VERSION, result.surfaced, result.reason, result.tags, TRIAGE_METHOD)


def agreement(text: str | None, text_scope: str, cik: str, accession: str, **fields) -> Agreement:
    """The record for one filing. Without text it is surfaced, because nobody has read it."""
    if not text or not text.strip():
        found = Classification(SCHEMA_VERSION, True, TEXT_UNAVAILABLE, (), TRIAGE_METHOD)
        text_scope = NO_TEXT
    else:
        found = classify(text)
    return Agreement(
        **vars(found), accession=accession, cik=str(int(cik)), url=filing_url(cik, accession),
        text_scope=text_scope, **fields,
    )
