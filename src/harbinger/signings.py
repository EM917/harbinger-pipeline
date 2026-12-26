"""
Who signed: the other side of each contract that the filing says was signed.

    find_signings(text, company) -> tuple[Signing, ...]

A wrong name is worse than none. So a name counts only if one sentence gives three proofs:

    1. the signature     "the Company entered into"       not "certain stockholders entered into"
    2. the contract      "a Supply Agreement (...) with"  not "under its agreement with"
    3. a company name    "Sample Wafers, Inc."            it has to end in a legal form

The rules read only plain lists of parties, such as "the Company, Sample Wafers, Inc. and Beta Corp.". They do not
try to understand a hard sentence. At the first words that do not fit such a list they stop, and the names behind
them are missing. A contract without a readable name is still in the result, with an empty list of names.

Every name is copied from the filing, text[name.start:name.end] == name.text, and found by fixed patterns only.
"""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Iterator
from dataclasses import dataclass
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
    status: str                  # signed, changed, letter_of_intent or earlier (the sentence tells an old story)
    names: tuple[Name, ...]      # empty: no name found. If there are several parties, some can be missing
    amounts: tuple[Amount, ...]  # only for a business contract, from the text about it. Nobody added them up
    sentence: str
    start: int                   # position of the sentence
    end: int

    @property
    def is_business(self) -> bool:
        """Is it a supply, licence, customer contract or the like, and no loan or share sale?"""
        return any(tag in COMMERCIAL_TAGS for tag in self.tags)


# --- 1. Where to look: the sentences under Item 1.01 --------------------------------

# A full stop behind a short word with a capital letter, such as "Inc.", "Ltd.", "No." or "J.", does not end a sentence,
# unless a word such as "The" follows. A line can end in the middle of a sentence: (the "Company") on three lines.
_SENTENCE_END = re.compile(
    "(?<=[.:;])\\n|(?<!\u201c)\\n(?![a-z\u201d,;)])"
    r"|(?<!\b\w)(?<!\b[A-Z][a-z])(?<!\b[A-Z][a-z]{2})(?<!\b[A-Z][a-z]{3})\.[\"\u201d]?\s+(?=[A-Z\"\u201c])"
    r"|\.\s+(?=(?:The|On|In|Under|Pursuant|As|This)\s)")
MAX_SENTENCE = 4000  # characters. Longer is no sentence, but a table or a list without full stops


def _items_101(text: str) -> list[tuple[int, int]]:
    """Where the text under each heading "Item 1.01" starts and ends. Other items repeat the contract or tell about
    others. There can be two parts: a table of contents names the item too."""
    headings = [*ITEM_HEADING.finditer(text)]
    ends = [*(heading.start() for heading in headings[1:]), len(text)]
    parts = [(heading.end(), end) for heading, end in zip(headings, ends) if "1.01" in heading.group()]
    return parts or [(0, len(text))]


