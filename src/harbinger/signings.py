"""
Who signed: the other side of each contract that the filing says was signed.

    find_signings(text, company) -> tuple[Signing, ...]

A wrong name is worse than none. So a name counts only if one sentence gives three proofs:

    1. the signature     "the Company entered into"       not "certain stockholders entered into"
    2. the contract      "a Supply Agreement (...) with"  not "under its agreement with"
    3. a company name    "Sample Wafers, Inc."            it has to end in a legal form

Instead of "entered into", the sentence can also give the contract a date in the week of the report:
"the Supply Agreement, dated June 1, 2026, between the Company and Sample Wafers, Inc."

If one of them is missing, there is no name, and the record shows the contract with an empty
list. Everything here is copied from the filing: text[name.start:name.end] == name.text.

Fixed patterns only, as in rule_engine. No model, no network, no list of known companies.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date
from typing import NamedTuple

from harbinger.rule_engine import COMMERCIAL_TAGS, ITEM_HEADING, find_tags

SIGNED, CHANGED, LETTER_OF_INTENT, EARLIER = "signed", "changed", "letter_of_intent", "earlier"


@dataclass(frozen=True)
class Name:
    text: str          # the other side, copied from the filing
    start: int         # its position in the text that was read
    end: int
    role: str | None   # what the filing calls it, such as "administrative agent" or "Landlord"


@dataclass(frozen=True)
class Amount:
    text: str          # a money amount, copied from the filing
    start: int
    end: int


@dataclass(frozen=True)
class Signing:
    contract: str                # the words that name the contract
    tags: tuple[str, ...]        # the rule engine's tags for that name. Empty: a name that it does not know
    status: str                  # SIGNED, CHANGED, LETTER_OF_INTENT or EARLIER
    names: tuple[Name, ...]      # empty: no name found. If there are several parties, some can be missing
    amounts: tuple[Amount, ...]  # only for a business contract, from the text about it. Nobody added them up
    sentence: str
    start: int                   # position of the sentence
    end: int

    @property
    def is_business(self) -> bool:
        """Is it a supply, licence, customer contract or the like, and no loan or share sale?"""
        return any(tag in COMMERCIAL_TAGS for tag in self.tags)


# --- A company name (proof 3) ---------------------------------------------------

_LEGAL_FORM = (
    r"(?:(?:Inc|INC|Corp|CORP|Ltd|LTD|L\.L\.C|L\.L\.P|L\.P|P\.C|N\.A|S\.A|S\.A\.S|S\.A\.R\.L|S\.\u00e0\sr\.l|"
    r"S\.[Rr]\.[Ll]|[Ss]\.[Rr]\.[Oo]|S\.p\.A|S\.L|S\.A\.B|S\.\sde\sR\.L|de\sC\.V|N\.V|B\.V|K\.K|Pte|Pty|Sdn|Bhd)(?![\w&])\.?+"
    r"|(?:Incorporated|Corporation|CORPORATION|LLC|ULC|LLP|LP|PLC|plc|PBC|DAC|ICAV|Limited|LIMITED|Limited Partnership|"
    r"National Association|AG|GmbH|KGaA|KG|SE|SA|SAS|SARL|SRL|SpA|NV|BV|AB|ASA|A/S|ApS|Oyj?|O\u00dc|UAB|JSC|"
    r"Aktiengesellschaft)(?![\w&])"
    # "Co." not at the very end of the text, because "& Co." can go on with "LLC".
    r"|Company(?![\w&])(?=\s*[^\s.]|\.)|Co\.?+(?![\w&])(?=\s*[^\s.]))"
)
# "Sample", "eSample", "(Japan)". Not "Inc.", because two sentences can meet: "with Sample Inc. Sample Inc. makes wafers."
_WORD = r"(?:(?!(?:Inc|Corp|Ltd|Co)\.)(?:[a-z]{1,3}(?=[A-Z])|[A-Z0-9\u00c0-\u00de])[\w&'\u2019./-]*|\([A-Z]\w*\))"
# "Bank, N.A." is no company. In "Sample Chase, Bank, N.A." it is the end of a name that cannot be read.
_ONLY_THE_END = (
    r"(?:(?:Bank|Trust|Capital|Company|Holdings?|Partners|Securities|Markets|Group|Funds?|Investments?|Management)\s?){1,4}"
    rf",?\s?{_LEGAL_FORM}")
# "And" does not join words here: "Alpha and Beta Corp." can be two companies.
_NAME = (
    rf"(?<!\w)(?!The Company\b|[\w-]+-(?:based|listed)\b|{_ONLY_THE_END}){_WORD}"
    rf"(?:\s(?:(?:(?:&|of|of the)\s)?{_WORD}|&\sCo\.)){{0,8}}?"
    rf"(?!,\s(?:NV|AB)\b),?\s{_LEGAL_FORM}(?:,?\s{_LEGAL_FORM})*+"  # "Las Vegas, NV" is a place
    r"(?:\s[IVX]+\b|,\s[A-Z]\w+\sBranch\b)?+"  # "Sample Acquisition Corp. II", "Sample Bank AG, Stamford Branch"
    # Then the name has to be over. "Sample Inc.'s subsidiary", "Fund, LLC - Series 5", "Company of Ohio" and
    # "Sample Corp. Holdings LLC" go on. In "with Sample Inc. shareholders", others signed.
    r"(?=(?<=\.)\s|\s*(?:$|[,.;:()])|\s[a-z])(?!\s[-\u2010-\u2015]|\sof\b|\s(?:\w*holders|members|affiliates)\b"
    rf"|\s(?:{_WORD}\s){{0,3}}?{_LEGAL_FORM})"
)

# --- The signature and the contract (proofs 1 and 2) ----------------------------

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
           "December")
_DATE = rf"(?:{'|'.join(_MONTHS)})\s\d{{1,2}},\s?\d{{4}}"
_BRACKET = r"\([^()]*\)"
_LINK = r"(?:(?:by and )?(?P<link>between|among|with)\b)"
# A new thought starts here: in "a Supply Agreement under the licence with X" nobody says that X signed the
# Supply Agreement. The same goes for "to", but not in "Amendment No. 1 (the "Amendment") to the Supply Agreement".
_NEW_THOUGHT = (
    r"\b(?:between|among|with|under|pursuant|which|whereby|whose|that(?!\scertain)|regarding|relating|related|connection|"
    r"accordance|together|along|for|by|to|providing|amending|replacing|superseding|(?<!the\s)following|after|in\splace|in\slieu|"
    r"and\s(?:entered|signed|executed))\b"
)
_AMENDMENT_TO = rf"(?i:amendment)(?:\sNo\.\s?\d+)?(?:,?\s*{_BRACKET})?\sto\b"
_CONTRACT_WORD = (
    r"(?i:\b(?:agreement|contract|amendment|lease|licen[cs]e|facility|note|letter of intent|memorandum of understanding|term sheet|"
    r"statement of work|purchase order|plan of (?:merger|reorganization)(?: and reorganization)?)s?)(?:\sNo\.\s?\d+)?"
)
_WHAT = rf"(?P<words>(?:{_AMENDMENT_TO}|{_BRACKET}|(?!{_NEW_THOUGHT})[^()])++){_LINK}?"
# "supply agreements" needs no article. But "signed on June 1" and "entered into by the parties" name no contract.
_NO_ARTICLE = r"(?!(?:and|or|on|in|into|by|as|at|for|of)\s)(?:[a-z][\w-]*,?\s){1,5}?(?:agreements|contracts)\b"
_ENTERED_INTO = re.compile(
    r"\b(?:entered into|signed|executed)\s"
    rf"(?=(?i:an?|the|that|those|certain|several|two|three|its)\s|[A-Z(]|{_NO_ARTICLE}){_WHAT}")
_ITEM_NUMBER = r"\((?:[a-z]|[ivx]+|\d)\)\s"  # "(i) a Supply Agreement with X and (ii) a License Agreement with Y"
_AND_ANOTHER = re.compile(rf"(?:[,;]\s(?:and\s)?|\sand\s)(?:also\s)?(?=(?:{_ITEM_NUMBER})?an?\s){_WHAT}")
# The words up to the last contract word. Only a short name and a date may stand between it and "with".
_CONTRACT = re.compile(rf"(?:{_BRACKET}|[^()])*{_CONTRACT_WORD}")
_ARTICLE = re.compile(rf"(?i)^(?:{_ITEM_NUMBER})?(?:an?|the|that|those|its)\s(?:certain\s)?")
_DATED = r",?\s(?:each\s)?(?:dated|effective)(?:\sas)?(?:\sof)?\s"
_SHORT_NAME_OR_DATE = re.compile(rf"(?:,?\s*{_BRACKET}|{_DATED}{_DATE})*[\s,]*")
# "a Lease Agreement and terminated its old Lease Agreement with X": X signed the old one.
_OTHER_CONTRACT = re.compile(
    rf"(?i:\b(?:agreement|contract|lease|licen[cs]e|facility|note)s?)\b(?:\s*{_BRACKET})?(?P<rest>\s[^()]*?\b(?:its|their|our|the)\s)")
# "an Assignment of the License Agreement between A and B": here A and B signed the old contract.
_OF_ANOTHER = re.compile(r"\bof\s(?:an?|the|that|its)\s")
# "The information about the Supply Agreement, dated June 1, 2026, between the Company and X": no word says "signed".
_DATED_CONTRACT = re.compile(
    rf"(?<![\w-])(?P<words>[A-Z](?:[\w&'\u2019/-]*,?\s(?:(?:and|of|to|for|&|No\.)\s)?(?=[A-Z0-9])){{0,14}}?"
    r"(?:Agreement|Contract|License)s?\b)"
    rf"(?:,?\s*{_BRACKET})*{_DATED}(?P<date>{_DATE})(?:,?\s*{_BRACKET})*,?\s{_LINK}")

# --- The list of parties ---------------------------------------------------------

# "the lenders party thereto", "us": no name in it
_GROUP = r"(?:(?:the|certain|each|its|several|various|other)\s|(?=(?:Company|Registrant|us)\b))"
_AND = r"(?:\s*,\s*(?:and\s)?|\s(?:and|&)\s)"
# "its wholly owned subsidiary, Opco LLC", "certain of its subsidiaries, Opco LLC"
_ITS_OWN = (r"(?:its|our|certain|the Company['\u2019]s)\s(?:[a-z][\w-]*,?\s){0,5}"
            r"(?:subsidiary(?:\sbank)?|subsidiaries|affiliates?|operating partnership),?\s")
_NEXT = rf"{_AND}(?={_NAME}|{_GROUP})"
_UP_TO_NEXT = rf"[^,;()]*?(?=[,;()]|{_NEXT}|$)"
# ', a Delaware corporation and a direct, wholly owned subsidiary of X ("Sample"), as administrative agent'
_ABOUT = (rf"(?:\s*{_BRACKET}|,?\s(?!{_ITS_OWN})(?:an?|the(?!\s(?:Company|Registrant)\b)|each|as|acting|its|our|solely|"
          rf"(?:wholly|majority)[\s-]owned|organized|incorporated)\s{_UP_TO_NEXT})*")
_PARTY = re.compile(
    rf"\s*(?:(?:(?P<own>{_ITS_OWN})|(?:each of|both)\s)?(?P<name>{_NAME})|{_GROUP}{_UP_TO_NEXT})(?P<about>{_ABOUT})")
# A name behind a comma can belong to the noun in front of it: "the landlord, X" is the party, but in "the space of the
# tenant, X" and "an affiliate of our stockholder, X" the noun stands behind one of these words, so X is somebody else.
_DEEPER = re.compile(r"(?<!\blaws\s)\b(?:of|by|for|to|from|through|between|among|with)\s")
# "the Buyer and X" are two parties, "the Farmers and Merchants Bank" is one.
_KNOWN_PARTY = re.compile(
    r"\b(?:Company|Registrant|Parent|Buyer|Seller|Purchaser|Borrower|Lender|Issuer|Guarantor|Investor|\w*[Hh]older|Agent|"
    r"Landlord|Subsidiary)s?$")
# "A, Inc. and B Corp. agreed to": B Corp. starts a new thought. But not "B Corp. dated", "B Corp. managed by".
_VERB_BEHIND = re.compile(
    r",?\s(?:(?!dated\b|related\b)\w+ed\b(?!\s(?:by|in|under|at|with|and)\b)|has|have|had|is|are|was|were|will|shall|may|can)\b")
_ROLE = re.compile(
    r"(?i)\b(?:(?:(?:administrative|collateral|sales|placement|warrant|transfer|depository)\s)+(?:agent|bank)|agents?|lenders?|"
    r"trustee|underwriters?|investors?|(?:note)?holders?|purchasers?|buyers?|sellers?|landlord|customer|supplier|manufacturer|"
    r"distributor|licensor|licensee)\b")

# --- Who stands in front of "entered into" ------------------------------------------

# Here a company can also have a short name, such as "the Company", "we" or "Sample".
_SHORT = r"\b(?:[a-z]{1,3}(?=[A-Z])|[A-Z])[\w&'\u2019-]*(?:\s[A-Z][\w&'\u2019-]*){0,5}"
_ONE_SIGNER = re.compile(
    rf"(?:(?P<name>{_NAME})|(?P<short>(?:[Tt]he\s)?{_SHORT}|\b(?:[Tt]he\s(?:company|registrant)|we)\b))(?P<about>{_ABOUT})")
_ALSO = rf"(?:(?:have|has|had|each|also|then|\w+ly|on\s{_DATE},?)\s)*"
_VERB_AHEAD = re.compile(rf",?\s{_ALSO}$")
# The last one, also in '(the "Company") in the British Virgin Islands,'
_LAST_SIGNER = re.compile(rf"{_ONE_SIGNER.pattern}(?:\sin\s(?:the\s)?{_SHORT})?(?:,?\s{_ALSO}|(?<=\S))$")
_BEHIND_A_DATE = re.compile(rf"{_DATE}(?:\s*{_BRACKET})?,?\s")
# In "a customer of the Company entered into", the company is not the one who signed.
_BELONGS_TO = re.compile(r"(?<!subsidiary)(?<!subsidiaries)(?<!affiliate)(?<!affiliates)\s(?:of|to|by|with|for|from|between|nor)\s$")
# "the Company, through its subsidiary, Opco LLC," and "the Company and certain of its subsidiaries party thereto"
_SUBSIDIARY_SIGNED = re.compile(
    r"(?:,?\s)?\b(?:(?:acting|by|and|through|together|with|each|certain|one|all|of)\s)*"
    r"(?P<whose>[Ii]ts|[Oo]ur|[Tt]he\s(?:Company|Registrant)['\u2019]s)\s(?:[a-z][\w-]*,?\s){0,5}subsidiar(?:y|ies)\b"
    rf"(?:,?\s{_NAME})?{_ABOUT}(?:,?\s(?:party|and\sother)\s[^,;()]*)?(?:\s*{_BRACKET})?,?\s{_ALSO}$")
_THE_PARTIES_SIGNED = re.compile(rf"\b[Tt]he\sparties\s{_ALSO}$")
# "The Company closed its offering and entered into". Not "The Company bought Target, which makes wafers and entered into".
_ALSO_SIGNED = re.compile(rf"(?:(?!\b(?:that|which|who|whose)\b)[^;])*\sand\s{_ALSO}$")

# --- The company's own side -------------------------------------------------------

# A brand of one such word would make "American Wafers, Inc." a subsidiary of "American Chips, Inc.".
_COMMON_WORDS = frozenset(
    "advanced allied american applied atlantic blue canadian capital central china digital eastern energy federal first "
    "general global golden great green international national new north northern pacific premier red royal silver south "
    "southern standard summit sun united universal us usa western world".split())
_THE_COMPANY = re.compile(r"(?:[Tt]he\s)?(?:Company|Registrant)\b(?!['\u2019])")
_COMPANY_IN_A_GROUP = re.compile(  # "the Company", "the Company's domestic subsidiaries"
    r"^\s*(?:(?:the\s)?(?:Company|Registrant)|us)\b(?!['\u2019])"
    r"|\b(?:its|our|Company['\u2019]s)\s(?:[\w-]+\s){0,5}subsidiar|\bsubsidiar(?:y|ies)\sof\sthe\s(?:Company|Registrant)\b")
_OWNED = re.compile(
    r"\b(?:(?:subsidiary|affiliate|division|[Oo]perating\s[Pp]artnership)\b(?:\sof\s(?P<parent>[^,;()\n]+))?"
    r"|owned\sby\s(?P<owner>[^,;()\n]+))")
_IS_OWNED = re.compile(  # "Opco is an indirect subsidiary of the Company", "Opco LLC, which is our subsidiary"
    rf"(?P<name>{_NAME}|{_SHORT})(?:\s*{_BRACKET})?(?:,?\swhich)?\s(?:is|was)\s"
    rf"(?:(?P<whose>an?|the|our|the Company['\u2019]s)\s)?(?:[a-z][\w-]*,?\s){{0,4}}{_OWNED.pattern}")
_MERGER_COMPANY = re.compile(r"(?i)\bmerger\s?(?:sub|co)\b|\bacquisition\s?(?:corp\.?\s)?sub\b")
# "Opco LLC (together with the Company, the "Borrowers")", but not '(together with the Company, the "Parties")'
_SAME_SIDE = re.compile(
    r"(?i)\b(?:borrower|guarantor|(?<!credit\s)(?<!l/c\s)issuer)s?\b|together with the company\b[^()]*[\"\u201c](?!parties)")
# '("Sample")' and '(the "Seller", and together with the Company, the "Parties")': only the first one is this company's.
_SHORT_NAME = re.compile("[\"\u201c]\\s?([^\"\u201c\u201d]+?),?\\s?[\"\u201d]")
_DESCRIBED = re.compile(rf"(?P<name>{_NAME})(?P<about>{_ABOUT})")

# --- New or old, and how much ------------------------------------------------------

_DATE_OF_REPORT = re.compile(r"(?i)date of (?:report|earliest event)")
# "As previously disclosed, ...", "the Company had entered into". But "the previously announced sale" is no old story.
_OLD_STORY = re.compile(
    r"(?i)\bas previously (?:disclosed|reported|announced|described)"
    r"|\bpreviously (?:disclosed|reported|announced)\s(?:that|in|on)\b"
    r"|\bas (?:disclosed|reported|announced|described)\b(?!\s(?:above|below|herein|today|elsewhere|(?:in|under)\s(?:this|item)))"
    r"|\b(?:had|previously|originally)\s(?:also\s)?$")
OLD_AFTER_DAYS = 60
# A company has four business days to report a contract. So one from the week of the report is new, also if the
# sentence says "as previously announced".
NEWS_FOR_DAYS = 7
# "June 1, 2026", "1 June 2026", "March 2019", "early 2019", "the third quarter of 2019"
_WHEN = (rf"(?:or about\s|early\s|late\s|(?:the\s\w+\s(?:quarter|half)\sof\s)?(?:fiscal\s)?(?:year\s)?)"
         rf"(?:(?:\d{{1,2}}\s)?(?P<month>{'|'.join(_MONTHS)})\s(?:(?P<day>\d{{1,2}}),\s?)?)?(?P<year>(?:19|20)\d\d)\b")
# Not the date in "since the merger of March 2019, the Company". And not "effective January 1, 2026": a new contract can
# say that it counts from an earlier day.
_ON_A_DATE = re.compile(rf"(?:^|[,;:]\s|\b(?:and|that)\s)(?i:on|in|during)\s{_WHEN}")
_DATE_BEHIND = re.compile(rf"(?:,?\s*{_BRACKET})*,?\s(?:on|in|dated(?:\sas)?(?:\sof)?)\s{_WHEN}")
_INTENT = re.compile(r"(?i)\bletters? of intent\b|\bmemorandum of understanding\b|\bterm sheet\b")
_CHANGE = re.compile(r"(?i)\b(?:amendments?|amended|amending|restated|renewals?|renewed|extensions?|extended)\b")

# Not "NZ$5 million": without the letters it looks like US dollars.
_CURRENCY = (r"(?<![A-Za-z])(?:(?:US|USD|CAD|AUD|HKD|HK|NT)\s?|[CASR])?\$|[\u20ac\u00a3\u00a5\u20a9]|"
             r"\b(?:USD|EUR|GBP|CHF|JPY|KRW|RMB|CNY|CAD|AUD|INR|SEK|NOK|DKK|NIS)")
_NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?(?![\d,.]*\d)"
_MILLIONS = r"[\s-]?(?:(?i:thousand|million|billion|trillion|mil|mn)|bn|mm?|[MBK]M?)\b"
_AMOUNT = re.compile(  # also "$3 to $5 million" as one amount, because "$3" alone would be wrong
    rf"(?:{_CURRENCY})\s?{_NUMBER}(?:\s?(?:to|and|or|[-\u2013])\s?(?:{_CURRENCY})?\s?{_NUMBER}(?={_MILLIONS}))?"
    rf"(?P<unit>{_MILLIONS})?(?!\w)")
# The price of one share says nothing about a business contract.
_PER_SHARE_BEHIND = re.compile(r"\s(?:par value|(?:per|a|for each)\s(?:\w+\s){0,3}?(?:share|warrant|ADS|unit)s?\b)")
_PER_SHARE_IN_FRONT = re.compile(r"(?:par value|per share|exercise price|conversion price)(?:\s(?:of|equal to|is))?\s$")
MAX_AMOUNTS = 3
SIGNS_BEHIND = 500  # characters. The rule engine looks up to 400 behind a name such as "Subscription Agreement"

# --- Where to look ----------------------------------------------------------------

# A line can end in the middle of a sentence: (the "Company") on three lines, or a table cell for each part.
_LINE_END = "(?<=[.:;])\\n|(?<!\u201c)\\n(?![a-z\u201d,;)])"
_SENTENCE_END = re.compile(
    rf"{_LINE_END}|(?<!\bInc)(?<!\bLtd)(?<!\bCorp)(?<!\bCo)(?<!\bPte)(?<!\bPty)(?<!\bSdn)(?<!\bNo)(?<!\bMr)(?<!\bMs)(?<!\bDr)"
    "(?<![\\s.(][A-Za-z])\\.[\"\u201d]?\\s+(?=[A-Z\"\u201c])"
    r"|\.\s+(?=(?:The|On|In|Under|Pursuant|As|This)\s)")
MAX_SENTENCE = 4000  # characters. Longer is no sentence, but a table or a list without full stops
# Where a line or a sentence starts. "Described in Item 8.01" is no heading.
_HEADING_AHEAD = re.compile(r"(?m)(?:^|\.\s)\W{0,5}\w?$")
# The cover page: "Example Chips, Inc. (Exact name of registrant as specified in its charter)".
_COVER = re.compile(r"(?:^|\n|_|\b20\d\d)[^\S\n]*([^\s_][^\n_]{1,99}?)\s*\((?i:exact name of registrant)")


def _end(text: str) -> int:
    """Where the text ends. An old log keeps only the opening lines and "...". A word that is cut there is no name."""
    if not text.endswith("..."):
        return len(text)
    end = len(text) - 3
    return end if text[:end].endswith(".") else text.rfind(" ", 0, end) + 1


def _items_101(text: str) -> Iterator[tuple[int, int]]:
    """Where the text under "Item 1.01" stands. The items behind it repeat the contract or tell about others.
    There can be two parts: a table of contents names the item too."""
    end, start, found = _end(text), None, False
    for heading in ITEM_HEADING.finditer(text, 0, end):
        at_the_start = _HEADING_AHEAD.search(text, max(0, heading.start() - 7), heading.start())
        if "1.01" in heading.group():
            if start is None and (at_the_start or not found):
                start, found = heading.end(), True
        elif start is not None and at_the_start:
            yield start, heading.start()
            start = None
    if start is not None or not found:
        yield start or 0, end


def _sentences(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    """Where each sentence starts and ends, without the spaces around it."""
    for behind in [*(stop.end() for stop in _SENTENCE_END.finditer(text, start, end)), end]:
        part = text[start:behind]
        sentence = part.strip()
        if 0 < len(sentence) <= MAX_SENTENCE:
            first = start + part.index(sentence)
            yield first, first + len(sentence)
        start = behind


# --- The company's own side: never the other side ----------------------------------

def _brand(company: str) -> str:
    """How the names of a company and its subsidiaries start: "axt" for AXT INC, "t stamp" for T Stamp Inc."""
    words = re.sub(r"[,.'\u2019]", "", company.casefold()).removeprefix("the ").split()
    one_is_enough = words and len(words[0]) > 2 and words[0] not in _COMMON_WORDS
    return " ".join(words[:1] if one_is_enough else words[:2])


def _parent(about: str) -> str | None:
    """The owner in "a subsidiary of X" and "wholly owned by X". Empty: it has one, but nobody says who."""
    owned = _OWNED.search(about)
    return owned and (owned["parent"] or owned["owner"] or "").strip()


@dataclass(frozen=True)
class _Filer:
    """The company that filed, and the names that belong to it."""
    brand: str
    owned: frozenset[str] = frozenset()  # names that the text calls its subsidiaries, also far from the signature

    def is_company(self, name: str, about: str = "") -> bool:
        """The company itself or its subsidiary. If it signed, the company did."""
        if _THE_COMPANY.fullmatch(name) or name in ("we", "We") or re.search("[\"\u201c]\\s?(?:Company|Registrant)\\b", about):
            return True
        short_name = _SHORT_NAME.search(about)
        return self._is_known(name) or bool(short_name and short_name[1] in self.owned) or self.is_parent(_parent(about) or "")

    def is_signer(self, signer: re.Match[str]) -> bool:
        return self.is_company(signer["name"] or signer["short"], signer["about"])

    def is_parent(self, parent: str) -> bool:
        return bool(_THE_COMPANY.match(parent)) or self._is_known(parent)

    def _is_known(self, name: str) -> bool:
        return name in self.owned or bool(self.brand) and _brand(name) == self.brand

    def is_own(self, name: str, about: str = "") -> bool:
        """Also a name that only may belong to the company: it is left out, but it does not prove who signed.
        So "Sampleton, Inc." is left out for a company called Sample."""
        parent = _parent(about)
        return (self.is_company(name, about) or bool(_MERGER_COMPANY.search(name)) or self._looks_alike(name)
                or parent is not None and (parent.startswith(("the Company", "our ")) or not parent or self._looks_alike(parent)))

    def _looks_alike(self, name: str) -> bool:
        return bool(self.brand) and _brand(name).startswith(self.brand)


def _filer(text: str, company: str) -> _Filer:
    if not company and (cover := _COVER.search(text)):
        company = cover[1]
    filer = _Filer(_brand(company))
    owned = set()
    for party in _DESCRIBED.finditer(text):  # also "New Name, Inc. (the "Company")"
        if filer.is_company(party["name"], party["about"]) or _parent(party["about"]) == "":
            short_name = _SHORT_NAME.search(party["about"])
            owned.update((party["name"], short_name[1] if short_name else party["name"]))
    filer = _Filer(filer.brand, frozenset(owned))
    owned.update(m["name"] for m in _IS_OWNED.finditer(text)
                 if m["whose"] in ("our", "the Company's", "the Company\u2019s") or filer.is_parent(m["parent"] or m["owner"] or ""))
    return _Filer(filer.brand, frozenset(owned))


# --- Who signed ---------------------------------------------------------------------

def _name(text: str, party: re.Match[str]) -> Name:
    role = _ROLE.search(party["about"])
    return Name(party["name"], party.start("name"), party.end("name"), role and role.group())


class _Parties(NamedTuple):
    names: tuple[Name, ...]
    has_company: bool  # is the company itself or its subsidiary in the list?
    end: int           # where the list ends


def _parties(text: str, start: int, end: int, filer: _Filer, a_verb_ends_it: bool = True) -> _Parties:
    """The names in "the Company, A, B and C". It stops at the first party that it cannot read.
    a_verb_ends_it: in "the Company entered into a contract with A, and B agreed to help", B is no party."""
    short_name = re.compile(
        rf"[\s,]*{re.escape(filer.brand)}(?={_AND})(?P<own>)(?P<name>)(?P<about>)", re.IGNORECASE)
    names: dict[str, Name] = {}
    has_company, first, list_end = False, True, start
    while party := (filer.brand and short_name.match(text, start, end)) or _PARTY.match(text, start, end):
        if a_verb_ends_it and not first and _VERB_BEHIND.match(text, party.end(), end):
            break
        name, about, first, list_end = party["name"], party["about"], False, party.end()
        if party["own"] is not None or (
                filer.is_company(name, about) if name else _COMPANY_IN_A_GROUP.search(party.group())):
            has_company = True
            if re.match(r",\seach\s", about):  # "A LLC and B LLC, each a subsidiary of the Company"
                names.clear()
        elif name and not filer.is_own(name, about) and not (has_company and _SAME_SIDE.search(about)):
            names.setdefault(name, _name(text, party))
        following = re.compile(_NEXT).match(text, party.end(), end)
        if not following or _next_is_unclear(party, following.group()):
            break
        start = following.end()
    return _Parties(tuple(names.values()), has_company, list_end)


def _next_is_unclear(party: re.Match[str], separator: str) -> bool:
    """Can the next name be something else than a party?"""
    if re.search(r"(?:subsidiaries|affiliates),?\s$", party["own"] or ""):
        return True  # "its subsidiaries, Opco LLC and Chipco LLC": nobody can tell where they end
    if party["own"] is not None or separator.strip() == ", and":
        return False
    last_words = re.split("[()]", party["about"] if party["name"] else party.group())[-1]
    if re.search(r"\bthere(?:to|in)$", last_words):  # "the lenders party thereto"
        return False
    if _DEEPER.search(last_words):
        return True
    # "the lenders and Smith, Jones & Company, LLC", "the Farmers and Merchants Bank, N.A."
    return not party["name"] and bool(re.search(r"\b[A-Z]\S*$", last_words)) and not _KNOWN_PARTY.search(last_words)


def _is_one_of_two(text: str, start: int, end: int, filer: _Filer) -> bool:
    """Is the company one of the first two, also by a short name, as in "between Sample and Example"?"""
    first = _ONE_SIGNER.match(text, start + 1, end)  # behind the space
    separator = first and re.compile(_AND).match(text, first.end(), end)
    second = separator and _ONE_SIGNER.match(text, separator.end(), end)
    return any(party and filer.is_signer(party) for party in (first, second))


def _subject(text: str, start: int, verb: int) -> int:
    """Where the one who acts can stand: at the start of the sentence, or behind its last date."""
    return max([start, *(date.end() for date in _BEHIND_A_DATE.finditer(text, start, verb))])


def _joint_signers(text: str, start: int, verb: int, filer: _Filer) -> tuple[Name, ...] | None:
    """The names in "the Company, A and B entered into". None: this is no such list, or the company is not in it."""
    # The list starts with the sentence, behind a date, or with the company behind a comma.
    starts = [start, _subject(text, start, verb)]
    brand = rf"|(?i:{re.escape(filer.brand)})\b" if filer.brand else ""
    if company := re.compile(rf",\s(?=[Tt]he\s(?:Company|Registrant)\b{brand})").search(text, start, verb):
        starts.append(company.end())
    for position in starts:
        signers, separator = [], ""
        while signer := _ONE_SIGNER.match(text, position, verb):
            signers.append(signer)
            if _VERB_AHEAD.match(text, signer.end(), verb):
                break
            if not (following := re.compile(_AND).match(text, signer.end(), verb)):
                signer = None
                break
            position, separator = following.end(), following.group()
        # "As agreed with its parent, the Company, Opco LLC entered into" is no list: a list has an "and".
        if signer and re.search(r"and|&", separator) and any(map(filer.is_signer, signers)):
            return _other_side(text, signers, filer)
    return None


def _other_side(text: str, signers: list[re.Match[str]], filer: _Filer) -> tuple[Name, ...]:
    names: dict[str, Name] = {}
    for signer in signers:
        if filer.is_own(signer["name"] or signer["short"], signer["about"]):
            continue
        if not signer["name"]:  # "Smith, Jones & Company, LLC and the Company": a name that starts with "Smith"
            return ()
        if not _SAME_SIDE.search(signer["about"]):
            names.setdefault(signer["name"], _name(text, signer))
    return tuple(names.values())


def _company_signed(text: str, start: int, verb: int, filer: _Filer) -> bool:
    """The company or its subsidiary stands right in front of "entered into". If nobody can be read there,
    the answer is no."""
    if _THE_PARTIES_SIGNED.search(text, start, verb):
        return True
    behind_the_signer = verb
    if subsidiary := _SUBSIDIARY_SIGNED.search(text, start, verb):
        if subsidiary["whose"].lower() != "its":
            return True
        behind_the_signer = subsidiary.start()
    if signer := _LAST_SIGNER.search(text, start, behind_the_signer):
        return filer.is_signer(signer) and not _BELONGS_TO.search(text, start, signer.start())
    first = _ONE_SIGNER.match(text, _subject(text, start, verb), verb)
    return bool(first and filer.is_signer(first) and _ALSO_SIGNED.match(text, first.end(), verb))


# --- What is known about the contract -------------------------------------------------

def _date(month: str | None, day: str | None, year: str) -> date | None:
    """A month or a year without a day stands for its end."""
    try:
        return date(int(year), _MONTHS.index(month) + 1 if month else 12, int(day or 28))
    except ValueError:  # "June 31, 2026"
        return None


def _when(found: re.Match[str]) -> date | None:
    return _date(found["month"], found["day"], found["year"])


def _first_date(text: str) -> date | None:
    found = re.search(_DATE, text)
    return _date(*found.group().replace(",", " ").split()) if found else None


def _report_date(text: str) -> date | None:
    """The day of the event, from the cover page. It stands behind "Date of Report", or on the line in front of it."""
    if not (label := _DATE_OF_REPORT.search(text)):
        return None
    return _first_date(text[label.end():label.end() + 150]) or _first_date(text[max(0, label.start() - 60):label.start()])


def _status(contract: str, sentence: str, before: str, date_behind: date | None, reported: date | None) -> str:
    """before: the words in front of "entered into". date_behind: the date behind the contract's name or the parties."""
    changed = _CHANGE.search(contract)
    # Of two dates in front, the later one: "On June 1, 2026, to end the case that started in March 2024, the Company".
    signed_on = max(filter(None, map(_when, _ON_A_DATE.finditer(before))), default=None)
    if not signed_on and not changed:  # the date behind an amendment can be the one of the first contract
        signed_on = date_behind
    days = (reported - signed_on).days if reported and signed_on else None
    if days is not None and days > OLD_AFTER_DAYS or _OLD_STORY.search(before) and (days is None or days > NEWS_FOR_DAYS):
        return EARLIER
    if _INTENT.search(contract) or re.search(r"(?i)\bnon-?binding\b", sentence):
        return LETTER_OF_INTENT
    return CHANGED if changed else SIGNED


