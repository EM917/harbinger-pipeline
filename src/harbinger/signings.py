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
_WORD = r"(?:(?:[a-z]{1,3}(?=[A-Z])|[A-Z0-9\u00c0-\u00de])[\w&'\u2019./-]*|\([A-Z]\w*\))"  # "Sample", "eSample", "(Japan)"
# "Bank, N.A." is no company. In "Sample Chase, Bank, N.A." it is the end of a name that cannot be read.
_ONLY_THE_END = (
    r"(?:(?:Bank|Trust|Capital|Company|Holdings?|Partners|Securities|Markets|Group|Funds?|Investments?|Management)\s?){1,4}"
    rf",?\s?{_LEGAL_FORM}")
# "And" does not join words here: "Alpha and Beta Corp." can be two companies.
_NAME = (
    rf"(?!The Company\b|{_ONLY_THE_END}){_WORD}(?:\s(?:(?:&|of|of the)\s)?{_WORD}){{0,8}}?,?\s{_LEGAL_FORM}(?:,?\s{_LEGAL_FORM})*"
    r"(?:\s[IVX]+\b|,\s[A-Z]\w+\sBranch\b)?"  # "Sample Acquisition Corp. II", "Sample Bank AG, Stamford Branch"
    # Then the name has to be over. "Sample Inc.'s subsidiary", "Fund, LLC - Series 5" and "Company of Ohio" go on.
    # So does "Sample Corp. Holdings LLC".
    rf"(?=(?<=\.)\s|\s*(?:$|[,.;:()])|\s[a-z])(?!\s[-\u2010-\u2015]|\sof\b|\s(?:{_WORD}\s){{0,3}}?{_LEGAL_FORM})"
)

# --- The signature and the contract (proofs 1 and 2) ----------------------------

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
           "December")
_DATE = rf"(?:{'|'.join(_MONTHS)})\s\d{{1,2}},\s?\d{{4}}"
_BRACKET = r"\([^()]*\)"
_LINK = r"(?:(?:by and )?(?P<link>between|among|with)\b)"
_LINK_AHEAD = r"(?:(?:by and )?(?:between|among)|with)\b"
# A new thought starts here: in "a Supply Agreement under the licence with X" nobody says that X signed the
# Supply Agreement. The same goes for "to", but not in "Amendment No. 1 (the "Amendment") to the Supply Agreement".
_NEW_THOUGHT = (
    r"\b(?:under|pursuant|which|whereby|whose|that(?!\scertain)|regarding|relating|related|connection|accordance|"
    r"together|along|for|by|to|providing|amending|replacing)\b"
)
_AMENDMENT_TO = rf"(?i:amendment)(?:\sNo\.\s?\d+)?(?:,?\s*{_BRACKET})?\sto\b"
_CONTRACT_WORD = (
    r"(?i:\b(?:agreement|contract|amendment|lease|licen[cs]e|facility|note|letter of intent|memorandum of understanding|term sheet|"
    r"statement of work|purchase order|plan of (?:merger|reorganization)(?: and reorganization)?)s?)(?:\sNo\.\s?\d+)?"
)
_ENTERED_INTO = re.compile(
    r"\b(?:entered into|signed|executed)\s(?=(?i:an?|the|that|those|certain|several|two|three|its)\s|[A-Z(])"
    rf"(?P<words>(?:{_AMENDMENT_TO}|{_BRACKET}|(?!{_LINK_AHEAD}|{_NEW_THOUGHT})[^()])++){_LINK}?")
# The words up to the last contract word. Only a short name and a date may stand between it and "with".
_CONTRACT = re.compile(rf"(?:{_BRACKET}|[^()])*{_CONTRACT_WORD}")
_ARTICLE = re.compile(r"(?i)^(?:an?|the|that|those|its)\s(?:certain\s)?")
_DATED = r",?\s(?:each\s)?(?:dated|effective)(?:\sas)?(?:\sof)?\s"
_SHORT_NAME_OR_DATE = re.compile(rf"(?:,?\s*{_BRACKET}|{_DATED}{_DATE})*[\s,]*")
# "The information about the Supply Agreement, dated June 1, 2026, between the Company and X": no word says "signed".
_DATED_CONTRACT = re.compile(
    rf"(?<![\w-])(?P<words>[A-Z](?:[\w&'\u2019/-]*,?\s(?:(?:and|of|to|for|&|No\.)\s)?(?=[A-Z0-9])){{0,14}}?"
    r"(?:Agreement|Contract|License)s?\b)"
    rf"(?:,?\s*{_BRACKET})*{_DATED}(?P<date>{_DATE})(?:,?\s*{_BRACKET})*,?\s{_LINK}")