def _sentences(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    """Where each sentence starts and ends, without the spaces around it."""
    for behind in [*(stop.end() for stop in _SENTENCE_END.finditer(text, start, end)), end]:
        sentence = text[start:behind].strip()
        if 0 < len(sentence) <= MAX_SENTENCE:
            first = text.index(sentence, start)
            yield first, first + len(sentence)
        start = behind


# --- 2. A list of parties: "the Company, A, a Delaware corporation, and B" -----------
#
# *+, ++ and ?+ match like *, + and ?, but never give anything back to make the rest fit. Without them, "with Sample, Inc.
# shareholders" would give the name "Sample, Inc": the pattern would drop the full stop until the words behind it fit.

_LEGAL_FORM = (
    r"(?:(?:Inc|INC|Corp|CORP|Co|CO|Ltd|LTD|L\.L\.C|L\.P|N\.A|S\.A|N\.V|B\.V|S\.p\.A|S\.r\.l|S\.R\.O|K\.K|Pte|Pty|Sdn|Bhd)"
    r"(?![\w&])\.?+|(?:Incorporated|Corporation|CORPORATION|Company|LLC|LLP|LP|PLC|plc|ICAV|Limited Partnership|Limited|"
    r"LIMITED|National Association|AG|GmbH|KG|SE|SA|SAS|ASA|A/S|ApS|Oyj?|O\u00dc)(?![\w&]))")
# "Sample", "eSample", "(USA)", but not "Japan-based": that word would become a part of the name.
_WORD = r"(?:[a-z]{0,3}[A-Z0-9\u00c0-\u00de](?:[\w&'\u2019./]|-(?![a-z]))*+|\([A-Z]\w*\))"
_BRACKET = r"\([^()]*\)"
_AND = r"(?:\s*,\s*(?:and\s)?|\s(?:and|&)\s)"

# A party is one of three things. A name: words with a capital letter up to the legal form, "Sample & Co. LLC",
# "Bank of Sample, N.A.", also "Sample Corp. II" and "Sample AG, Stamford Branch". "And" does not join its words.
_NAME = (
    rf"(?!The Company\b){_WORD}(?:\s(?:(?:&|of|of the)\s)?{_WORD}){{0,8}}?,?\s(?:&\s)?{_LEGAL_FORM}"
    rf"(?:,?\s(?:&\s)?{_LEGAL_FORM})*+(?:\s[IVX]+\b|,\s[A-Z]\w+\sBranch\b)?+")
# A short name: "the Company", "we", "Sample". Nobody can tell where a longer one ends: "Smith, Jones & Company, LLC".
_SHORT = rf"(?:(?:[Tt]he\s)?{_WORD}(?:\s{_WORD}){{0,8}}|[Tt]he\sparties\b|[Ww]e\b|us\b)"
# A group: "the lenders party thereto", "its wholly owned subsidiary", "through its subsidiary".
_GROUP = r"(?:(?:through\s)?(?:[Tt]he|[Cc]ertain|[Ii]ts|[Oo]ur|other)\s)"
# Up to the next party. The comma in "a subsidiary of Sample, Inc." belongs to the name.
_UP_TO_NEXT = rf"(?:[^,;()]|,\s{_LEGAL_FORM})*?(?!,\s{_LEGAL_FORM})(?=[,;()]|\spursuant\b|{_AND}(?:{_WORD}|{_GROUP})|$)"
_LIST_NUMBER = r"\((?:[ivx]+|[a-z]|\d)\)"
# What the filing says about a party: ', a Delaware corporation and a subsidiary of X ("Sample"), as agent'.
_ABOUT = (
    rf"(?:(?:,(?!\s*{_LIST_NUMBER}))?\s*{_BRACKET}|"  # not ", (ii) a License Agreement"
    r",?\s(?:and\s)?(?:an?|the(?!\s(?:Company|Registrant)\b)|each|as|solely|its|our|"
    rf"wholly[\s-]owned|direct|indirect|organized|incorporated)\s{_UP_TO_NEXT})*+")
# Behind it only these small words can follow. Any other word, such as "agreed", "shareholders" or "'s", says that the
# sentence tells something else about the name: "with A, and B agreed to help", "with Sample Inc. shareholders". A dash
# and a word with a capital letter are not clear either: "Sample Fund, L.P. - Series 5", "Sample Corp Trust".
_SMALL = r"(?:(?:and|along|dated|effective|for|in|is|on|pursuant|to|under|whereby|which|with|[a-z]+ing)\b)"
_IT_ENDS = rf"(?!['\u2019\w]|(?<!\))\.\.|\s?[-\u2010-\u2015]|\s[A-Z0-9]|,?\s(?!{_SMALL}|{_GROUP})[a-z])"
_PARTY = re.compile(
    rf"\s*(?:(?P<name>{_NAME})|(?P<short>{_SHORT})|(?P<group>{_GROUP}{_UP_TO_NEXT}))(?P<about>{_ABOUT}){_IT_ENDS}")
_SEPARATOR = re.compile(_AND)
_DOES_SOMETHING = re.compile(rf"(?:{_NAME}|{_SHORT})\s(?:(?:also|each|\w+ly)\s)?(?:[a-z]+ed|sent|are|have|will)\b")


def _parties(text: str, start: int, end: int) -> tuple[list[re.Match[str]], int]:
    """The parties of a list, and where the list ends."""
    parties = []
    while party := _PARTY.match(text, start, end):
        parties.append(party)
        start = party.end()
        if not (separator := _SEPARATOR.match(text, start, end)):
            break
        start = separator.end()
    # "With A, and B and C agreed": B belongs to the next sentence too.
    if len(parties) > 1 and _DOES_SOMETHING.match(text, start, end):
        while len(parties) > 1 and "," not in text[parties[-1].end():start]:
            start = parties.pop().start()
    return parties, start


# --- 3. The company's own side: never the other side --------------------------------

_QUOTED = re.compile("[\"\u201c]\\s?([^\"\u201c\u201d]+?),?\\s?[\"\u201d]")  # the short name in (the "Company")
_SUBSIDIARY = re.compile(  # "our wholly owned subsidiary", "a subsidiary of X", "a company wholly owned by X"
    r"\b(?:[Oo]ur|[Tt]he\s(?:Company|Registrant)['\u2019]s)\s[^,;()]*\bsubsidiar"
    r"|\b(?:subsidiar(?:y|ies)|affiliate|owned)\s(?:of|by)\s(?P<parent>[^,;()\n]+?)(?=\.\s|\.?$|[,;()\n])")
# Names that are often on the company's side. They are left out, but they do not prove that the company signed.
_MAYBE_OWN = re.compile(
    r"(?i)\bmerger\s?(?:sub|co)\b|\bacquisition\ssub\b|\boperating\spartnership\b|\b(?:borrower|guarantor)s?\b|"
    r"\bsubsidiary\b(?!\sof\b)|\b(?:subsidiar(?:y|ies)|affiliate|owned)\s(?:of|by)\sour\b")
_SEVERAL = re.compile(r"\b(?:each|borrowers|guarantors|subsidiaries)\b")
# 'Opco LLC ("Opco"), a subsidiary of X', 'Opco LLC ("Opco") is a subsidiary of X' and "Opco is a subsidiary of X", in any
# sentence. Not "Sample, Inc. is a customer of our subsidiary".
_IS_A_SUBSIDIARY = (
    rf"(?:\s*{_BRACKET})?\s(?:is|was)\s(?:(?!(?:by|for|of|to|with)\s)[\w-]+,?\s){{1,6}}?"
    rf"(?:subsidiar(?:y|ies)|affiliate|owned(?=\sby))\b(?:\s(?:of|by)\s{_UP_TO_NEXT})?")
_DESCRIBED = re.compile(rf"\b(?P<name>{_NAME}|{_SHORT}(?=\s(?:is|was)\s))(?P<about>{_IS_A_SUBSIDIARY}|{_ABOUT})")
# "Opco and certain other subsidiaries of the Company"
_OTHER_SUBSIDIARIES = r"\bother\s(?:[\w-]+\s){0,3}subsidiaries\sof\sthe\s(?:Company|Registrant)\b(?!['\u2019]s)"
_AMONG_SUBSIDIARIES = re.compile(
    rf"\b(?P<name>{_NAME}|{_SHORT})(?:\s*{_BRACKET})?\sand\s(?:(?:certain|some|all)\s(?:of\s)?)?(?:the\s)?{_OTHER_SUBSIDIARIES}")
_ROLE = re.compile(
    r"(?i)\b(?:(?:(?:administrative|collateral|sales|placement|warrant|transfer|depository)\s)+(?:agent|bank)|agents?|lenders?|"
    r"trustee|underwriters?|investors?|(?:note)?holders?|purchasers?|buyers?|sellers?|landlord|customer|supplier|manufacturer|"
    r"distributor|licensor|licensee)\b")


def _brand(company: str) -> str:
    """How the names of a company and its subsidiaries start: "axt" for AXT INC, "t stamp" for T Stamp Inc."""
    words = re.findall(r"\w+", re.sub(r"[.'\u2019]", "", company.casefold()).removeprefix("the "))
    return " ".join(words[:1] if words and len(words[0]) > 2 else words[:2])


def _plain(name: str) -> str:
    """The name without "the", without the full stop at its end, and on one line."""
    return re.sub("^[Tt]he ", "", " ".join(name.split()).strip(" ."))


class _Filer:
    """The company that filed, with its subsidiaries. If one of them signed, the company did."""

    def __init__(self, text: str, company: str) -> None:
        self.brand = _brand(company)
        self.names = {"Company", "Registrant", "parties", "we", "We", "us"}
        self.maybe: set[str] = set()  # left out, but no proof that the company signed
        for start, end in _sentences(text, 0, len(text)):
            for party in _DESCRIBED.finditer(text, start, end):
                if self.owns(party):
                    self.names.update(map(_plain, (party["name"], *_QUOTED.findall(party["about"]))))
            if re.search(_OTHER_SUBSIDIARIES, text[start:end]):  # first the quick question
                self.maybe.update(_plain(party["name"]) for party in _AMONG_SUBSIDIARIES.finditer(text, start, end))

    def _knows(self, name: str) -> bool:
        return _plain(name) in self.names or bool(self.brand) and _brand(name) == self.brand

    def may_own(self, party: re.Match[str]) -> bool:
        called = [party.group().removesuffix(party["about"]), *_QUOTED.findall(party["about"])]
        return bool(_MAYBE_OWN.search(party.group())) or not self.maybe.isdisjoint(map(_plain, called))

    def owns(self, party: re.Match[str]) -> bool:
        words, about = party.group(), party["about"]
        if any(map(self._knows, [words.removesuffix(about), *_QUOTED.findall(about)])):
            return True
        subsidiary = _SUBSIDIARY.search(words)
        return bool(subsidiary) and (not subsidiary["parent"] or self._knows(subsidiary["parent"]))


def _ends_in_words(party: re.Match[str]) -> bool:
    """Not in its name, in a bracket or in "party thereto"."""
    return bool(party["group"] or party["about"]) and not re.search(r"(?:\)|\bthere(?:to|in))$", party.group())


def _other_side(text: str, parties: list[re.Match[str]], filer: _Filer) -> tuple[Name, ...]:
    """The names of the parties that are not on the company's side, up to the first one that is not clear."""
    names: dict[str, Name] = {}
    for before, party in zip([None, *parties], parties):
        name, about = party["name"], party["about"]
        if filer.owns(party) or name and filer.may_own(party):
            if _SEVERAL.search(about):  # "A LLC and B LLC, each a subsidiary of the Company"
                names.clear()
        elif party["short"]:
            break
        elif name:
            # Behind words, a name can belong to them: "its lender, A Bank, N.A.", "a joint venture of A LLC and B LLC".
            if before and _ends_in_words(before) and text[before.end():party.start()].split() != [",", "and"]:
                break
            role = _ROLE.search(about)
            names.setdefault(name, Name(name, party.start("name"), party.end("name"), role and role.group()))
    return tuple(names.values())


# --- 4. The signature and the contract -----------------------------------------------

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
           "December")