def _tags(text: str, start: int, contract_end: int, item_end: int, in_filing: set[str]) -> tuple[str, ...]:
    """The tags of the contract's name. in_filing: the tags of the whole text. It knows better what a short name
    stands for: "the Distribution Agreement" can be an Equity Distribution Agreement."""
    # Not into the next item: find_tags leaves out a loan or a lease that stands in front of the first heading.
    found = find_tags(text[start:min(contract_end + SIGNS_BEHIND, item_end)])
    return tuple(t.tag for t in found if t.start < contract_end - start and t.tag in in_filing)


def _amounts(text: str, start: int, end: int) -> tuple[Amount, ...]:
    """The first money amounts in this part of the text, each one once."""
    found: dict[str, Amount] = {}
    for amount in _AMOUNT.finditer(text, start, end):
        in_front = text[max(0, amount.start() - 40):amount.start()]
        # "$3, $5 and $7 million", "$12 per wafer": without a word such as million, a small number is no amount.
        too_small = not amount["unit"] and not re.search(r"\d,?\d{3}", amount.group())
        if too_small or _PER_SHARE_BEHIND.match(text, amount.end()) or _PER_SHARE_IN_FRONT.search(in_front):
            continue
        found.setdefault(amount.group(), Amount(amount.group(), amount.start(), amount.end()))
        if len(found) == MAX_AMOUNTS:
            break
    return tuple(found.values())