_ALSO = r"(?:(?:have|has|had|each|also)\s)*"
# With one of these in front of "entered into", the company may not be the one who signed. Nor in "the Company's customer
# entered into" and "the Company bought Target, which entered into".
_SOMEBODY_ELSE = re.compile(
    r"(?i:holders?\b|\b(?:directors?|officers?|employees|investors?|purchasers?|not)\b)"
    r"|\b(?:(?:Company|Registrant)['\u2019]s|[Oo]ur|[Ii]ts)\s(?:(?!subsidiar|Company|Registrant|we\b)[\w-]+\s){1,5}$"
    rf"|\b(?:which|who|that)\s{_ALSO}$")

# --- The list of parties ---------------------------------------------------------

# "the lenders party thereto", "us": no name in it
_GROUP = r"(?:(?:the|certain|each|its|several|various|other)\s|(?=(?:Company|Registrant|us)\b))"
_AND = r"(?:\s*,\s*(?:and\s)?|\s(?:and|&)\s)"
# "its wholly owned subsidiary, Opco LLC", "certain of its subsidiaries, Opco LLC"
_ITS_OWN = (r"(?:its|our|certain|the Company['\u2019]s)\s(?:[a-z][\w-]*,?\s){0,5}"
            r"(?:subsidiary|affiliate|(?P<more>subsidiaries|affiliates)),?\s")
_NEXT = rf"{_AND}(?={_NAME}|{_GROUP})"
_UP_TO_NEXT = rf"[^,;()]*?(?=[,;()]|{_NEXT}|$)"
# ', a Delaware corporation and a direct, wholly owned subsidiary of X ("Sample"), as administrative agent'
_ABOUT = (rf"(?:\s*{_BRACKET}|,?\s(?:an?|the|as|acting|its|our|solely|(?:wholly|majority)[\s-]owned|organized|incorporated)\s"
          rf"{_UP_TO_NEXT})*")
_PARTY = re.compile(
    rf"\s*(?:(?:(?P<own>{_ITS_OWN})|(?:each of|both)\s)?(?P<name>{_NAME})|{_GROUP}{_UP_TO_NEXT})(?P<about>{_ABOUT})")
# The next name may not be a party if a capital word stands in front of it: "the lenders and Smith, Jones & Company, LLC",
# "a joint venture of Alpha Corp. and Beta Corp.". But "the Buyer, A" and "under the laws of Japan, A" are clear.
_LAST_WORDS = re.compile(
    r"(?P<clear>\bthe\s|\blaws\sof\s|(?=(?:Company|Registrant)$))?\b[A-Z][\w&.'\u2019-]*(?:\s[A-Z][\w&.'\u2019-]*){0,5}$")
# Those in front of "entered into" can also have a short name, such as "the Company" or "Sample".
_SHORT = r"\b(?:[a-z]{1,3}(?=[A-Z])|[A-Z])[\w&'\u2019-]*(?:\s[A-Z][\w&'\u2019-]*){0,5}"
_SIGNER = rf"(?:(?P<name>{_NAME})|(?P<short>(?:[Tt]he\s)?{_SHORT}))(?P<about>{_ABOUT})"
_ONE_SIGNER = re.compile(_SIGNER)
_LAST_SIGNER = re.compile(rf"{_SIGNER},?\s{_ALSO}$")
_VERB_AHEAD = re.compile(rf",?\s{_ALSO}$")
_BEHIND_A_DATE = re.compile(rf"{_DATE}(?:\s*{_BRACKET})?,?\s")
_ROLE = re.compile(
    r"(?i)\b(?:(?:(?:administrative|collateral|sales|placement|warrant|transfer|depository)\s)+(?:agent|bank)|agents?|lenders?|"
    r"trustee|underwriters?|investors?|(?:note)?holders?|purchasers?|buyers?|sellers?|landlord|customer|supplier|manufacturer|"
    r"distributor|licensor|licensee)\b")

