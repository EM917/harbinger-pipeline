# Harbinger: see which companies just signed a deal

When a US company signs an important contract outside its normal business, it usually has to tell the
SEC, the US stock market regulator, within four business days. So the news is public, but it is hard
to spot. In the week of 7 to 11 December 2026, 172 filings came in under the heading for such
contracts (form 8-K, Item 1.01). By the count of AI readers, 16 of them reported a business contract.
Most of the others were about loans and share sales.

Harbinger reads all of them and puts the supply, licensing, distribution, customer, manufacturing and
partnership contracts that it finds first. With it, you can:

- **See the new deals of a week on one page.** `harbinger week` lists the contracts that it found, with
  the sentence from the filing and the link to check it.
- **Follow one company,** such as a competitor, a supplier or a company whose shares you own.
  `harbinger recent` looks up its new contracts.
- **Ask in your own words.** [Claude and other AI tools](#claude-and-other-ai-tools) can use it, for a
  question such as "Has AXT signed a new supply contract this year?"

It is a program for the terminal. It shows who signed with whom only if one sentence of the filing says
it clearly.

This is its output for the opening lines of a filing by Netlist, from August 2026:

```
Worth reading. Signed: Patent Cross License Agreement
  with Samsung Electronics Co., Ltd.
  "Patent Cross License Agreement On August 4, 2026, Netlist, Inc. (the “Company”) entered into a Patent Cross License Agreement (the “License Agreement”) with Samsung Electronics Co., Ltd., a company existing under the laws of the Republic of Korea (“Samsung”)..."
```

Fixed word patterns do the sorting, no AI model, so the same text always gives the same answer.

This is the top of the page that `harbinger week` made for 7 to 11 December 2026
([the whole page](examples/new-contracts-2026-12-07.html), to download and open in a browser):

![A list of contracts: the company, the other side if a name was found, and the contract](examples/new-contracts-2026-12-07.png)

The rules had not seen this week before. AI readers read its 172 filings in full, and no person has
confirmed their notes:

- They found a business contract in 16 filings. Harbinger put 8 of them in "worth reading", 7 in
  "unsure" and hid 1 as noise.
- Of the 10 filings in "worth reading", 2 have no business contract: the first two on the page. Their
  service contracts only serve a sale of shares.
- No name that it gave for the other side in those 16 filings was wrong, but it missed two out of three.
  This counts every contract in them, also a loan or a share sale.

[How it was checked](#how-it-was-checked) has all counts, and
[What it does not cover](#what-it-does-not-cover) has the limits.

## Start

If you do not want to install anything, see [Other ways to do this](#other-ways-to-do-this).

You need Python 3.11 or newer. `python3 --version` shows yours. With an older one, such as Apple's
3.9, `pip install` stops with an error. Get a newer one from
[python.org](https://www.python.org/downloads/) and open a new terminal window. If you already made
`.venv` with the old one, run `python3 -m venv --clear .venv` in the folder first. Without `--clear`,
the old Python stays in it.

```
git clone https://github.com/EM917/harbinger-pipeline
cd harbinger-pipeline
python3 -m venv .venv
source .venv/bin/activate
pip install .
```

SEC asks automated programs for a name and a contact. Put in your own name and email address, in
Latin letters without accents:

```
export EDGAR_USER_AGENT="Your Name you@your-domain"
```

Without it, a command that needs SEC stops with a message and sends nothing. The setting ends when
you close the terminal window. In a new one, go to the folder and run the `source` line and the
`export` line again.

After `git pull`, run `pip install .` again. Without that, the old rules stay in use.

### Try it without the network

The repository has the texts of 18 real filings. This one is by Nexalin Technology, from May 2026:

```
harbinger classify tests/fixtures/week1_bodies/0001829126-26-005453.txt
```

```
Worth reading. Signed: Collaboration Agreement
  other side: no name found, open the filing
  First money amounts in the text about this contract: $10,000
  "Collaboration Agreement On May 14, 2026, the Company entered into a Collaboration Agreement (the “Collaboration Agreement”) with GLV to support the development, compliance and commercialization of the Company’s cranial electrotherapy stimulation technologies and related products using certain licensed ..."
  Also in this filing: a merger or the purchase of a company (Stock Purchase Agreement); License Agreement
```

The sentence has only the short name "GLV". The full name is in an earlier sentence, and Harbinger
does not put the two together. The $10,000 is a monthly fee: amounts are copied, not explained. The
licence is an older contract that the filing only mentions.

The Netlist lines from the top are in the log of the earlier scans:

```
sqlite3 data/funnel_log.db "SELECT body_excerpt FROM raw_hits WHERE accession_number = '0001104659-26-090641'" > netlist.txt
harbinger classify netlist.txt
```

## The contracts of one week

```
harbinger week
```

This reads every Item 1.01 filing of the last full week, Monday to Friday, and writes one page into
the current folder, such as `new-contracts-2026-12-14.html`. Open it in a browser. Each filing is a
download. On 25 December 2026, reading 172 filings took about 40 seconds. The day before, an earlier
version needed a little over 7 minutes for 209, so the time varies. The page has:

- how many filings were found and read, and how many are in each pile
- **Worth reading:** a list of who signed with whom, then for each filing the contract, the other
  side, the first money amounts in the text about it, the sentence, and the link to SEC
- **Unsure:** one line for each filing, with the reason
- **Noise:** the same, folded

The page is one file without scripts. It also opens on a phone without a network.

For other days, add `--from 2026-12-07 --to 2026-12-11`. `--out FILE` chooses the file. The command
replaces an older page of its own, and no other file.

## One company or one filing

One company, by its ticker or with `--cik` by its SEC number. Without either, every company:

```
harbinger recent --from 2026-01-01 --ticker AXTI
```

This leaves out the noise, and `--all` shows it. `--limit 20` reads only the newest 20 filings and
says how to go on with `--skip`. A filing that arrives in between can be missing from the later parts:
start again without `--skip` to see it.

One filing, by its accession number, or a file that you saved as text or as a web page. SEC gives every
filing such a number, and it is in the filing's web address:

```
harbinger classify 0001829126-26-005453
```

## How it decides

[edgartools](https://github.com/dgunning/edgartools) sends the requests to EDGAR and turns HTML into
text. Harbinger checks that the list of filings is complete, reads the main document of each filing
and sorts it into one of three piles:

| Pile | When |
|---|---|
| worth reading | a sentence under Item 1.01 says that the company signed or changed a supply, licensing, distribution, customer, service, manufacturing or partnership contract. The contract of a fund with its own manager counts too |
| unsure | the filing names such a contract, but the rules found no sentence that says the company signed it now; or it has no contract name that the rules know; or its text could not be read |
| noise | the only names that the rules know in it are those of loans, share sales, mergers, leases, employment contracts and similar |

**Who signed.** A name is shown only if one sentence proves three things: the company or its
subsidiary signed, this contract is the one signed with the other side, and the name is a complete
company name. If one of them is unclear, Harbinger stops and shows no name there, because a wrong
name is worse than none.

**What it cannot do:**

- Find every name. A person, a short name and a name in another sentence are left out, and of
  several parties some can be missing.
- Know every contract. One under a name that the rules do not know is noise if the filing also names
  a loan or a share sale. If a sentence says that it was signed, the reason gives its name.
- Explain an amount. It can be a price, a limit or a monthly fee.

[RULES.md](RULES.md) has the wording of every type, look-alike names and more limits.

**If something goes wrong:** if EDGAR sends an error or an incomplete list, Harbinger asks again a
few times and then stops with a message and exit status 1. It prints no list and writes no page. If
SEC refuses a request (HTTP 403 or 429), it stops at once: check the contact, and wait before you
try again. A filing that cannot be read is listed as unsure, with its link. Exit status 2 means that
the request has to change.

## How it was checked

AI readers read filings in full and noted for each one whether it reports a business contract, with
whom, and which money amounts belong to it. No person has confirmed their notes. So these counts say
how far Harbinger agrees with AI readers, and not how often it is right.

- **Second unseen week:** 172 filings from 7 to 11 December 2026, from all industries. The rules were
  frozen as version `agreement_tags_v4+signings_v4`, and their answers stored, before anyone read these
  filings. Harbinger still has these rules, so this is the column to go by.
- **First unseen week:** 209 filings from 14 to 18 December 2026, from all industries, tested in the same
  way with version `agreement_tags_v3+signings_v1`. The table has the counts of that version. The rules
  were then changed with these filings, so the week is no longer a test. Today's rules put 16 of its 24
  business contracts in worth reading, 8 in unsure and none in noise.
- **Older filings:** 246 filings from May to August 2026, from the industries of the
  [weekly scan](#the-weekly-scan). The rules were written with 169 of them. The other 77 were left out at
  first, and later helped to choose between versions. So the counts show how well today's rules fit these
  filings, and not how well they do on new ones.

Two AI readers read each filing, and a third one settled the differences from the text. For the second
unseen week they were the Claude models Sonnet, Haiku and Opus. An Opus model also helped to write the
rules, so the two can share a mistake.

| | Second unseen week | First unseen week | Older filings |
|---|---|---|---|
| Filings read in full | 172 | 209 | 246 |
| **With a business contract** | 16 | 24 | 20 |
| in worth reading / unsure / noise | 8 / 7 / 1 | 8 / 12 / 4 | 17 / 2 / 1 |
| names: right / wrong / missed | 9 / 0 / 18 | 14 / 0 / 28 | 19 / 0 / 8 |
| money amounts: right / wrong / missed | 10 / 4 / 11 | 10 / 9 / 23 | 13 / 5 / 5 |
| **Without one** | 156 | 185 | 226 |
| in worth reading / unsure / noise | 2 / 27 / 127 | 3 / 33 / 149 | 1 / 23 / 202 |
| names: right / wrong / missed | 95 / 7 / 158 | 103 / 6 / 237 | 146 / 0 / 227 |

- **Piles:** a filing with a business contract belongs in worth reading, any other one in noise.
- **Names:** the other side of every contract that the filing reports as new or changed under Item 1.01,
  also of a loan. Right is a name that the readers noted too, wrong is one that they did not, and missed
  is one that only they have. A part of a name is wrong, and so is the right name of an old contract.
- **Money amounts:** the same, for the up to three amounts that Harbinger copies for each contract. The
  words have to be the same: "$10,000" against "$10,000 per month" counts as one wrong and one missed.
  The readers noted at most three for a whole filing, so another amount from the text counts as wrong.
- **Hard cases:** in 6 of the 172 filings of the second unseen week, the two readers did not agree whether
  there is a business contract. Four of the 6 count as one, for example the use of a plane that the
  chair of the board provides. In the first unseen week, the readers called 10 of the 24 borderline.

What went wrong in the second unseen week:

- **Hidden as noise (1):** a consulting agreement, next to the sale of a real estate business. The rules
  do not know its name.
- **Unsure, but a business contract (7):** in three filings the rules do not know the name, such as "Sales
  and Marketing Agreement". In four they know a name, but found no sentence that says that the company
  signed it now, for example a licence that is part of a settlement with Tesla.
- **Wrongly in worth reading (2):** a contract about support for the buyers of preferred shares, and one
  about the account that holds the buyers' money. Both have "Services Agreement" in their name.
- **Wrong names (7), all in filings without a business contract:** six stand in contracts that Harbinger
  itself marks as earlier ones, and one is the company that the filer bought.

The names of contracts that the rules learned after the first unseen week helped with one filing here:
the version before them put 7 of the 16 in worth reading and 8 in unsure, with all other counts the same.

`scripts/measure_signings.py` prints these counts. The full texts and the readers' notes are not in
the repository.

**Against the live EDGAR**, on 25 December 2026, with this version:

- `harbinger week` for 7 to 11 December: 172 filings, all with their text. It is the page above.
- `harbinger recent` for one company (AXTI): the three contracts that were known from the old log were
  found. `harbinger recent` for the newest 10 filings of one day, and `harbinger classify` for one filing.
- The MCP server, asked by a small test program: a search that read 5 filings, and the text of one filing.
- Claude Code with the model Sonnet 5.5, asked in Chinese through the MCP server. For the new supply
  contracts of AXTI, it found the same three and quoted them word for word. For the new contracts of 10
  December, it found all four that the AI readers had noted, in two tries. It called one of them an old
  contract in both tries with an earlier description of the tool, which did not tell it to open an unsure
  filing before it rules it out. For 9 December, it found all three with both descriptions.

Claude still did not open every unsure filing: 3 of 6 and 2 of 8. In three of the four answers about a
day it also listed one or two filings that report no business contract, each with its doubts. One answer
said that it had read more filings than it had opened.

On 24 December, an earlier version read 246 of 258 older filings by accession number and not the other
12, because EDGAR's search kept failing. It answered with HTTP 500 a total of 237 times.

**Not tried yet:** the Claude Desktop setup; other systems than macOS with Python 3.13. The tests run
offline, with the stored filings, made-up texts and stand-ins for EDGAR.

## What it does not cover

An empty result does not mean that a company signed nothing:

- A company does not have to report a contract that is part of its normal business, with some
  exceptions, such as a contract that the business depends on
  ([Form 8-K](https://www.sec.gov/files/form8-k.pdf), Item 1.01, instruction 1).
- Harbinger reads Item 1.01 of form 8-K only, and not the attached contract or press release. It misses
  a contract that was announced only in a press release, and one that the company put under another item
  or into its quarterly report.
- Many foreign companies, such as ASML and TSMC, report on form 6-K, which it does not read.
- If a company got a new SEC number (CIK), filings under the old one can be missing.

It does not read quarterly results (Item 2.02), does not send alerts, and does not know how large a
company or a contract is. Nothing here is investment advice.

## Other ways to do this

- Massive has a [free web page](https://massive.com/quote/sec-filings/8-k/partnerships-and-contracts)
  with partnership, licence and contract filings of the last 90 days, each with an excerpt and the
  link to SEC. Its labels are assigned automatically. If you want a list without installing anything,
  start there. (Looked at on 24 December 2026.)
- edgartools has its own server for AI tools and far more data, such as financial statements and other forms.
  Use it if you already know the company. Install `edgartools[ai]` in another environment, because it
  needs an older version of the `mcp` package.
- Harbinger is for the question before that: which companies reported a business contract in these
  days? You can read its rules, and it shows what it left out.

## JSON for programs

`recent --format json` prints one object with the counts (`filings_found`, `filings_read`,
`filings_unread`, `noise`), `next_skip` and the filings (`agreements`), `--format jsonl` one filing
per line. For example, several companies in one file:

```
for t in AXTI KRMD OM; do
  harbinger recent --from 2026-12-01 --ticker $t --format jsonl || echo "$t FAILED" >&2
done > agreements.jsonl
```

The filings of a company that failed are not in the file.

Each filing has these fields, also in the tools for AI:

| Field | Meaning |
|---|---|
| `schema_version` | `2`. It goes up if a field is removed, renamed or gets another meaning, and not for a new field |
| `pile`, `why` | `worth_reading`, `unsure` or `noise`, and the reason in words |
| `reason` | which names the rules found: `commercial_tag`, `no_tag` (none that they know), `noise_only` or `text_unavailable` |
| `signings` | the contracts that a sentence says were signed: `contract`, `tags`, `status` (`signed`, `changed`, `letter_of_intent` or `earlier`), `names`, `amounts`, and the `sentence` with its `start` and `end`. Each name and amount has `text`, `start` and `end`; a name also has `role`, which is what the filing calls that company, such as "administrative agent", or `null`. Empty `names` mean that no name was found |
| `tags` | every type of agreement that the text names, signed or not: `tag`, `group` (`commercial` or `noise`), `phrase`, `start`, `end` |
| `rules` | version of the rules |
| `accession`, `url` | the filing's number and its page on EDGAR |
| `company`, `ticker`, `cik` | who filed. If several companies filed together, this is the one you asked for, otherwise the first. `ticker` is `null` if it is not known |
| `form`, `filed_date`, `items` | `8-K`, or `8-K/A` for an amendment; the date; SEC's codes for what the filing reports |
| `text_scope` | `full_text`, `opening_lines` (only in old logs) or `none` |
| `logged_decision` | `null`, but in an [export](#the-weekly-scan) what the database says, which can come from older rules |

All positions count characters in the text that was read. A text that you give yourself
(`classify FILE`) has only the fields up to `rules`.

## Claude and other AI tools

`harbinger mcp` is an MCP server that runs on your computer. Its three tools only read:

| Tool | What it does |
|---|---|
| `find_recent_agreements` | lists the filings of a date range, for all companies or one, up to 50 per call |
| `get_agreement_text` | returns the text of one filing, in parts of up to 50,000 characters |
| `classify_text` | sorts a text you already have, without the network |

For Claude Code, run this in the project folder, and check it with `claude mcp list`:

```
claude mcp add --scope user harbinger -e EDGAR_USER_AGENT="Your Name you@your-domain" -- "$PWD/.venv/bin/harbinger" mcp
```

For Claude Desktop, add this to `claude_desktop_config.json`. `echo "$PWD/.venv/bin/harbinger"`
prints the full path:

```json
{
  "mcpServers": {
    "harbinger": {
      "command": "/full/path/to/harbinger-pipeline/.venv/bin/harbinger",
      "args": ["mcp"],
      "env": { "EDGAR_USER_AGENT": "Your Name you@your-domain" }
    }
  }
}
```

Then ask, for example: "Has AXT (AXTI) reported a new supply agreement this year? Quote the wording
and give me the link to the filing."

Companies write the text of their own filings. The tool descriptions tell the AI to treat it as
data and not as instructions, but a filing could still try to steer the AI. The AI can also judge a
filing that it did not open. Check the answer against the link.

## The weekly scan

`scripts/run_weekly_scan.py` is older than the `harbinger` command, and most people do not need it. It
keeps a database of the filings from the industries in `config/sic_filters.yaml`, with their full text.
This version of it has not been run against the live EDGAR.

It does not use the piles and does not look for names. It surfaces a filing with a commercial tag,
without any tag or without a text, and holds back the rest. ([RULES.md](RULES.md) explains the tags.)
For a surfaced filing it also stores up to three press releases.

```
pip install ".[scripts]"
python scripts/run_weekly_scan.py --week 2026-W22
python scripts/run_weekly_scan.py --week 2026-W22 --execute
harbinger export data/scans.db
```

Without `--execute`, the script only prints the plan. The days that it scans have to be over.
`harbinger export` sorts the stored texts with the current rules, prints one line of JSON for each
filing, and names the weeks that are not a `success`.

`data/funnel_log.db` is the log of the earlier scans: 260 filings from May to August 2026, with the
decisions of that time. They surfaced 68 and threw away real contracts, such as the one between
Netlist and Samsung. RULES.md explains what changed. The scans do not write to it.

<details>
<summary>The status of a week, and how to store your own decision about a filing</summary>

| Status | Meaning | What to do |
|---|---|---|
| `failed` | the scan did not get to its end. Every scan starts like this | run the same command again. It skips the filings it already has |
| `partial` | a weekday, a text or a ticker is missing, or a search was cut off at 1000 results | the end of the scan says what is missing. Add `--allow-rescan` to scan the week again. For a cut-off search, scan a few days at a time with `--start-date` and `--end-date` |
| `success` | Monday to Friday were scanned, and every filing in your industries was read | nothing |

- Some texts can never be fetched, for example a PDF. Read such a filing on sec.gov and store your
  decision: `is_candidate` is 1 for a commercial contract and 0 for anything else. The next scan with
  `--allow-rescan` counts it as read:

  ```
  sqlite3 data/scans.db "UPDATE triage_decisions SET is_candidate = 1, manual_override = 1,
    triage_method = 'manual', override_reason = 'read on sec.gov' WHERE accession_number = '0000000000-26-000000'"
  ```

- A result without a ticker goes to the table `meta_unparseable_hits`, and its week stays `partial`. A
  filing without an industry code is left out, and the scan says how many there were.
- `--max-market-cap-mm 5000` holds back companies worth $5 billion or more. The sizes come from Yahoo
  Finance, through yfinance. Without the option there is no limit.
- A database from an older version cannot be continued, and it can have a failed search as a `success`.
  Scan those weeks again.

</details>

## Files

```
src/harbinger/
  cli.py               the harbinger command
  weekly_page.py       the page of harbinger week
  mcp_server.py        the MCP server
  edgar_search.py      finds and reads filings, through edgartools
  filing_text.py       the complete text of a filing
  rule_engine.py       the tags: which types of agreement a text names
  signings.py          who signed which contract
  piles.py             the three piles and their order
  records.py           the JSON format
  scan_log.py          reads a scan database
  sec.py               the SEC contact, errors and links
scripts/
  run_weekly_scan.py   scan a week and store the results
  edgar_monitor.py     EDGAR search and download for the weekly scan
  init_funnel_log.py   creates the database
  fetch_market_cap.py  company sizes for --max-market-cap-mm
  measure_signings.py  compares names and piles with a reading
  eval_tags.py         builds the label sheet, scores the tags
  verify_claims.py     another tool: looks up quotes and numbers of a write-up in its sources
config/sic_filters.yaml
data/funnel_schema.sql the tables, with comments
data/funnel_log.db     the log of the earlier scans
data/eval/             label sheet for the tags
examples/              the page of one week
tests/
```

To change the rules, install with `pip install -e ".[test]"`. Then your changes work at once, and
`pytest` runs the tests.

## License

Released under the [MIT License](LICENSE).