def _with_amounts(text: str, signings: list[tuple[int, Signing]], end: int) -> tuple[Signing, ...]:
    """Add the money amounts. The text about a contract goes from its sentence to the next signing."""
    result = []
    for i, (signed_at, signing) in enumerate(signings):
        start, stop = signing.start, end
        if i and signings[i - 1][1].start == start:  # two contracts in one sentence
            start = signed_at
        if i + 1 < len(signings):
            next_at, following = signings[i + 1]
            stop = next_at if following.start == signing.start else following.start
        if signing.is_business:
            signing = replace(signing, amounts=_amounts(text, start, stop))
        result.append(signing)
    return tuple(result)


@dataclass(frozen=True)
class _Contract:
    """A contract in a sentence, before anything is known about it."""
    at: int              # where the sentence says that it was signed
    start: int           # its name, with the article
    end: int
    names: tuple[Name, ...]
    before: str          # the words in front of "entered into", which can say when
    date_behind: date | None


def _by_verb(text: str, start: int, end: int, filer: _Filer) -> Iterator[_Contract]:
    """Contracts that the company "entered into", "signed" or "executed"."""
    for signed in _ENTERED_INTO.finditer(text, start, end):
        joint = _joint_signers(text, start, signed.start(), filer)
        if joint is None and not _company_signed(text, start, signed.start(), filer):
            continue
        what = signed
        while what:  # one verb can stand for "a License Agreement with X and a Supply Agreement with Y"
            list_end = what.end()
            words, linked = what["words"], what["link"]
            if other := _OTHER_CONTRACT.search(words):
                words, linked = words[:other.start("rest")], None
            if contract := _CONTRACT.match(words):
                names = () if linked else joint or ()
                if linked and _SHORT_NAME_OR_DATE.fullmatch(words, contract.end()):
                    parties = _parties(text, what.end(), end, filer)
                    list_end = parties.end
                    if linked == "with" or parties.has_company or not _OF_ANOTHER.search(words):
                        names = parties.names
                first = what.start("words")
                dated = _DATE_BEHIND.match(words, contract.end()) or _DATE_BEHIND.match(text, list_end, end)
                yield _Contract(what.start(), first, first + contract.end(), names, text[start:signed.start()],
                                _when(dated) if dated else None)
            what = _AND_ANOTHER.match(text, list_end, end)


