# Harbinger: see which companies just signed a deal

A chip maker lands a long-term supply agreement. A medical-device company licenses
its patents. If a US company with listed shares signs an important contract outside its
normal business, it usually has to tell the SEC within four business days, in a form
called an 8-K.

The deals are public, but they are hard to spot. They are filed under the heading
**Item 1.01, "Entry into a Material Definitive Agreement"**. In plain words: "we
just signed an important contract outside our normal business". Bank loans, share
sales and mergers are filed under the same heading, and there are far more of them.
In a log of 260 such filings from twelve weeks and a few technology and medical-device
industries, 181 were labelled as loans, share sales or mergers. (An older version of
this tool set 165 of those labels, and a person set the other 16.)

Harbinger reads those filings and shows you the ones about **supply, licensing,
distribution, partnership, customer and manufacturing contracts**. For each one it
gives the exact words that made it stand out and a link to the filing, so you can
check it yourself. It also shows the filings in which it finds no agreement name that it
knows, because one of them can be such a contract too.

**Status:** tested offline only. Neither the `harbinger` command nor the weekly scan script
has been run against the live EDGAR in this version, and nobody has measured the accuracy.

What you can do with the result:

- **Watch the companies you follow.** Ask for one ticker and see its new contracts.
- **Trace suppliers and customers.** A filing about a supply or distribution agreement
  usually names the other side. Harbinger finds the filing and does not extract the name.
- **Hand events to an AI tool.** Claude and other MCP clients can call Harbinger. Each
  event comes with its filing number, date, wording and link, so the answer has a source.

It is **not an earnings tool**. Quarterly results are filed under another heading
(Item 2.02), and Harbinger does not read them. It does not predict prices, and
nothing here is investment advice.

**No result does not mean no contract:**

- A company does not have to report a contract that is part of its normal business, with
  some exceptions, such as a contract that the business depends on.
- Many foreign companies with US-listed shares, such as ASML and TSMC, report on form 6-K.
  Harbinger does not read that form.