# --- The company's own side -------------------------------------------------------

# A brand of one such word would make "American Wafers, Inc." a subsidiary of "American Chips, Inc.".
_COMMON_WORDS = frozenset(
    "advanced allied american applied atlantic blue canadian capital central china digital eastern energy federal first "
    "general global golden great green international national new north northern pacific premier red royal silver south "
    "southern standard summit sun united universal us usa western world".split())
_OWNED = r"\b(?:subsidiary|affiliate|division)\b"
_MERGER_COMPANY = re.compile(r"(?i)\bmerger\s?(?:sub|co)\b|\bacquisition\s?(?:corp\.?\s)?sub\b")
# '("Sample")' and '(the "Seller", and together with the Company, the "Parties")': only the first one is this company's.
_SHORT_NAME = re.compile("[\"\u201c]([^\"\u201c\u201d]+?),?[\"\u201d]")
# "Sample, Inc. and Beta Corp. agreed to": Beta Corp. starts a new thought.
_VERB_BEHIND = re.compile(
    r"\s(?:has|have|had|is|are|was|were|will|agreed|entered|signed|executed|provided|guaranteed|issued|granted|acquired|"
    r"sold|purchased)\b")
_DESCRIBED = re.compile(rf"(?P<name>{_NAME})(?P<about>{_ABOUT})")
_IS_OWNED = re.compile(  # "Opco is an indirect subsidiary of the Company", "Opco LLC, which is our subsidiary"
    rf"(?P<name>{_NAME}|{_SHORT})(?:\s*{_BRACKET})?(?:,?\swhich)?\s(?:is|was)\s(?P<whose>an?|the|our|the Company['\u2019]s)\s"
    rf"(?:[a-z][\w-]*,?\s){{0,4}}{_OWNED}(?:\sof\s(?P<parent>[^,;()\n]+))?")

# --- New or old, and how much ------------------------------------------------------

_DATE_OF_REPORT = re.compile(r"(?i)date of (?:report|earliest event)")
# "As previously disclosed, ...", "the Company had entered into". But "the previously announced sale" is no old story.
_OLD_STORY = re.compile(
    r"(?i)\bas previously (?:disclosed|reported|announced|described)"
    r"|\bpreviously (?:disclosed|reported|announced)\s(?:that|in|on)\b"
    r"|\bas (?:disclosed|reported|announced)\b(?!\s(?:above|below|herein|today|elsewhere|(?:in|under)\s(?:this|item)))"
    r"|\b(?:had|previously|originally)\s(?:also\s)?$")
OLD_AFTER_DAYS = 60
# A company has four business days to report a contract. So one from the week of the report is new, also if the
# sentence says "as previously announced".
NEWS_FOR_DAYS = 7
# "On June 1, 2026," and also "In March 2019," and "In 2019,". Not the date in "since the merger of March 2019, the Company".
_ON_A_DATE = re.compile(
    rf"(?:^|[,;:]\s|\b(?:and|that)\s)(?i:on|in|effective|as of)\s(?:or about\s|early\s|late\s)?"
    rf"(?:(?P<month>{'|'.join(_MONTHS)})\s(?:(?P<day>\d{{1,2}}),\s?)?)?(?P<year>(?:19|20)\d\d)\b")
_INTENT = re.compile(r"(?i)\bletters? of intent\b|\bmemorandum of understanding\b|\bterm sheet\b")
_CHANGE = re.compile(r"(?i)\b(?:amendments?|amended|amending|restated|renewals?|renewed|extensions?|extended)\b")

_CURRENCY = (r"(?:\b(?:US|USD|CAD|AUD|HKD|HK|NT|C|A|S|R)\s?)?\$|[\u20ac\u00a3\u00a5\u20a9]|"
             r"\b(?:USD|EUR|GBP|CHF|JPY|KRW|RMB|CNY|CAD|AUD|INR|SEK|NOK|DKK|NIS)")
_NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?(?![\d,.]*\d)"
_MILLIONS = r"[\s-]?(?:thousand|million|billion|trillion|bn|mm?|[MBK]M?)\b"
_AMOUNT = re.compile(  # also "$3 to $5 million" as one amount, because "$3" alone would be wrong
    rf"(?:{_CURRENCY})\s?{_NUMBER}(?:\s?(?:to|and|or|[-\u2013])\s?(?:{_CURRENCY})?\s?{_NUMBER}(?={_MILLIONS}))?"
    rf"(?:{_MILLIONS})?(?!\w)")
# The price of one share says nothing about a business contract.
_PER_SHARE_BEHIND = re.compile(r"\s(?:par value|(?:per|a|for each)\s(?:\w+\s){0,3}?(?:share|warrant|ADS|unit)s?\b)")
_PER_SHARE_IN_FRONT = re.compile(r"(?:par value|per share|exercise price|conversion price)(?:\s(?:of|equal to|is))?\s$")
MAX_AMOUNTS = 3
SIGNS_BEHIND = 500  # characters. The rule engine looks up to 400 behind a name such as "Subscription Agreement"

# --- Where to look ----------------------------------------------------------------

_SENTENCE_END = re.compile(
    r"\n|(?<!\bInc)(?<!\bLtd)(?<!\bCorp)(?<!\bCo)(?<!\bNo)(?<!\bMr)(?<!\bMs)(?<!\bDr)(?<![\s.(][A-Za-z])"
    "\\.[\"\u201d]?\\s+(?=[A-Z\"\u201c])"
    r"|\.\s+(?=(?:The|On|In|Under|Pursuant|As|This)\s)")
MAX_SENTENCE = 4000  # characters. Longer is no sentence, but a table or a list without full stops
# The cover page: "Example Chips, Inc. (Exact name of registrant as specified in its charter)".
_COVER = re.compile(r"(?:^|\n|_|\b20\d\d)\s*([^\n_]{2,100}?)\s*\((?i:exact name of registrant)")


def _end(text: str) -> int:
    """Where the text ends. An old log keeps only the opening lines and "...". A word that is cut there is no name."""
    if not text.endswith("..."):
        return len(text)
    end = len(text) - 3
    return end if text[:end].endswith(".") else text.rfind(" ", 0, end) + 1


def _item_101(text: str) -> tuple[int, int]:
    """Where Item 1.01 stands. The items behind it repeat the contract or tell about others."""
    text = text[:_end(text)]
    headings = list(ITEM_HEADING.finditer(text))
    first = next((i for i, h in enumerate(headings) if "1.01" in h.group()), None)
    if first is None:
        return 0, len(text)
    other = (h.start() for h in headings[first:] if "1.01" not in h.group())
    return headings[first].end(), next(other, len(text))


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
    words = re.sub(r"[,.]", "", company.casefold()).removeprefix("the ").split()
    one_is_enough = words and len(words[0]) > 2 and words[0] not in _COMMON_WORDS
    return " ".join(words[:1] if one_is_enough else words[:2])


@dataclass(frozen=True)
class _Filer:
    """The company that filed, and the names that belong to it."""
    brand: str
    owned: frozenset[str] = frozenset()  # names that the text calls its subsidiaries, also far from the signature

    def is_parent(self, parent: str) -> bool:
        return parent.startswith(("the Company", "the Registrant")) or bool(self.brand) and _brand(parent).startswith(self.brand)

    def is_own(self, name: str, about: str = "") -> bool:
        """The company itself, one with the same brand, its subsidiary or affiliate, or a company made for a merger."""
        if re.fullmatch("(?:[Tt]he )?(?:Company|Registrant)|We", name) or re.search("[\"\u201c](?:Company|Registrant)\\b", about):
            return True
        if self.brand and _brand(name).startswith(self.brand) or _MERGER_COMPANY.search(name):
            return True
        short_name = _SHORT_NAME.search(about)
        if name in self.owned or short_name and short_name[1] in self.owned:
            return True
        described = re.search(rf"{_OWNED}(?: of (.*))?", about, re.DOTALL)
        return bool(described) and (not described[1] or self.is_parent(described[1]))

    def is_named_in(self, text: str) -> bool:
        return bool(re.search(r"\b(?:Company|Registrant|[Ww]e|[Oo]ur|[Tt]he parties)\b", text)
                    or self.brand and re.search(rf"(?i)\b{re.escape(self.brand)}\b", text))


