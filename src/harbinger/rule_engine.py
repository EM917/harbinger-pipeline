"""
Tag the agreement types named in an 8-K and decide whether to surface it.

    triage(body_text) -> TriageResult

A filing can report several agreements at once, so it gets every tag whose
wording is found, not one label. Each tag carries the exact phrase and its
position: body_text[tag.start:tag.end] == tag.phrase.

The decision is one rule: surface a filing that has a commercial tag, or that
has no tag at all. Only a filing with noise tags and nothing else is held back.
So a loan mentioned in passing cannot hide a supply agreement, and an agreement
that the rules cannot place goes to a person instead of disappearing.

The weekly scan script stores this decision. The harbinger command goes one step further: with the
tags and the reason from here, and with who signed what, piles.py sorts the filings into three piles.

Fixed patterns only. No model, no network, no clock: the same text always gives
the same answer. RULES.md explains the wording, the evidence and the known limits.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

TRIAGE_METHOD = "agreement_tags_v4"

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

_ZERO_WIDTH_SPACE = "\u200b"
_HIDDEN = re.compile("[\u00ad\u200b\u200c\u200d\u200e\u200f\u2060\ufeff]")  # soft hyphens and the like do not show on the page
# A page number on a line of its own can stand in the middle of a name: "a Supply", "- 2 -",
# "Agreement". Some pages start with a link to the table of contents.
_DASH = "[-\u2010-\u2015]+"
_PAGE_NUMBER = re.compile(
    rf"(?<=[^\W\d_]|[,&/-])(?:\s*\n[ \t]*(?:(?:{_DASH}|\()[ \t]*)?(?i:page[ \t]+)?\d{{1,3}}(?i:[ \t]+of[ \t]+\d{{1,3}})?"
    rf"(?:[ \t]*(?:{_DASH}|[).]))?(?:\s*(?:<PAGE>|(?i:table of contents)))?){{1,3}}(?=[^\S\n]*+\n\s*+[^\W\d_])"
)

# A phrase may start at a word start, or where HTML cleaning glued two words
# together ("Definitive AgreementSupply Agreement", also in capitals). It may not
# start inside a word, so "Release Agreement" is not a "lease agreement".
_START = r"(?:(?<![A-Za-z])|(?<=[a-z])(?=[A-Z])|(?i:(?<=agreement)))"
# A noise phrase also ends at a word end: "registered directly" is no "registered direct" offering.
_END = r"(?:(?![A-Za-z])|(?<=[a-z])(?=[A-Z])|(?i:(?<=agreement)))"
_SPACE = r"[\s\-\u2010-\u2015]"  # a space or any dash
_GAP = f"{_SPACE}*"  # may be empty: "SupplyAgreement"
_WORD_GOES_ON = r"[\w&\-\u2010-\u2015]"
_AND = r"(?i:and(?:/or)?|&)"
_NEXT_WORD = r"(?:(?!(?i:agreement))[^\s/]+[\s/]+)"  # any word but "agreement"
# "License and loan agreements" are two kinds, so a joined name stops at "loan". "A supply and loan facility
# agreement" and "a supply, lease and technical support agreement" are one contract.
_ONE_CONTRACT = (
    r"(?:(?<=and\s)|(?<=&\s)|(?<=/or\s)|(?<=/)|(?<=/\s)"
    rf"|(?<=,\s){_NEXT_WORD}{{1,6}}?{_AND}\s+)"
    rf"{_NEXT_WORD}{{1,7}}(?i:agreement)\b"
)
# Joined names stop at these words in small letters: "provides services and entered into a Credit
# Agreement" names no services agreement. With a capital letter they can be part of a title, as in
# "Supply and All Risk Agreement".
_NOT_IN_NAME = (
    r"(?:an?|the|this|that|these|those|its?|they|their|his|her|we|our|which|who|whose|such|certain|any|all|each|other|"
    r"both|not?|and|or|but|as|at|by|for|from|in|into|on|per|(?<![Rr]ight\s)(?<![Oo]ption\s)to|under|upon|with|between|"
    r"among|through|pursuant|is|are|was|were|be|been|has|have|had|will|would|shall|should|may|might|can|could|must|"
    r"including|enter(?:s|ed|ing)?|sign(?:s|ed|ing)?|execut(?:es?|ed|ing)|amend(?:s|ed|ing)?|terminat(?:es?|ed|ing)"
    rf"|(?!{_ONE_CONTRACT})(?:credit|loan|lease|merger|employment|separation|severance|underwriting|security))"
    rf"(?!{_WORD_GOES_ON})"
)
# Joined names stop here: "ABC Distribution, LLC Credit Agreement" is a loan to ABC Distribution.
# "Limited", "Company" and "Holdings" are ordinary words too, as in "Supply and Limited Warranty
# Agreement", so they count only in front of a loan, a share sale and the like.
_COMPANY_SUFFIX = (
    r"(?i:(?<!and\s)(?<!&\s)"
    r"(?:LLC|LLP|LP|PLC|Inc|Incorporated|Corp|Corporation|Ltd|GmbH|AG|SA|NV|BV|SE|SRL|Pte|Pty)"
    r"|(?:Limited|Company|Co|Holdings?)(?=\s+(?:(?!agreement|and\s)[\w-]+\s+){0,3}"
    r"(?:credit|loan|lease|merger|employment|(?:securities|stock|share|asset|note)\s+purchase)\s))"
    rf"(?!{_WORD_GOES_ON})"
)
_QUOTE = "[\"\u201c\u201d]"
_NEAR = ".{0,400}?"


def _compile(patterns: list[str], end: str = "") -> re.Pattern[str]:
    return re.compile(f"{_START}(?:{'|'.join(patterns)}){end}", re.DOTALL)


def _phrases(*phrases: str) -> list[str]:
    """Any letter case, any dash or space between words, singular or plural.
    A look-behind needs a fixed width, so its spaces are written as \\s."""
    return [f"(?i:{p.replace(' ', _GAP)}s?)" for p in phrases]


# In front of the last word of a joined name: "Construction and Term Loan Agreement" is a loan.
_NO_LOAN = "(?i:" + "".join(rf"(?<!{word}\s)" for word in (
    "loan", "credit", r"loan\sfacility", r"credit\sfacility", "financing", "security", "merger", "trust")) + ")"


def _agreements(*kinds: str, end: str = "") -> list[str]:
    """Agreement names: "Supply Agreement", and joined names with up to seven more words, such
    as "Supply, License and Release Agreement" or "supply and quality agreement"."""
    joined = rf"(?:\s*[,/]\s*(?:{_AND}\s+)?|\s+{_AND}\s+)"
    # A full stop only in "U.S.", "U.K." and "E.U.": "L.P." and "S.p.A." end a company name.
    word = rf"(?!{_COMPANY_SUFFIX}|{_NOT_IN_NAME}|(?i:agreement))[^\W_](?:{_WORD_GOES_ON}|['\u2019]|(?<=[UE])\.[SKU]\.)*+"
    more = rf"{joined}(?:{word}(?:{joined}|\s+)){{1,7}}?"
    return [f"(?i:{kind.replace(' ', _GAP)})(?:{_GAP}|{more}{end})(?i:agreement)s?" for kind in kinds]


def _unless(kind: str, *near: str) -> str:
    """The agreement name, but not with one of these words close behind it."""
    return rf"{kind}(?!{_GAP}agreements?{_NEAR}\b(?:{'|'.join(near)})\b)"


# Some names are used for share sales and company purchases, and for commercial
# contracts too: a "Subscription Agreement" sells shares or software. Such a name is
# noise only with one of these words close behind it, or a word like "Stock" in front.
_IN_NAME = "(?:shares?|stock|equity|securities|assets?|notes?|debt|warrants?)"
_SHARES_OR_COMPANY = "|".join((
    # "Shares" as a noun. In "each party shares its data" it is a verb.
    r"(?:\d+|million|all|any|the|its|such|of|outstanding|issued|ordinary|common|preferred|sell|sold|buy|purchase|issue)"
    r" shares\b", r"(?-i:Shares)\b", r"shares of\b", "share capital", "(?:common|preferred|capital) stock",
    "(?:equity|membership|partnership|liability company) interest", "(?:common|preferred|membership|partnership) units",
    "(?:promissory|convertible|senior|secured) note", r"(?-i:Notes|Warrants?)\b", "warrants? to purchase",
    # Not "99.1 Investor Presentation" in the list of exhibits, and not "a conference call for investors".
    r"(?<!call\sfor\s)(?<!call\swith\s)investors?\b(?! (?:relations|presentation|conference|call|day|website|are|should))",
    "registration rights", "rights agent",
    r"(?-i:(?:Capital|Fund|Investments?),? (?:LLC|L\.?P|Ltd))",  # an investment firm on the other side
    r"(?:certain|all)\s+(?:of\s+(?:the|its)\s+)?(?:[\w-]+\s+){0,3}assets",
    # "To sell its training business", but not "to purchase the gas for its business".
    r"(?:acquire|buy|purchase|sell|sale of)\s+(?:the|its)\s+"
    r"(?:(?!(?:for|from|in|of|through|to|with)\s)[\w-]+\s+){0,3}(?:business|subsidiar(?:y|ies))\b",
    "(?:real|gas) propert", "acres",
))


def _with_evidence(*names: str) -> list[str]:
    return _phrases(*(p for name in names for p in (
        f"{_IN_NAME} {name}", rf"{name}(?={_NEAR}\b(?:{_SHARES_OR_COMPANY}))")))


# ---------------------------------------------------------------------------
# Tags. RULES.md lists the wording with an example filing for each tag.
# ---------------------------------------------------------------------------

_TAGS: dict[str, tuple[str, list[str]]] = {
    "supply": (COMMERCIAL, [
        *_agreements("supply", "supplier", "capacity reservation", "off take", "power purchase",
                     "(?:LNG|natural gas) (?:sale and purchase|purchase and sale)"),
        *_phrases("supply contract"),
    ]),
    "license": (COMMERCIAL, [
        *_agreements("(?:patent )?(?:(?:cross|sub) )?licen[cs](?:e|ing)",
                     "(?:media|naming|marketing) rights"),
        *_phrases("cross licen[cs]e"),
    ]),
    "distribution": (COMMERCIAL, [
        # With a bank it is a sale of shares or notes over time.
        *_agreements(_unless("distribution", "sales agents?", "aggregate (?:offering|gross sales) price", "medium term notes"),
                     "distributor(?:ship)?", "reseller"),
    ]),
    "collaboration": (COMMERCIAL, [
        *_agreements("collaboration", "strategic", "joint venture", f"development {_AND} commerciali[sz]ation",
                     "(?:co )?commerciali[sz]ation", "co promotion", "sponsored research", "clinical trial",
                     # The rules of a partnership with its own investors are no deal with a partner.
                     _unless("partnership", "(?:general|limited) partners?", "operating partnership",
                             "(?:preferred|common|partnership|OP|LTIP|series [a-z]) units")),
        # Not the support of a city or a state, and not a consultant.
        *_agreements(r"(?<!(?:economic|business)\s)(?<!(?:community|increment)\s)(?:(?:joint|master|co) )?development",
                     end=_NO_LOAN),
        *_phrases("strategic (?:collaboration|cooperation|partnership|alliance|commercial relationship)"),
    ]),
    "customer_services": (COMMERCIAL, [
        *_agreements("master services?", "services?", "customer", "commercial", "purchasing",
                     "(?:product|equipment) sales", "(?:master|software|SaaS) subscription", "hosting", "co location",
                     "staking", "EPC", "O&M", "energy storage", "procurement",
                     "(?:gathering|processing|transportation|terminall?ing|throughput)",
                     "operat(?:ions?|ing) (?:and|&) maintenance", "property management", "(?:investment|sub|investment sub) advisory"),
        *_agreements("construction", "infrastructure", "investment management", end=_NO_LOAN),
        *_phrases("statements? of work", "data cent(?:er|re) lease",
                  # A fund or a real estate trust hires its manager. With a bank it is advice on a share sale.
                  r"(?<!financial\s)(?<!strategic\s)(?<!markets\s)(?<!\sand\s)advisory agreement"
                  rf"(?={_NEAR}\b(?:(?<!units\s(?:of|in)\s(?:the|its)\s)operating partnership|investment advis[eo]r|net asset value))"),
    ]),
    "manufacturing": (COMMERCIAL, [
        *_agreements("manufacturing(?: services)?"),
    ]),
    "debt": (NOISE, _phrases(
        # Renewable energy and carbon credits are goods.
        rf"(?<!equity\sline\sof\s)(?<!renewable{_SPACE}energy{_SPACE})(?<!carbon{_SPACE})credit agreement",
        "credit facilit(?:y|ie)", "credit increase", "credit line", r"(?<!equity\s)lines? of credit",
        "(?:loan|financing) agreement", "(?:credit|loan) and (?:security|guarant(?:y|ee)) agreement",
        "senior(?: secured| unsecured)? note", "convertible(?: promissory)? note", "promissory note",
        "note purchase agreement", "notes offering", "bridge (?:loan|note)", "debenture", "indenture",
        "delayed draw", "securitization facilit(?:y|ie)",
    )),
    "equity_financing": (NOISE, [
        *_phrases(
            # An insurer underwrites risks, not shares.
            rf"(?<!insurance\s)underwriting agreement(?!{_NEAR}insur)",
            "securities purchase agreement", "(?:common|preferred) stock purchase agreement",
            "private placement", "registered direct", "placement agen(?:t|cy|cie)", "pre funded warrant",
            # Not "at the market price", which is a price for goods.
            f"at the market{_QUOTE}? (?:offering|sale|equit(?:y|ie)|issuance|program|facilit(?:y|ie)|transaction)",
            "at market issuance", "common stock sales agreement", "equity distribution agreement", "equity line",
            "any market purchase agreement", "(?:registration|investor|stockholder|shareholder) rights agreement",
            # A bare "Sales Agreement" is an at-the-market share sale only if it sells registered shares.
            rf"(?<!product\s)(?<!equipment\s)sales agreement(?={_NEAR}registration statement)",
            f"equity purchase agreement(?={_NEAR}investor)",
        ),
        *_with_evidence("subscription agreement", "rights agreement"),
    ]),
    "merger_acquisition": (NOISE, [
        *_phrases(
            "merger agreement", "plan of (?:merger|reorganization)", "reorganization agreement",
            "business combination agreement", "(?:asset|share|intellectual property) purchase agreement",
            r"(?<!common\s)(?<!preferred\s)stock purchase agreement", "membership interest purchase",
            f"equity purchase agreement(?!{_NEAR}investor)", "(?:share|stock) exchange agreement",
            "share sale deed", "put option agreement",
        ),
        *_with_evidence("unit purchase agreement", "acquisition agreement",
                        "sale and purchase agreement", "purchase and sale agreement"),
    ]),
    "spac": (NOISE, _phrases(
        "sponsor (?:earnout|letter agreement|support agreement)", "founder share",
    )),
    "lease": (NOISE, _phrases(
        "lease agreement", "office lease", "sublease", "lease amendment", "amendment to lease",
    )),
    "employment": (NOISE, _phrases(
        "employment agreement", "separation agreement", "severance agreement",
        # A customer can send an offer letter too.
        rf"(?<!inducement\s)offer letter(?={_NEAR}(?:employment|salary))",
    )),
    "warrant_exchange": (NOISE, [
        *_phrases("inducement (?:letter|agreement|offer)", "warrant inducement", "warrant exercise agreement"),
        *_with_evidence("exchange agreement"),
    ]),
}
_DATA_CENTER = _compile(_phrases("data cent(?:er|re)"))
_COMPILED = {tag: _compile(patterns, _END if group == NOISE else "") for tag, (group, patterns) in _TAGS.items()}

COMMERCIAL_TAGS = tuple(t for t, (group, _) in _TAGS.items() if group == COMMERCIAL)
NOISE_TAGS = tuple(t for t, (group, _) in _TAGS.items() if group == NOISE)


# What ends a look-alike's claim on the next name in quotes: another contract, a verb that
# signs one (not "originally entered into on May 1"), or a new sentence. The period in
# "J.P. Morgan" or "Example & Co. LLC" does not end a sentence.
_ANOTHER_CONTRACT = "|".join((
    rf"(?i:agreement|contract|arrangement|\bdeal|\bdistributorship)(?i:s?)(?![a-z])(?![,.;]?{_QUOTE})",
    r"\b(?i:entered\s+into|signed|executed)\b(?!\s+(?i:on|as\s+of|by|with|between|among|in)\b)",
    r"(?<![\s.][A-Z])(?<!&\sCo)\.\s+(?=[A-Z])",
))


def _lookalike(full_name: str, short_name: str) -> re.Pattern[str]:
    [full], [short] = _phrases(full_name), _phrases(short_name)
    return re.compile(
        f"(?P<full>{_START}{full})"
        rf"|{_QUOTE}(?P<quoted>{short})[,.;]?{_QUOTE}"
        rf"|\b(?i:the|this|such|said|each)\s+(?=[A-Z])(?P<named>{short})"
        rf"|{_ANOTHER_CONTRACT}"
    )


# Full names that contain a tag's wording but mean something else, with the short
# name that filings often define for them: 'Equity Distribution Agreement (the
# "Distribution Agreement")' is a share sale, not a distribution deal.
_LOOKALIKES = {
    "distribution": _lookalike("(?:(?:equity|separation and) distribution|distribution and termination|termination and distribution) agreement",
                               "distribution agreement"),
    "customer_services": _lookalike(
        # The lender gets the rights from the last ones if the loan is not paid back.
        "(?:transition(?:al)? services?|(?:employment|executive|director['\u2019s]*) service|"
        "(?:assignment|subordination) of (?:the )?(?:property management|construction|EPC|investment advisory)) agreement",
        "services? agreement"),
    "collaboration": _lookalike("limited partnership agreement", "partnership agreement"),
    "warrant_exchange": _lookalike("(?:share|stock) exchange agreement", "exchange agreement"),
}


def _hide_lookalikes(tag: str, body_text: str) -> str:
    """Blank out the tag's look-alike names, keeping every other character in place.

    A quoted short name stands for the nearest contract before it. If that is the
    look-alike, "the Distribution Agreement" further on means the look-alike too. "An
    exclusive Distribution Agreement" or "the distribution agreement with Acme", without
    capitals, never does: it is a contract of its own. So is a "Services Agreement" next
    to an "Executive Service Agreement"."""
    if tag not in _LOOKALIKES:
        return body_text
    nearest = ""  # the nearest contract, if it is the look-alike
    short_names = set()  # what stands for the look-alike

    def hide(m: re.Match[str]) -> str:
        nonlocal nearest
        # Any dash or space, singular or plural.
        name = re.sub(r"[^a-z]", "", (m["full"] or m["quoted"] or m["named"] or "").lower()).rstrip("s")
        if m["quoted"]:
            nearest = name if nearest.endswith(name) else ""
            (short_names.add if nearest else short_names.discard)(name)
        elif m["named"]:
            nearest = name if name in short_names else ""
        else:
            nearest = name
        return " " * len(m.group()) if nearest else m.group()

    return _LOOKALIKES[tag].sub(hide, body_text)


# ---------------------------------------------------------------------------
# Tagging and the decision
# ---------------------------------------------------------------------------

# A heading, not "incorporated into this Item 1.01". It can be glued to the text before it: "oItem 1.01".
ITEM_HEADING = re.compile(
    r"(?i)(?<!\bthis\s)(?<!\bin\s)(?<!\bto\s)(?<!\bof\s)(?<!\bunder\s)(?<!\bsee\s)items?\s*\d\.\d\d")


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


def _without(pattern: re.Pattern[str], text: str, positions: Sequence[int]) -> tuple[str, list[int]]:
    """The text without what the pattern finds, and the position in the filing of each character left."""
    kept, last = [], 0
    for m in pattern.finditer(text):
        kept += range(last, m.start())
        last = m.end()
    kept += range(last, len(text))
    return "".join(text[i] for i in kept), [positions[i] for i in kept]


def _readings(body_text: str) -> list[tuple[str, list[int]]]:
    """The ways to read the text. All leave out the hidden characters.

    A zero-width space can stand inside a word, or be the only gap between two words. A number
    on a line of its own can be a page number inside a name, or the number of the next entry
    in a list: "Example Bank Limited", "2.", "Partnership Agreement"."""
    positions = range(len(body_text))
    readings = [_without(_HIDDEN, body_text, positions)]
    if _ZERO_WIDTH_SPACE in body_text:
        readings.append(_without(_HIDDEN, body_text.replace(_ZERO_WIDTH_SPACE, " "), positions))
    return readings + [_without(_PAGE_NUMBER, *r) for r in readings if _PAGE_NUMBER.search(r[0])]


def find_tags(body_text: str) -> tuple[Tag, ...]:
    """Every agreement type named in the text, each at its first mention, in text order.

    A commercial name counts if any reading of the text has it, a noise name only if all of
    them have it. So "Renewable Energy", page number, "Credit Agreement" is no loan, although
    the reading with the number in it has a "Credit Agreement" on its own.

    A noise name counts only behind the first heading like "Item 1.01", if there is one. The
    cover page in front of it lists the company's securities, such as "8.50% Senior Notes".
    A filing about a data center gets no lease tag: the other side is often a customer."""
    readings = _readings(body_text)
    headings = [ITEM_HEADING.search(text) for text, _ in readings]
    data_center = any(_DATA_CENTER.search(text) for text, _ in readings)
    found = []
    for tag, (group, _) in _TAGS.items():
        if tag == "lease" and data_center:
            continue
        mentions = []
        for (text, positions), heading in zip(readings, headings):
            m = _COMPILED[tag].search(_hide_lookalikes(tag, text), heading.start() if heading and group == NOISE else 0)
            if m:
                mentions.append((positions[m.start()], positions[m.end() - 1] + 1))
        if len(mentions) >= (len(readings) if group == NOISE else 1):
            start, end = min(mentions)
            found.append(Tag(tag, group, body_text[start:end], start, end))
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