_DATE = rf"(?:{'|'.join(_MONTHS)})\s\d{{1,2}},\s?\d{{4}}"
_DATED = rf",?\s(?:each\s)?(?:dated|effective)(?:\sas)?(?:\sof)?\s{_DATE}"
_LINK = r"(?:(?:by and )?(?P<link>between|among|with)\b)"
_AMENDMENT_TO = rf"(?i:amendment)(?:\sNo\.\s?\d+)?(?:,?\s*{_BRACKET})?\sto\b"
# A new thought starts here: in "a Supply Agreement under the licence with X" nobody says that X signed the Supply
# Agreement. The same goes for "to", but not in 'Amendment No. 1 (the "Amendment") to the Supply Agreement'.
_NEW_THOUGHT = (
    r"\b(?:between|among|with|which|that(?!\scertain)|under|for|by|to|in|its|their|our|and(?=,)|and\s(?!restated)[a-z]+ed|"
    r"[a-z]+ing\s(?:an?|the|that|certain)|entered\sinto|(?:signed|executed)\s(?:an?|the|its|our))\b")
_CONTRACT_WORD = (
    r"(?i:\b(?:agreement|contract|amendment|lease|licen[cs]e|facility|note|letter of intent|memorandum of understanding|"
    r"term sheet|statement of work|purchase order|plan of (?:merger|reorganization)(?: and reorganization)?)s?)(?:\sNo\.\s?\d+)?")