def _filer(text: str, company: str) -> _Filer:
    if not company and (cover := _COVER.search(text)):
        company = cover[1]
    filer = _Filer(_brand(company))
    owned = {m["name"] for m in _IS_OWNED.finditer(text)
             if m["whose"] in ("our", "the Company's", "the Company\u2019s") or filer.is_parent(m["parent"] or "")}
    for party in _DESCRIBED.finditer(text):
        if filer.is_own("", party["about"]):  # also "New Name, Inc. (the "Company")"
            short_name = _SHORT_NAME.search(party["about"])
            owned.update((party["name"], short_name[1] if short_name else party["name"]))
    return _Filer(filer.brand, frozenset(owned))


# --- Who signed ---------------------------------------------------------------------

def _name(text: str, party: re.Match[str]) -> Name:
    role = _ROLE.search(party["about"])
    return Name(party["name"], party.start("name"), party.end("name"), role and role.group())


def _parties(text: str, start: int, end: int, filer: _Filer) -> tuple[Name, ...]:
    """The names in "the Company, A, B and C". It stops at the first party that it cannot read."""
    short_name = re.compile(
        rf"[\s,]*{re.escape(filer.brand)}(?={_AND})(?P<own>)(?P<more>)(?P<name>)(?P<about>)", re.IGNORECASE)
    names: dict[str, Name] = {}
    while party := (filer.brand and short_name.match(text, start, end)) or _PARTY.match(text, start, end):
        if names and _VERB_BEHIND.match(text, party.end(), end):
            break
        if party["name"] and not party["own"] and not filer.is_own(party["name"], party["about"]):
            names.setdefault(party["name"], _name(text, party))
        following = re.compile(_NEXT).match(text, party.end(), end)
        if not following or _next_is_unclear(party, following.group()):
            break
        start = following.end()
    return tuple(names.values())


def _next_is_unclear(party: re.Match[str], separator: str) -> bool:
    """Can the next name be something else than a party?"""
    if party["more"]:  # "its subsidiaries, Opco LLC and Chipco LLC": nobody can tell where they end
        return True
    if party["own"] is not None or party["name"] and not party["about"] or separator.strip() == ", and":
        return False
    last_words = _LAST_WORDS.search(party.group())
    return bool(last_words) and last_words["clear"] is None and not _ROLE.search(last_words.group())


def _is_party(text: str, start: int, end: int, filer: _Filer) -> bool:
    """Is the company one of the first two in "the Company and Sample", "Sample, Inc. and the Company"?"""
    first = _PARTY.match(text, start, end)
    second_end = re.compile(r"[^,;()]*").match(text, first.end() if first else start, end).end()
    return filer.is_named_in(text[start:second_end])


def _joint_signers(text: str, start: int, verb: int, filer: _Filer) -> tuple[Name, ...] | None:
    """The names in "the Company, A and B entered into". None: this is no such list, or the company is not in it."""
    # The list starts with the sentence, behind a date, or with the company behind a comma.
    starts = [start, *[m.end() for m in _BEHIND_A_DATE.finditer(text, start, verb)][-1:]]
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
        # "After its merger with the Company, Target entered into" is no list: a list has an "and".
        if signer and re.search(r"and|&", separator) and any(filer.is_own(s["name"] or s["short"], s["about"]) for s in signers):
            return _other_side(text, signers, filer)
    return None


def _other_side(text: str, signers: list[re.Match[str]], filer: _Filer) -> tuple[Name, ...]:
    names: dict[str, Name] = {}
    for signer in signers:
        if filer.is_own(signer["name"] or signer["short"], signer["about"]):
            continue
        if not signer["name"]:  # "Smith, Jones & Company, LLC and the Company": a name that starts with "Smith"
            return ()
        # "Opco LLC (together with the Company, the "Borrowers")" signs on the company's side.
        if not re.search(r"(?i:borrower|guarantor|issuer)|Company", signer["about"]):
            names.setdefault(signer["name"], _name(text, signer))
    return tuple(names.values())


