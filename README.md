# Harbinger: see which companies just signed a deal

A chip maker lands a long-term supply agreement. A medical-device company licenses
its patents. If the company is listed in the US and the contract is important, it
usually has to tell the SEC within four business days, in a form called an 8-K.

The deals are public, but they are hard to spot. They are filed under the heading
**Item 1.01, "Entry into a Material Definitive Agreement"**. In plain words: "we
just signed an important contract outside our normal business". Bank loans, share
sales and mergers are filed under the same heading, and there are far more of them.
In a log of 260 such filings from twelve weeks and a few technology and medical-device
industries, 181 were labelled as loans, share sales or mergers. (An older version of
this tool set those labels, except for 18 filings labelled by hand.)

Harbinger reads those filings and shows you the ones about **supply, licensing,
distribution, partnership, customer and manufacturing contracts**. For each one it
gives the exact words that made it stand out, so you can check it yourself.

It is **not an earnings tool**. Quarterly results are filed under another heading
(Item 2.02), and Harbinger does not read them. It does not predict prices, and
nothing here is investment advice.

## Try it on a filing in this repository

The repository includes the text of 18 real filings. This one was filed by Nexalin
Technology in May 2026:

```
pip install -r requirements.txt
python scripts/rule_engine.py --body-file tests/fixtures/week1_bodies/0001829126-26-005453.txt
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
surfaced: no (noise_only)
  noise      debt               'credit agreement' at 2543-2559
```

## Scan a week

SEC asks automated clients to put a name and a contact in the User-Agent. Set yours:

```
export EDGAR_USER_AGENT="Your Name you@your-domain"
```

Without it, commands that use the network stop with a message and send nothing.

```
python scripts/run_weekly_scan.py --week 2026-W22             # prints the plan
python scripts/run_weekly_scan.py --week 2026-W22 --execute   # scans
```

Scan a week after it has ended. The results go to `data/scans.db`, a SQLite file on
your computer. To list the deals:

```
sqlite3 data/scans.db "SELECT ticker, filed_date, tag, phrase
  FROM agreement_tags JOIN raw_hits USING (accession_number)
  WHERE tag_group = 'commercial' ORDER BY filed_date"
```

Choose the industries in `config/sic_filters.yaml`.

## How it decides

1. Find the week's Item 1.01 filings with EDGAR full-text search, and keep those in
   your industries.
2. Read the full text of each filing.
3. Tag every agreement type found, with fixed word patterns. No AI model is involved,
   so the same text always gives the same answer.
4. Surface the filing if it has a commercial tag, or no known tag at all. Hold it back
   if it has nothing but loans, share sales, mergers and similar. Held-back filings
   stay in the database.

[RULES.md](RULES.md) lists the wording for each tag, look-alike names and known limits.

There is no company-size filter unless you ask for one with `--max-market-cap-mm`.

### When something goes wrong

- **The search fails:** the week is stored as `failed` and the command exits with
  status 1. It is never stored as a week without deals. Run it again later.
- **A filing cannot be fetched:** it is surfaced for you to read, and the week is
  marked `partial`.
- **A search result has no ticker or CIK:** it is kept in a side table,
  `meta_unparseable_hits`, and the week is marked `partial`.

## What has been tested, and what has not

- The tests run offline, on the 18 filings above, short synthetic texts and a
  stand-in for EDGAR.
- The current rules have not been run in a live scan yet.
- **Accuracy has not been measured.** The rules were written while looking at the
  filings in this repository, and no person has checked the new tags.
  [data/eval](data/eval/README.md) has a sheet for that and a script that scores the
  tags against the rows a person has confirmed.
- Known weak spot: a mention counts the same as a signature. A loan filing that names
  an old licence agreement is surfaced too.

`data/funnel_log.db` is the record of the earlier scans: 260 filings from twelve weeks
(2026-W21 to W32), with the decisions of that time. The older rules gave each filing
one label and surfaced 68. They also dropped real deals, such as the Netlist and
Samsung licence and supply agreements. RULES.md explains what changed. The file is
kept as it was, and new scans are not written to it.

## Files

```
scripts/
  run_weekly_scan.py   scan a week and store the results
  rule_engine.py       the tags and the decision
  eval_tags.py         build the label sheet, score the tags
  edgar_monitor.py     EDGAR search, download and text extraction
  init_funnel_log.py   creates the database
  fetch_market_cap.py  market-cap lookup for --max-market-cap-mm
  verify_claims.py     separate tool, see below
config/sic_filters.yaml
data/funnel_schema.sql the tables, with comments
data/funnel_log.db     the record of the earlier scans
data/eval/             label sheet
tests/                 run with: pytest
```

`verify_claims.py` checks that quotes and numbers in a write-up appear in its source
files. It expects a `cases/` folder that is not in this repository, and it has no
tests here. It can accept a number that is part of a longer one, and it skips some
percentages, so check its results by hand.

## License

Released under the [MIT License](LICENSE).
