"""
The page of the harbinger week command: who signed what, in one HTML file.

    page(result, made) -> str

First a short list, to see the names at a glance. Then a card for each filing with the sentence
that proves it. Then the filings that the rules are not sure about, and the noise.

The file has no scripts and loads nothing, so it also opens on a phone without a network. All
words from the filings are escaped, and the page tells the browser to load nothing: a filing
cannot put a picture or a script on it.
"""

from __future__ import annotations

from datetime import date, timedelta
from html import escape
from pathlib import Path

from harbinger.piles import (
    NOISE, STATUS_WORDS, UNSURE, WORTH_READING, contract_name, counts, main_signings, new_unknown, other_names, quote)
from harbinger.records import Agreement, SearchResult
from harbinger.signings import SIGNED, Signing

# Every page starts like this. It tells our pages from other files.
START = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="generator" content="harbinger week">
"""
NOT_OVER = "These days are not over yet, so filings can still be added."
# These characters turn the direction of the text behind them around: "$5 million" can look like "noillim 5$".
DIRECTION_MARKS = dict.fromkeys([*range(0x202a, 0x202f), *range(0x2066, 0x206a)])

STYLE = """
:root { color-scheme: light dark;
  --paper: #fbfcfa; --ink: #1c2321; --soft: #5b6561; --line: #d5dbd7; --mark: #d3ecd6; --link: #14603c; }
@media (prefers-color-scheme: dark) { :root {
  --paper: #151917; --ink: #e6ebe7; --soft: #a0aba6; --line: #36403b; --mark: #22502f; --link: #86d3a6; } }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 64rem; padding: 1.5rem 1.1rem 4rem; background: var(--paper); color: var(--ink);
  font: 1rem/1.45 system-ui, sans-serif; overflow-wrap: anywhere; }
h1 { font-size: 1.7rem; line-height: 1.15; margin: 0 0 .5rem; text-wrap: balance; }
h2 { font-size: 1.3rem; margin: 2.5rem 0 .2rem; padding-top: .7rem; border-top: 3px solid var(--ink); }
h3 { font-size: 1.1rem; margin: 2.5rem 0 .6rem; }
h4 { font-size: 1.1rem; line-height: 1.3; margin: 0; }
p { margin: .2rem 0; }
a { color: var(--link); }
mark { background: var(--mark); color: inherit; border-radius: .15em; }
ul { list-style: none; margin: .6rem 0 0; padding: 0; }
li { padding: .55rem 0; border-top: 1px solid var(--line); }
article { padding: 1.1rem 0; border-top: 1px solid var(--line); }
blockquote { align-self: start; margin: .5rem 0 0; padding-left: .8rem; border-left: 2px solid var(--line);
  font: .95rem/1.5 ui-serif, Georgia, serif; }
summary { cursor: pointer; padding: .6rem 0; }
footer { margin-top: 2.5rem; padding-top: .7rem; border-top: 3px solid var(--ink); }
.soft { color: var(--soft); font-size: .9rem; }
.glance a { font-weight: 600; }
.glance .soft { display: block; }
.unnamed { color: var(--soft); }
.signing { margin-bottom: .8rem; }
.amount { color: var(--ink); }
@media (min-width: 48rem) {
  h1 { font-size: 2.2rem; }
  li, .signing { display: grid; grid-template-columns: 5fr 6fr; gap: 0 2rem; }
  .glance li { grid-template-columns: 3fr 4fr 4fr; align-items: baseline; }
  blockquote { margin: .2rem 0 0; } }
"""


def last_full_week(today: date) -> tuple[date, date]:
    """Monday and Friday of the last week whose Friday is over."""
    friday = today - timedelta(days=(today.weekday() - 4) % 7 or 7)
    return friday - timedelta(days=4), friday


def is_weekly_page(path: Path) -> bool:
    """Whether this file is a page that this module made."""
    with path.open(encoding="utf-8", errors="replace") as file:
        return file.read(len(START)) == START


def _day(day: str) -> str:
    """The day in words, like 5 August 2026."""
    d = date.fromisoformat(day)
    return f"{d.day} {d:%B %Y}"


def _about(record: Agreement) -> str:
    """The ticker and the date of a filing."""
    parts = [record.ticker, f"filed {_day(record.filed_date)}", "an amended filing" if record.form.endswith("/A") else None]
    return escape(" \u00b7 ".join(part for part in parts if part))


def _what(signing: Signing) -> str:
    """The contract. One that is not simply signed says so: "Supply Agreement (changed or renewed)"."""
    note = "" if signing.status == SIGNED else f" ({STATUS_WORDS[signing.status].lower()})"
    return escape(contract_name(signing.contract) + note)


def _with_whom(signing: Signing) -> str:
    names = ", ".join(f"<b>{escape(name.text)}</b>" for name in signing.names)
    return f"with {names}" if names else '<span class="unnamed">other side: no name found</span>'


def _glance(record: Agreement) -> str:
    """One line for each new contract: who, with whom, what. The company's name leads to the card."""
    return "".join(f'<li><a href="#{escape(record.accession)}">{escape(record.company)}</a> '
                   f'<span>{_with_whom(signing)}</span> <span class="soft">{_what(signing)}</span></li>'
                   for signing in main_signings(record))


def _sentence(signing: Signing) -> str:
    """The sentence of the filing with the names marked."""
    text = quote(signing)
    html, done = "", 0
    for name in signing.names:
        start, end = name.start - signing.start, name.end - signing.start
        if text[start:end] == name.text:  # a name behind the cut is not there
            html += f"{escape(text[done:start])}<mark>{escape(name.text)}</mark>"
            done = end
    return html + escape(text[done:])


def _signing(signing: Signing) -> str:
    """One contract on a card, and next to it the sentence that proves it."""
    amounts = ", ".join(f'<span class="amount">{escape(amount.text)}</span>' for amount in signing.amounts)
    return f"""<div class="signing"><div>
<p>{_with_whom(signing)}</p>
<p>{_what(signing)}</p>
{f'<p class="soft">First money amounts in the text about this contract: {amounts}</p>' if amounts else ""}
</div><blockquote>{_sentence(signing)}</blockquote></div>"""


def _card(record: Agreement) -> str:
    """A filing that is worth reading."""
    others = other_names(record)
    return f"""<article id="{escape(record.accession)}">
<h4>{escape(record.company)}</h4>
{"".join(map(_signing, main_signings(record)))}
{f'<p class="soft">Also in this filing: {escape(others)}</p>' if others else ""}
<p class="soft">{_about(record)} \u00b7 <a href="{escape(record.url)}" rel="noreferrer">Open the SEC filing</a></p>
</article>"""


def _line(record: Agreement) -> str:
    """Any other filing: who, when, and why it stands here."""
    others = other_names(record) if record.pile == UNSURE else ""  # for noise, the reason says enough
    also = f'<p class="soft">Also in this filing: {escape(others)}</p>' if others else ""
    return (f'<li><div><a href="{escape(record.url)}" rel="noreferrer">{escape(record.company)}</a> '
            f'<span class="soft">{_about(record)}</span></div><div>{escape(record.why)}{also}</div></li>')


def _noise(records: list[Agreement]) -> str:
    """The folded list. Its first words say if a contract with an unknown name can be in it."""
    unknown = sum(bool(new_unknown(record.signings)) for record in records)
    hint = f" In {unknown} of these filings the company also signed a contract whose name the rules do not know." if unknown else ""
    return (f"<details><summary>Loans, share sales, mergers and the like.{hint}</summary>"
            f'<ul>{"".join(map(_line, records))}</ul></details>')


def page(result: SearchResult, made: date) -> str:
    """The whole page. The order inside a pile is that of the result. made: the day on which it is made."""
    worth_reading, unsure, noise = (
        [record for record in result.agreements if record.pile == pile] for pile in (WORTH_READING, UNSURE, NOISE))
    days = f"{_day(result.start_date)} to {_day(result.end_date)}"
    none = '<p class="soft">None in these days.</p>'
    cards = f"""<ul class="glance">{"".join(map(_glance, worth_reading))}</ul>
<p class="soft">If a contract has several parties, some names can be missing.</p>
<h3>What the filings say</h3>
{"".join(map(_card, worth_reading))}"""
    return (START + f"""<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>New business contracts in SEC filings, {days}</title>
<style>{STYLE}</style>
</head>
<body>
<h1>New business contracts in SEC filings</h1>
<p>Filed from {days}.{f" {NOT_OVER}" if date.fromisoformat(result.end_date) >= made else ""}</p>
<p class="soft">{counts(result)}</p>
<h2>Worth reading: {len(worth_reading)}</h2>
<p class="soft">The company says that it signed a supply, licence, distribution, customer, manufacturing or partnership contract.</p>
{cards if worth_reading else none}
<h2>Unsure: {len(unsure)}</h2>
<p class="soft">The rules cannot tell. A business contract can be among them.</p>
{f'<ul>{"".join(map(_line, unsure))}</ul>' if unsure else none}
<h2>Noise: {len(noise)}</h2>
{_noise(noise) if noise else none}
<footer>
<p>This list covers Item 1.01 only. Contracts that a company announced only in a press release are not here.</p>
<p>Fixed rules made this list. No person has checked it. Open the filing before you rely on a line.</p>
<p class="soft">Made with "harbinger week" on {_day(made.isoformat())}.</p>
</footer>
</body>
</html>
""").translate(DIRECTION_MARKS)