For the `harbinger` command and the MCP server,
[edgartools](https://github.com/dgunning/edgartools) does the fetching: it sends the
requests to EDGAR, takes the filings apart and turns HTML into text. Harbinger checks that
the answers are not cut short, and adds the sorting. The weekly scan script sends its own
requests and uses edgartools only to turn HTML into text.

## Install

You need Python 3.11 or newer.

```
git clone https://github.com/EM917/harbinger-pipeline
cd harbinger-pipeline
python3 -m venv .venv
source .venv/bin/activate
pip install .
```

After `git pull` or a change in `src/harbinger`, run the `pip install` command again.
Without that, the old rules stay in use and nothing tells you. If you want to change the
rules, use `pip install -e ".[test]"` in place of every other install command in this
repository. Your changes then work the next time `harbinger` starts.

## Try it without the network

The repository includes the text of 18 real filings. This one was filed by Nexalin
Technology in May 2026:

```
harbinger classify tests/fixtures/week1_bodies/0001829126-26-005453.txt
```

```
surfaced: yes (commercial_tag)
  noise      merger_acquisition 'Stock Purchase Agreement' at 2051-2075
  commercial collaboration      'Collaboration Agreement' at 4765-4788
  commercial license            'License Agreement' at 5247-5264
```

The filing is about buying a company, and also announces a collaboration. One filing
often holds several contracts, so Harbinger lists every type it finds, with the
position of the phrase in the text. A loan filing by CoreWeave is held back:

```
harbinger classify tests/fixtures/week1_bodies/0001769628-26-000236.txt
```

```
surfaced: no (noise_only)
  noise      debt               'credit agreement' at 2543-2559
```

## Find new agreements

SEC asks automated clients to put a name and a contact in the User-Agent. Set yours, in
Latin letters without accents:

```
export EDGAR_USER_AGENT="Your Name you@your-domain"
```

Without it, commands that ask SEC stop with a message and send nothing.

Every company:

```
harbinger recent --from 2026-12-14 --to 2026-12-18
```

One company, by its ticker. With `--cik` you can give its SEC number instead:

```
harbinger recent --from 2026-01-01 --ticker AXTI
```

One filing, by its accession number:

```
harbinger classify 0001829126-26-005453
```

Each filing is a download, so a whole week takes a while. `--limit 20` reads only the
newest 20, and the command then tells you how to continue. A filing that arrives before you
continue can be missing from the later parts: start again without `--skip` to see it.
`--all` also shows the filings that were held back.

edgartools keeps copies of downloads in `~/.edgar`. If a copy has no readable text in it,
because SEC sent an error page or the download broke off, Harbinger asks SEC for that
filing again.

SEC gives a company a new number (CIK) when it forms a holding company, for example, and
leaves the older filings under the old number. Harbinger searches both numbers if the change
is in the list that comes with edgartools. That list is short, so filings under an earlier
number can be missing.

To watch a list of companies and keep the result as data:

```
for t in AXTI KRMD OM; do
  harbinger recent --from 2026-12-01 --ticker $t --format jsonl || echo "$t FAILED" >&2
done > agreements.jsonl
```

If a company fails, its name appears on the screen, and its filings are missing from the
file.

## Use it from Claude

`harbinger mcp` is an MCP server that runs on your computer. It has three tools, and
none of them changes anything:

| Tool | What it does |
|---|---|
| `find_recent_agreements` | lists new agreements from a date range, for all companies or one |
| `get_agreement_text` | returns the text of one filing, in parts of up to 50,000 characters |
| `classify_text` | tags a text you already have, without the network |

For Claude Code:

```
claude mcp add harbinger -e EDGAR_USER_AGENT="Your Name you@your-domain" -- /full/path/to/harbinger-pipeline/.venv/bin/harbinger mcp
```

This adds it only for the project folder you are in. To have it in every folder, write
`claude mcp add --scope user harbinger` and then the rest of the command.

For Claude Desktop, add this to `claude_desktop_config.json`:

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

Then ask, for example: "Has AXT (AXTI) reported a new supply agreement this year? Quote
the wording and give me the link to the filing."

If the client disconnects during a call, the server finishes that call before it exits.

Companies write the text of their own filings. The tool descriptions tell the AI to
treat that text as data and not as instructions. A filing could still try to steer the
AI, so check what it tells you against the link.

## JSON output

`--format json` prints one object. `--format jsonl` prints one filing per line. Every
filing has the same fields, also in the MCP tools:

| Field | Meaning |
|---|---|
| `schema_version` | `1`. New fields can be added. If a field is removed, renamed or gets another meaning, the number goes up |
| `accession`, `url` | the filing's number and its page on EDGAR |
| `company`, `ticker`, `cik` | who filed. If several companies filed together, this is the one you asked for, otherwise the first. If you asked for a ticker, this is the ticker as SEC lists it now. Otherwise the ticker comes from the list inside edgartools and is `null` if the company is not on it. An export has what the scan stored: the first company with a ticker |
| `form`, `filed_date` | `8-K`, or `8-K/A` for an amendment |
| `surfaced` | `false` if the reason is `noise_only`, otherwise `true` |
| `reason` | `commercial_tag`, `no_tag` (the rules cannot say what kind of agreement it is), `noise_only` (the only names that the rules know in it are those of loans, share sales, mergers, leases, employment contracts and similar), or `text_unavailable` |
| `tags` | every agreement type found: `tag`, `group` (`commercial` or `noise`), `phrase`, `start`, `end`. The positions count characters in the text that was read |
| `text_scope` | `full_text`, `opening_lines` (only in old logs) or `none` |
| `rules` | version of the rules |
| `logged_decision` | only in an export: what the database says, which can come from older rules |

`harbinger export` prints a scan database in this format. The repository holds the log
of the first scans. This line of it is a deal that the old rules threw away as a share
sale, a patent cross-licence between Netlist and Samsung:

```
harbinger export data/funnel_log.db | grep 0001104659-26-090641
```

## How it decides

1. Find the Item 1.01 filings with EDGAR full-text search. The search looks for the
   phrase "Item 1.01", and then Harbinger checks the item list of each result. EDGAR's own
   item filter [can return other filings](https://github.com/dgunning/edgartools/issues/2207).
   A filing without a usable item list is kept.
2. Read the full text of each filing's main document. Every paragraph and every table cell
   gets its own line. The exhibits are not read.
3. Tag every agreement type found, with fixed word patterns. No AI model is involved,
   so the same text always gives the same answer. The cover page lists the company's
   securities, so a loan or share sale counts only behind the first item heading.
4. Surface the filing if it has a commercial tag, or no tag at all. Hold it back if the only
   names that the rules know in it are those of loans, share sales, mergers, leases,
   employment contracts and similar.

[RULES.md](RULES.md) lists the wording for each tag, look-alike names and known limits.

### When something goes wrong

- **The search fails, stops early or gives a broken answer:** Harbinger asks again after 2,
  5 and 10 seconds, with a message each time. It starts no new try when one command has lost
  about 30 seconds this way. Then it says why, prints no result and exits with status 1. A
  broken answer is an HTTP error from 500 on, one without a number of results or with more
  results than that number, one with a filing that was not asked for, and one that EDGAR
  itself marks as cut short. Other HTTP errors stop the command at once. If the search gets
  no connection, edgartools tries again and shows no message, which can take a minute. If
  EDGAR gives fewer different documents than it reported, Harbinger reads the list up to
  three times and then stops with both numbers. With `--ticker`, Harbinger first gets SEC's
  current list of tickers. It asks for the list again in the same way, also if there is no
  connection.
- **A filing cannot be read:** after a second try, it is surfaced with the reason
  `text_unavailable`, so that you can open it yourself. If this happens to every filing,
  it is an outage: the command prints no result and exits with status 1. A document
  without text, such as a PDF, gets the same reason, but it does not count as an outage.
- **SEC refuses a request (HTTP 403 or 429):** the command stops at once, prints no result
  and exits with status 1.
- **The request has to change:** the command says what is wrong and exits with status 2.
  Examples are an empty `--ticker`, a start date in the future, a `--skip` that leaves no
  filing, and a file that cannot be read.

## Scan week by week

`scripts/run_weekly_scan.py` was here before the `harbinger` command. It keeps a
database of every filing in the industries you choose in `config/sic_filters.yaml`,
with the full text and the decision. For the surfaced filings it also stores the press
releases, up to three for each. A press release that could not be fetched is not fetched
again. The end of the scan says for how many filings this happened, and its log names them.

Install what the scripts need, and print the plan for a week:

```
pip install ".[scripts]"
python scripts/run_weekly_scan.py --week 2026-W22
```

Scan the week, and print the database:

```
python scripts/run_weekly_scan.py --week 2026-W22 --execute
harbinger export data/scans.db
```

Scan a week after it has ended. The script refuses days that are not over yet. Each week
in the database has a status, and `harbinger export` names the weeks that are not a
`success`:

| Status | Meaning | What to do |
|---|---|---|
| `failed` | a scan did not finish: the search gave fewer results than EDGAR reported, SEC refused the requests, or the scan was interrupted | run the same command again. It skips the filings it already has. A run with fewer items or industry codes does not replace the failed one |
| `partial` | a weekday was not scanned, a filing's text could not be fetched, a result has no ticker, or a search was cut off at 1000 results | the end of the scan says what is missing. Add `--allow-rescan` to run the week again and fetch missing texts. For a cut-off search, scan a few days of the week at a time with `--start-date` and `--end-date` |
| `success` | Monday to Friday were scanned, and every filing in your industries was read, by the script or by you | nothing |

EDGAR gives no industry code for some companies. Their filings are left out, and the end of
the scan says how many there were. The log of the scan has their accession numbers.

Some texts can never be fetched, for example when the main document is not HTML.
`harbinger export` shows these filings with the reason `text_unavailable`. Read such a
filing on sec.gov and store your decision: `is_candidate` is 1 for a commercial contract and
0 for anything else. The next scan of the week with `--allow-rescan` keeps the decision and
counts the filing as read:

```
sqlite3 data/scans.db "UPDATE triage_decisions SET is_candidate = 1, manual_override = 1,
  triage_method = 'manual', override_reason = 'read on sec.gov' WHERE accession_number = '0000000000-26-000000'"
```

The export then has your decision in `logged_decision`, with the method `manual`.

A result without a ticker is kept in the table `meta_unparseable_hits`. You cannot mark it
as read, so its week stays `partial` until EDGAR lists the filing with a ticker and you scan
the week again.

A scan is stored as `failed` when it starts, and the status changes when it gets to the
end. So Ctrl-C or a power cut never looks like a week without deals. There is no
company-size filter unless you ask for one with `--max-market-cap-mm`. A filing held back
by such a limit is decided again when you scan its week again. The company sizes come from
Yahoo Finance, through yfinance.

`data/funnel_log.db` is the record of the earlier scans: 260 filings from twelve weeks
(2026-W21 to W32), with the decisions of that time. The older rules gave each filing
one label and surfaced 68. They also dropped real deals, such as the patent cross-licence
and the [supply agreement](https://www.prnewswire.com/news-releases/netlist-announces-strategic-alliance-with-samsung-for-advanced-memory-technology-302843325.html)
between Netlist and Samsung. RULES.md explains what changed. The file is kept as it was,
and new scans are not written to it.

## If you used an older version

- `requirements.txt` is gone. Use `pip install ".[scripts]"`.
- `scripts/rule_engine.py` is gone. The rules are in `src/harbinger/rule_engine.py`, and
  `harbinger classify FILE` applies them to a text.
- The contact is no longer in `scripts/edgar_monitor.py`. Undo your change there before you
  pull, and set `EDGAR_USER_AGENT`. A changed `config/sic_filters.yaml` also stops the pull:
  keep a copy, and add your codes again.
- `--scan-week` is gone. The week comes from the dates, and one run stays inside one week.
- Large companies are no longer left out. For the old limit, add `--max-market-cap-mm 5000`.
- A database from an older version cannot be continued. New scans go to `data/scans.db`.
  `harbinger export` still reads the old file, but that has only the opening lines of each
  filing, and the old script could store a failed search as a `success`, with some or all
  filings missing. To be sure, scan those weeks again.

## What has been tested, and what has not

- The tests run offline. They use the 18 filings above, short synthetic texts and
  stand-ins for EDGAR. For the `harbinger` command, edgartools itself runs and only
  SEC's answers are synthetic. That includes the HTML pages with tables and columns:
  they were made for the tests and are not copies of real filings. The copies that
  edgartools keeps are part of the tests, its limit on requests per second is not.
- **The `harbinger` command, the weekly scan script and the current rules have not been run
  against the live EDGAR yet.**
- The MCP server is tested over stdio with a scripted client. Claude Code connects to it
  with the command above. Nobody has asked Claude a question through it yet, and the
  Claude Desktop setup has not been tried.
- **Accuracy has not been measured.** The rules were written while looking at the
  filings in this repository. The tags in [data/eval](data/eval/README.md) are the
  machine's own suggestions, and no person has confirmed them yet. That folder has a
  sheet for doing so and a script that scores the tags against the confirmed rows.
- Known weak spot: a mention counts the same as a signature. A loan filing that names
  an old licence agreement is surfaced too.
- Known weak spot: a contract under a name that the rules do not know is held back if the
  filing also names a credit agreement, a share sale or similar. "Development and
  Commercialization Agreement" is such a name. `harbinger recent --all` shows these filings too.

## Files

```
src/harbinger/
  cli.py               the harbinger command
  mcp_server.py        the MCP server
  edgar_search.py      finds and reads filings, through edgartools
  filing_text.py       the complete text of a filing
  rule_engine.py       the tags and the decision
  records.py           the JSON format
  scan_log.py          reads a scan database
  sec.py               the SEC contact, errors and links
scripts/
  run_weekly_scan.py   scan a week and store the results
  eval_tags.py         build the label sheet, score the tags
  edgar_monitor.py     EDGAR search and download for the weekly scan
  init_funnel_log.py   creates the database
  fetch_market_cap.py  market-cap lookup for --max-market-cap-mm
  verify_claims.py     separate tool, see below
config/sic_filters.yaml
data/funnel_schema.sql the tables, with comments
data/funnel_log.db     the record of the earlier scans
data/eval/             label sheet
tests/                 run with: pip install ".[test]" && pytest
```

`verify_claims.py` looks up claims that you list, such as quotes, in the source files of a
write-up. In the write-up itself it checks amounts with a $ sign, percentages with a % sign,
percentage points (pp), basis points (bps) and numbers of a million or more that are written
with commas. Other numbers, such as "90,000 wafers" or a year, and quotes that you did not
list are not checked. It needs a `cases/` folder that you make yourself. The top of the script
shows the smallest one. The tests cover that example and the checks named here, not the other
types of claims. The script can accept a number that is part of a longer one, and it reports a
right number that the source writes in another way, such as "$15bn" for "$15 billion". So check
its results by hand.

## License

Released under the [MIT License](LICENSE).