def _company_signed(text: str, start: int, verb: int, filer: _Filer) -> bool:
    """The words in front of "entered into" name the company, and nobody else as the one who signed."""
    before = text[start:verb]
    if not filer.is_named_in(before) or _SOMEBODY_ELSE.search(re.sub(_BRACKET, "", before)):
        return False
    signer = _LAST_SIGNER.search(text, start, verb)
    # "the Company, through its subsidiary, Opco LLC,"
    return not signer or filer.is_own(signer["name"] or signer["short"], signer["about"]) or bool(
        re.search(r"\bsubsidiary,?\s$", text[start:signer.start()]))


# --- What is known about the contract -------------------------------------------------

def _date(month: str | None, day: str | None, year: str) -> date | None:
    """A month or a year without a day stands for its end."""
    try:
        return date(int(year), _MONTHS.index(month) + 1 if month else 12, int(day or 28))
    except ValueError:  # "June 31, 2026"
        return None


def _first_date(text: str) -> date | None:
    found = re.search(_DATE, text)
    return _date(*found.group().replace(",", " ").split()) if found else None


def _report_date(text: str) -> date | None:
    """The day of the event, from the cover page. It stands behind "Date of Report", or on the line in front of it."""
    if not (label := _DATE_OF_REPORT.search(text)):
        return None
    return _first_date(text[label.end():label.end() + 150]) or _first_date(text[max(0, label.start() - 60):label.start()])


def _status(contract: str, sentence: str, before: str, behind: str, reported: date | None) -> str:
    """before: the words in front of "entered into". behind: the words behind the contract's name."""
    changed = _CHANGE.search(contract)
    signed_on = None
    if on_a_date := list(_ON_A_DATE.finditer(before)):
        signed_on = _date(*on_a_date[-1].group("month", "day", "year"))
    elif not changed:  # the date behind an amendment can be the one of the first contract
        signed_on = _first_date(behind)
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
        if _PER_SHARE_BEHIND.match(text, amount.end()) or _PER_SHARE_IN_FRONT.search(in_front):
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
    before: str          # the words that can say when: in front of "entered into", and behind the name
    behind: str


def _by_verb(text: str, start: int, end: int, filer: _Filer) -> Iterator[_Contract]:
    """Contracts that the company "entered into", "signed" or "executed"."""
    for signed in _ENTERED_INTO.finditer(text, start, end):
        contract = _CONTRACT.match(signed["words"])
        if not contract:
            continue
        joint = _joint_signers(text, start, signed.start(), filer)
        if joint is None and not _company_signed(text, start, signed.start(), filer):
            continue
        names: tuple[Name, ...] = ()
        if not signed["link"]:
            names = joint or ()
        elif _SHORT_NAME_OR_DATE.fullmatch(signed["words"], contract.end()):
            names = _parties(text, signed.end(), end, filer)
        first = signed.start("words")
        yield _Contract(signed.start(), first, first + contract.end(), names, text[start:signed.start()],
                        signed["words"][contract.end():])


def _by_date(text: str, start: int, end: int, filer: _Filer, reported: date | None) -> Iterator[_Contract]:
    """Contracts between the company and somebody that are dated in the week of the report."""
    for dated in _DATED_CONTRACT.finditer(text, start, end):
        signed_on = _first_date(dated["date"])
        this_week = reported and signed_on and abs((reported - signed_on).days) <= NEWS_FOR_DAYS
        if this_week and _is_party(text, dated.end(), end, filer):
            yield _Contract(dated.start(), dated.start(), dated.end("words"), _parties(text, dated.end(), end, filer),
                            "", dated["date"])


def find_signings(text: str, company: str = "") -> tuple[Signing, ...]:
    """Every contract that Item 1.01 says the company signed, in text order.

    company is who filed. Without it, the name comes from the cover page. If there is no cover page either,
    a subsidiary can look like the other side."""
    filer, reported = _filer(text, company), _report_date(text)
    in_filing = {t.tag for t in find_tags(text)}
    item_start, item_end = _item_101(text)
    signings: list[tuple[int, Signing]] = []
    titles = set()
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
                title, _tags(text, c.start, c.end, item_end, in_filing), _status(title, sentence, c.before, c.behind, reported),
                c.names, (), sentence, start, end)))
    return _with_amounts(text, signings, item_end)