# "signed on June 1" and "entered into by the parties" name no contract. "Amended its Supply Agreement" is a signature too.
# So is "extended the term of its Supply Agreement".
_AMENDED = (
    r"(?:amended(?:\sand\s(?:restated|extended))?|renewed|extended|adopted)\s(?:its|our|the)\s"
    rf"(?:(?:(?!{_CONTRACT_WORD})[a-z-]+\s){{1,4}}of\s(?:its|our|the)\s)?")
_SIGNED = re.compile(
    r"\b(?:(?:has|have|had|each|also|\w+ly)\s)*"
    rf"(?:(?:entered into|signed|executed)\s(?!(?:and|as|at|by|in|of|on|or)\s)|(?P<change>{_AMENDED}))"
    rf"(?P<words>(?:{_AMENDMENT_TO}|{_BRACKET}|(?!{_NEW_THOUGHT})[^()])++){_LINK}?")
_CONTRACT = re.compile(rf"(?:{_BRACKET}|[^()])*{_CONTRACT_WORD}")  # the words up to the last contract word
_BRACKET_OR_DATE = re.compile(rf"(?:,?\s*{_BRACKET}|{_DATED})*[\s,]*")  # nothing else between the contract and "with"
_DAY_AHEAD = re.compile(rf"{_DATE},?\s")
# "An agreement (the “Supply Agreement”)": the name is in the bracket.
_NO_NAME = re.compile(r"(?i)(?:(?:definitive|written|new)\s)?agreement")
_NAME_BEHIND = re.compile("\\s*\\((?:the|this)\\s[\"\u201c](?P<words>[^\"\u201c\u201d()]+?\\sAgreement),?[\"\u201d]")
# "An agreement (the “Services Agreement”) to serve as Chief Financial Officer": such a name says less than the sentence.
_SHARES_OR_A_JOB = re.compile(r"(?i)\b(?:shares|(?:common|preferred) stock|sales agents?|serve as|officer|director)\b")
_ARTICLE = re.compile(rf"(?i)^(?:{_LIST_NUMBER}\s)?(?:(?:an?|the|that|those)\s(?:certain\s)?)?")
# "The information about the Supply Agreement, dated June 1, 2026, between the Company and X": no word says "signed".
_DATED_CONTRACT = re.compile(
    r"\b(?P<words>(?:[A-Z][\w&'\u2019-]*,?\s(?:(?:and|of|to|for|&)\s)?){1,12}?Agreement)"
    rf"(?:\s*{_BRACKET})?(?P<date>{_DATED})(?:\s*{_BRACKET})?,?\s{_LINK}")
