# Harbinger: EDGAR 8-K triage pipeline

A weekly pipeline that scans SEC EDGAR for material-agreement 8-Ks, rejects
the noise with deterministic rules, and routes whatever survives to human
review. This repo is the public subset of a larger private research project.
The investment write-ups built on top of it are not published here.

This is not a trading system and nothing here is investment advice. It
works only on public data (EDGAR filings and public market-cap data).

## Design rules

- **No LLM in the rejection path.** The rule engine is ordered substring
  rules plus a market-cap band. Every reject is reproducible from
  `RULES.md`.
- **Miss loudly, never silently.** A filing whose body can't be fetched, or
  that passes the content rules but has no market cap available, is surfaced
  as a candidate for human review instead of being dropped. A hit whose
  metadata can't be parsed into a ticker and CIK does not reach review; it is
  stored in a side table (`meta_unparseable_hits`) with its raw search result
  so it can be recovered.
- **No fabricated data.** Downstream analysis has to cite sources verbatim.
  `scripts/verify_claims.py` greps every registered claim against the source
  corpus and exits with status 1 if any claim can't be found. It is run by
  hand and is not part of the weekly scan.

## The funnel

`scripts/run_weekly_scan.py` runs once a week:

1. Pulls Item 1.01 8-Ks from EDGAR full-text search and filters by SIC code
   (`config/sic_filters.yaml`).
2. Fetches each filing's full body. The 300-character search excerpt hides
   what a filing is actually about. That was an early bug.
3. Reads EX-99 press releases by the filing index's Type column, not by
   filename patterns. A filename-based matcher missed a real partnership
   press release because of how its exhibit file was named.
4. Hands the text to `scripts/rule_engine.py`, which rejects known
   non-partnership classes (debt deals, financings, M&A, SPAC noise) and
   applies a market-cap band.
5. Logs every hit and every triage decision to SQLite
   (`data/funnel_schema.sql`).

Over the first twelve weekly scans: 260 filings triaged, 68 surfaced for
review, and one genuine partnership 8-K routed to review correctly. That was
the first end-to-end validation.

## Layout

```
scripts/
  run_weekly_scan.py   weekly runner
  edgar_monitor.py     EDGAR fetch + parsing
  rule_engine.py       deterministic reject rules
  fetch_market_cap.py  market-cap lookup for the cap band
  init_funnel_log.py   creates the SQLite triage log
  verify_claims.py     verbatim-source claim check
config/sic_filters.yaml
data/funnel_schema.sql
data/funnel_log.db     the real triage log from the first twelve scans
RULES.md               every rule, with the reason it exists
tests/                 parser, rule-engine regression, and runner tests
tests/fixtures/        18 committed 8-K bodies the regression tests run on
```

## Running it

```
pip install -r requirements.txt
pytest tests/
python scripts/run_weekly_scan.py --help
```

The tests run offline against the committed fixtures and triage log.
`scripts/init_funnel_log.py` creates a fresh log from the schema; it refuses
to overwrite an existing database, so pass `--db-path` to start a new one
alongside the committed `data/funnel_log.db`.

SEC asks automated clients to put a name and a contact in the User-Agent.
Set yours before any command that uses `--execute`:

```
export EDGAR_USER_AGENT="Your Name you@your-domain"
```

Without it, those commands stop with a message and send nothing.

## License

Released under the [MIT License](LICENSE).