def _by_date(text: str, start: int, end: int, filer: _Filer, reported: date | None) -> Iterator[_Contract]:
    """Contracts between the company and somebody that are dated in the week of the report."""
    for dated in _DATED_CONTRACT.finditer(text, start, end):
        signed_on = _first_date(dated["date"])
        if reported and signed_on and abs((reported - signed_on).days) <= NEWS_FOR_DAYS:
            parties = _parties(text, dated.end(), end, filer, a_verb_ends_it=False)
            if parties.has_company or _is_one_of_two(text, dated.end(), end, filer):
                yield _Contract(dated.start(), dated.start(), dated.end("words"), parties.names, "", signed_on)


def find_signings(text: str, company: str = "") -> tuple[Signing, ...]:
    """Every contract that Item 1.01 says the company signed, in text order.

    company is who filed. Without it, the name comes from the cover page. If there is no cover page either,
    a subsidiary can look like the other side."""
    filer, reported = _filer(text, company), _report_date(text)
    in_filing = {t.tag for t in find_tags(text)}
    result: list[Signing] = []
    titles = set()
    for item_start, item_end in _items_101(text):
        signings: list[tuple[int, Signing]] = []
        for start, end in _sentences(text, item_start, item_end):
            sentence = text[start:end]
            contracts = list(_by_verb(text, start, end, filer))
            told_by_verb = bool(contracts)
            for c in contracts or _by_date(text, start, end, filer, reported):
                title = _ARTICLE.sub("", text[c.start:c.end])
                if not told_by_verb and title in titles:  # "The description of the Supply Agreement, dated ..."
                    continue
                titles.add(title)
                signings.append((c.at, Signing(
                    title, _tags(text, c.start, c.end, item_end, in_filing),
                    _status(title, sentence, c.before, c.date_behind, reported), c.names, (), sentence, start, end)))
        result += _with_amounts(text, signings, item_end)
    return tuple(result)