# "Amended the Supply Agreement with Sample, Inc. in 2019 and 2021", right behind the contract or its parties.
_DAY_BEHIND = re.compile(rf"\s(?:in|on)\s(?:(?:,\s|\s?and\s)*(?:(?:{'|'.join(_MONTHS)})\s)?(?:\d{{1,2}},\s?)?(?:19|20)\d\d\b)+")
NEWS_FOR_DAYS = 7  # a company has four business days to report a contract


class _Contract(NamedTuple):
    """A contract in a sentence, before anything else is known about it."""
    title: str
    start: int
    end: int
    names: tuple[Name, ...]
    before: str   # the words in front of it, which can say when it was signed
    changed: bool = False  # "amended its Supply Agreement"


def _signers(text: str, start: int, verb: int) -> list[re.Match[str]]:
    """The list of parties that ends at the verb. It starts with the sentence, behind its last date or behind a comma.
    Empty if no list does, as in "The Company learned that Sample, Inc. entered into"."""
    start = max([start, *(day.end() for day in _DAY_AHEAD.finditer(text, start, verb))])
    while True:
        parties, stop = _parties(text, start, verb)
        if parties and not text[stop:verb].strip().strip(","):
            return parties
        if (comma := text.find(", ", stop, verb)) == -1:
            return []
        start = comma + 2


