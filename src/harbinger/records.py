"""
The records that every command and MCP tool returns.

These field names are the public JSON format. Adding a field is allowed. Renaming
or removing one, or changing what it means, needs a new SCHEMA_VERSION.
"""

from __future__ import annotations

from dataclasses import dataclass

from harbinger.rule_engine import TRIAGE_METHOD, Tag, triage
from harbinger.sec import filing_url

SCHEMA_VERSION = 1

# text_scope: how much of the filing the tags were read from.
FULL_TEXT = "full_text"
OPENING_LINES = "opening_lines"  # up to about 300 characters, all that the old log stored
NO_TEXT = "none"

TEXT_UNAVAILABLE = "text_unavailable"  # a reason next to those in rule_engine


@dataclass(frozen=True)
class Classification:
    schema_version: int
    surfaced: bool           # False: only loans, share sales, mergers and similar were found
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


def classify(text: str) -> Classification:
    result = triage(text)
    return Classification(SCHEMA_VERSION, result.surfaced, result.reason, result.tags, TRIAGE_METHOD)


def agreement(text: str | None, text_scope: str, cik: str, accession: str, **fields) -> Agreement:
    """The record for one filing. Without text it is surfaced, because nobody has read it."""
    if text is None:
        found = Classification(SCHEMA_VERSION, True, TEXT_UNAVAILABLE, (), TRIAGE_METHOD)
        text_scope = NO_TEXT
    else:
        found = classify(text)
    return Agreement(
        **vars(found), accession=accession, cik=str(int(cik)), url=filing_url(cik, accession),
        text_scope=text_scope, **fields,
    )
