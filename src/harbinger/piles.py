"""
The three piles, the reason in words, and the order of the list.

    worth_reading   a sentence says that the company signed or changed a business contract
    unsure          the rules cannot tell, so a person has to open the filing
    noise           only loans, share sales, mergers and the like

Every filing is in one pile, and none is left out. SEC's item codes never choose the pile, because a
business contract can stand in the same filing as a loan or a share sale. They only move a filing
further down inside "unsure".

The words that people read are here too, so that every output for people says the same.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from textwrap import shorten
from typing import TYPE_CHECKING

from harbinger.rule_engine import COMMERCIAL, COMMERCIAL_TAGS, HAS_COMMERCIAL_TAG, NO_TAG, Tag
from harbinger.signings import CHANGED, EARLIER, LETTER_OF_INTENT, SIGNED, Signing

if TYPE_CHECKING:
    from harbinger.records import Agreement, Classification, SearchResult

WORTH_READING, UNSURE, NOISE = PILES = ("worth_reading", "unsure", "noise")

# What people read in place of the names in the JSON output.
PILE_WORDS = {WORTH_READING: "worth reading", UNSURE: "unsure", NOISE: "noise"}
KINDS = {
    "debt": "a loan or notes",
    "equity_financing": "a share sale",
    "merger_acquisition": "a merger or the purchase of a company",
    "spac": "a blank-check company",
    "lease": "a property lease",
    "employment": "employment",
    "warrant_exchange": "warrants",
}
# A new contract, in the order of the list. EARLIER is not here: that is an old story.
STATUS_WORDS = {SIGNED: "Signed", CHANGED: "Changed or renewed", LETTER_OF_INTENT: "Letter of intent or similar"}
QUOTE_CHARS = 300  # about as much as people see of a sentence. The JSON output has all of it

# Bought or sold a business, took on a debt, sold unregistered shares, changed shareholders' rights, got a new owner.
NOISE_ITEMS = {"2.01", "2.03", "3.02", "3.03", "5.01"}


def contract_name(words: str) -> str:
    """The name alone: "Amendment to the Supply Agreement" for 'Amendment (the "Amendment") to the Supply Agreement'."""
    return shorten(re.sub(r"\s*\([^()]*\)", "", words), 150, placeholder=" ...")


def _names(contracts: Iterable[str]) -> str:
    return ", ".join(dict.fromkeys(map(contract_name, contracts)))  # each name once


def _new_business(signings: Iterable[Signing]) -> list[Signing]:
    return [s for s in signings if s.is_business and s.status != EARLIER]


def new_unknown(signings: Iterable[Signing]) -> list[Signing]:
    """New contracts whose names the rules do not know."""
    return [s for s in signings if not s.tags and s.status != EARLIER]


def choose_pile(reason: str, tags: Sequence[Tag], signings: Sequence[Signing]) -> tuple[str, str]:
    """The pile of a filing that has a text, and why, in words that a reader knows."""
    if business := _new_business(signings):
        parts = [(words, _names(s.contract for s in business if s.status == status))
                 for status, words in STATUS_WORDS.items()]
        return WORTH_READING, ". ".join(f"{words}: {names}" for words, names in parts if names)

    if reason == HAS_COMMERCIAL_TAG:
        named = _names(t.phrase for t in tags if t.group == COMMERCIAL)
        return UNSURE, ("Names a contract, but the rules found no sentence under Item 1.01 that says the company "
                        f"signed it now: {named}")

    unknown_names = new_unknown(signings)
    unknown = _names(s.contract for s in unknown_names)
    if reason == NO_TAG:
        if not unknown:
            return UNSURE, "No contract name that the rules know"
        if all(s.status == LETTER_OF_INTENT for s in unknown_names):
            return UNSURE, f"{STATUS_WORDS[LETTER_OF_INTENT]}: {unknown}"
        return UNSURE, f"Signed a contract, but the rules do not know its name: {unknown}"

    # An unknown name does not move the filing to "unsure". This was tried on 169 filings: it moved
    # more than 20, and all but one of them had no business contract, but letters, pledges and changes to loans.
    *first, last = [KINDS[t.tag] for t in tags]
    why = f"Only {', '.join(first)} and {last}" if first else f"Only {last}"
    return NOISE, f"{why}. Also signed, but the rules do not know the name: {unknown}" if unknown else why


def main_signings(record: Classification) -> list[Signing]:
    """The contracts that explain the pile. The others are in record.signings."""
    if record.pile == WORTH_READING:
        return _new_business(record.signings)
    if record.reason == HAS_COMMERCIAL_TAG:
        return [s for s in record.signings if s.is_business]  # an old story
    return new_unknown(record.signings) if record.pile == UNSURE else []


def place(record: Agreement) -> tuple[int, int]:
    """Where a filing stands in the list. Sort newest first before this: sorted() keeps that order
    among filings with the same place."""
    inside = 0
    if record.pile == WORTH_READING:
        inside = min(list(STATUS_WORDS).index(s.status) for s in main_signings(record))
    elif record.pile == UNSURE and record.reason != HAS_COMMERCIAL_TAG:
        inside = 2 if NOISE_ITEMS & set(record.items) else 1
    return PILES.index(record.pile), inside


# ---- words that every output for people shares ----

def other_names(record: Classification) -> str:
    """The names in the filing that neither the reason nor main_signings shows, such as "a share sale
    (Securities Purchase Agreement)". A business contract says itself what it is."""
    shown = {tag for s in main_signings(record) for tag in s.tags}
    if record.pile == UNSURE:
        shown.update(COMMERCIAL_TAGS)  # they are in the reason
    names = [(KINDS.get(t.tag), contract_name(t.phrase)) for t in record.tags if t.tag not in shown]
    parts = [f"{kind} ({name})" if kind else name for kind, name in names]
    if record.reason == HAS_COMMERCIAL_TAG and (unknown := new_unknown(record.signings)):  # else the reason has them
        parts.append("signed, but the rules do not know the name: " + ", ".join(dict.fromkeys(map(_with_names, unknown))))
    return "; ".join(parts)


def _with_names(signing: Signing) -> str:
    """The contract and the other side: "Settlement Agreement with Sample, Inc."."""
    names = ", ".join(name.text for name in signing.names)
    return contract_name(signing.contract) + (f" with {names}" if names else "")


def quote(signing: Signing) -> str:
    """The sentence. A long one is cut between two words, but never in front of the first name."""
    first_name_ends = signing.names[0].end - signing.start if signing.names else 0
    cut = signing.sentence.find(" ", max(QUOTE_CHARS, first_name_ends))
    return signing.sentence if cut == -1 else signing.sentence[:cut] + " ..."


def counts(result: SearchResult) -> str:
    """How many filings there are. "Read" is filings_read of the JSON output. One without a text is "unsure"."""
    piles = [record.pile for record in result.agreements]
    unread = f" ({result.filings_unread} of them without a readable text)" if result.filings_unread else ""
    return (f"{result.filings_found} filings found, {result.filings_read} read{unread}. "
            f"{piles.count(WORTH_READING)} worth reading, {piles.count(UNSURE)} unsure, {result.noise} noise.")