def _by_verb(text: str, start: int, end: int, filer: _Filer) -> Iterator[_Contract]:
    """Contracts that the company "entered into", "signed" or "executed", or that it changed: "amended its Supply Agreement"."""
    for signed in _SIGNED.finditer(text, start, end):
        signers = _signers(text, start, signed.start())
        contract = _CONTRACT.match(signed["words"])
        if not contract or not any(map(filer.owns, signers)):
            continue
        names: tuple[Name, ...] = ()
        stop = signed.start("words") + contract.end()
        if not signed["link"]:  # "the Company and Sample, Inc. entered into a Supply Agreement"
            if text[start:signers[-1].start()].rstrip().endswith(("and", "&")):
                names = _other_side(text, signers, filer)
        elif _BRACKET_OR_DATE.fullmatch(signed["words"], contract.end()):
            parties, stop = _parties(text, signed.end(), end)
            # In "an Assignment of the License Agreement between A and B", A and B signed the old contract.
            if signed["link"] == "with" or any(map(filer.owns, parties)):
                names = _other_side(text, parties, filer)
        first = signed.start("words")
        title, title_starts, title_ends = _ARTICLE.sub("", contract.group()), first, first + contract.end()
        behind = _NO_NAME.fullmatch(title) and _NAME_BEHIND.match(text, title_ends, end)
        if behind and not _SHARES_OR_A_JOB.search(text, first, end):
            title, title_starts, title_ends = behind["words"], behind.start("words"), behind.end("words")
        day = _DAY_BEHIND.match(text, stop, end)
        yield _Contract(title, title_starts, title_ends, names, (day.group() + " " if day else "") + text[start:first],
                        changed=bool(signed["change"]))


def _by_date(text: str, start: int, end: int, filer: _Filer, reported: date | None) -> Iterator[_Contract]:
    """Contracts between the company and somebody that are dated in the week of the report."""
    for dated in _DATED_CONTRACT.finditer(text, start, end):
        for signed_on in _dates(dated["date"]):
            parties, _ = _parties(text, dated.end(), end)
            if reported and abs((reported - signed_on).days) <= NEWS_FOR_DAYS and any(map(filer.owns, parties)):
                yield _Contract(_ARTICLE.sub("", dated["words"]), dated.start(), dated.end("words"),
                                _other_side(text, parties, filer), "")


# --- 5. New or old --------------------------------------------------------------------

_REPORTED = re.compile(rf"(?i:date of (?:report|earliest event))[\s\S]{{0,150}}?(?P<date>{_DATE})")
_DAY_OR_YEAR = re.compile(rf"(?:({'|'.join(_MONTHS)})\s(?:(\d{{1,2}}),\s?)?)?\b((?:19|20)\d\d)\b")
_TOLD_BEFORE = re.compile(
    r"(?i)\bas (?:previously|further|disclosed|reported|announced)\b|"
    r"\b(?:had|previously)\s(?:(?:also|\w+ly)\s)?(?:entered|signed|executed|amended|renewed|extended|adopted)\b")
OLD_AFTER_DAYS = 60
_INTENT = re.compile(r"(?i)\bletters? of intent\b|\bmemorandum of understanding\b|\bterm sheet\b|\bnon-?binding\b")
_CHANGE = re.compile(r"(?i)\b(?:amendments?|amended|amending|restated|renewals?|renewed|extensions?|extended)\b")


def _dates(text: str) -> list[date]:
    """Every day in the text. A month or a year without a day, as in "In March 2019", stands for its last day."""
    found = []
    for month, day, year in _DAY_OR_YEAR.findall(text):
        number = _MONTHS.index(month) + 1 if month else 12
        try:
            found.append(date(int(year), number, int(day or monthrange(int(year), number)[1])))
        except ValueError:  # "June 31, 2026"
            pass
    return found


def _status(contract: _Contract, reported: date | None) -> str:
    # Of two dates, the later one: "On June 1, 2026, to end the case that started on March 3, 2024, the Company".
    signed_on = max(_dates(contract.before), default=None)
    told_before = bool(_TOLD_BEFORE.search(contract.before))
    limit = NEWS_FOR_DAYS if told_before else OLD_AFTER_DAYS
    if (reported - signed_on).days > limit if reported and signed_on else told_before:
        return EARLIER
    if _INTENT.search(contract.title):
        return LETTER_OF_INTENT
    return CHANGED if contract.changed or _CHANGE.search(contract.title) else SIGNED


# --- 6. What it is, and how much ------------------------------------------------------

SIGNS_BEHIND = 500  # characters. The rule engine looks up to 400 behind a name such as "Subscription Agreement"
_SIZE = r"[\s-]?(?:(?i:thousand|million|billion|trillion)|bn|mm?|[MB])\b"
# With its currency, and with thousands or a word such as "million". So "$12 per wafer" and "$0.001 par value" are none.
# The letters that touch "$" belong to it: without them "NZ$5 million" would look like US dollars.
_AMOUNT = re.compile(
    r"(?:(?<![A-Za-z])(?:US\s|[A-Z]{0,3})\$|[\u20ac\u00a3\u00a5\u20a9]|\b(?:USD|EUR|GBP|CHF|JPY|KRW|RMB|CNY|CAD|AUD))\s?"
    rf"(?:\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?(?:{_SIZE})?|\d+(?:\.\d+)?{_SIZE})")
MAX_AMOUNTS = 3


def _tags(text: str, contract: _Contract, item_end: int, in_filing: set[str]) -> tuple[str, ...]:
    """The tags of the contract's name that the whole filing has too. The filing knows better what a short name stands
    for: "the Distribution Agreement" can be an Equity Distribution Agreement."""
    # Not into the next item: find_tags leaves out a loan or a lease that stands in front of the first heading.
    found = find_tags(text[contract.start:min(contract.end + SIGNS_BEHIND, item_end)])
    return tuple(t.tag for t in found if t.start < contract.end - contract.start and t.tag in in_filing)


def _amounts(text: str, start: int, end: int) -> tuple[Amount, ...]:
    """The first money amounts in this part of the text, each one once."""
    found: dict[str, Amount] = {}
    for amount in _AMOUNT.finditer(text, start, end):
        found.setdefault(amount.group(), Amount(amount.group(), amount.start(), amount.end()))
    return tuple(found.values())[:MAX_AMOUNTS]


def find_signings(text: str, company: str = "") -> tuple[Signing, ...]:
    """Every contract that Item 1.01 says the company signed, in text order. company is who filed. Without it, a
    subsidiary can look like the other side."""
    filer = _Filer(text, company)
    label = _REPORTED.search(text)
    reported = max(_dates(label["date"]), default=None) if label else None
    in_filing = {t.tag for t in find_tags(text)}
    result: list[Signing] = []
    titles: set[str] = set()
    for item_start, item_end in _items_101(text):
        contracts: list[tuple[_Contract, int, int]] = []
        for start, end in _sentences(text, item_start, item_end):
            # "The description of the Supply Agreement, dated ..." often repeats a contract.
            # "The parties extended the term of the Supply Agreement" tells more about the amendment in front of it.
            found = [c for c in _by_verb(text, start, end, filer) if c.names or not c.changed
                     or not any(title.endswith(c.title) for title in titles)] or [
                c for c in _by_date(text, start, end, filer, reported) if c.title not in titles]
            contracts += [(c, start, end) for c in found]
            titles.update(c.title for c in found)
        # The text about a contract goes up to the next one.
        stops = [*(c.start for c, _, _ in contracts[1:]), item_end]
        for (c, start, end), stop in zip(contracts, stops):
            tags = _tags(text, c, item_end, in_filing)
            amounts = _amounts(text, c.start, stop) if any(tag in COMMERCIAL_TAGS for tag in tags) else ()
            result.append(Signing(c.title, tags, _status(c, reported), c.names, amounts, text[start:end],
                                  start, end))
    return tuple(result)
