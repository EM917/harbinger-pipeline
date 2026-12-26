-- Database written by scripts/run_weekly_scan.py. SQLite, one writer at a time.
--
-- data/funnel_log.db, the committed log of the first twelve scans, has an older
-- schema and older decisions (triage_method 'rule_engine_v1'). It is only read.

CREATE TABLE raw_hits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_week TEXT NOT NULL,           -- ISO 8601 'YYYY-WNN' (e.g., '2026-W21'): the week of filed_date
    scan_date TEXT NOT NULL,           -- ISO date scan ran
    accession_number TEXT NOT NULL UNIQUE,
    cik TEXT NOT NULL,
    ticker TEXT NOT NULL,
    company_name TEXT NOT NULL,
    filing_type TEXT NOT NULL,         -- '8-K' / '8-K/A'
    filed_date TEXT NOT NULL,
    items TEXT NOT NULL,               -- JSON, as EDGAR gave it: a list of item codes. '[]' if it gave none
    sic_code TEXT,                     -- the first one EDGAR gave. If companies filed together, it can be another one's
    market_cap_millions REAL,          -- NULL unless the scan used --max-market-cap-mm
    body_excerpt TEXT,                 -- opening of the item section, for display only
    body_text TEXT,                    -- full text of the filing's main document: what the tagger read, and what
                                       -- agreement_tags positions point into. NULL if the fetch failed
    exhibit_99_text TEXT,              -- press releases (Exhibit 99), surfaced filings only. Stored for the
                                       -- reader; they never change the decision. NULL if the filing was held
                                       -- back, has none, or none could be fetched. If only some could, the text
                                       -- names the others. The reasons are in weekly_scans.notes
    fetch_status TEXT NOT NULL,        -- 'success' / 'partial' / 'failed'
    fetch_error TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE triage_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    accession_number TEXT NOT NULL REFERENCES raw_hits(accession_number),
    rejection_label TEXT,              -- NULL if surfaced; else 'noise_only' or 'over_market_cap'
    is_candidate BOOLEAN NOT NULL,     -- 1 if surfaced for a person to read
    triage_method TEXT NOT NULL,       -- version of the rules that decided, e.g. 'agreement_tags_v2', or
                                       -- 'manual' if a person did (the command is in README.md)
    triage_evidence TEXT,              -- the reason and the tags, in words
    manual_override BOOLEAN DEFAULT 0, -- 1 only when a person made the decision. A scan never replaces it, and
                                       -- the filing counts as read even if its text could not be fetched
    override_reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    cap_resolved INTEGER               -- NULL: no market-cap limit was applied. 1 / 0: limit applied,
                                       -- market cap known / unknown
);

-- The agreement types found in a filing: one row per filing and tag. RULES.md
-- explains the tags. start_char and end_char point into raw_hits.body_text.
CREATE TABLE agreement_tags (
    accession_number TEXT NOT NULL REFERENCES raw_hits(accession_number),
    tag TEXT NOT NULL,
    tag_group TEXT NOT NULL,           -- 'commercial' / 'noise'
    phrase TEXT NOT NULL,              -- the exact words in the filing
    start_char INTEGER NOT NULL,
    end_char INTEGER NOT NULL,
    PRIMARY KEY (accession_number, tag)
);

-- One row per run of run_weekly_scan.py, written before its first request. A week can
-- take several runs (a retry, or a week split by date), so the week's status is worked
-- out from these rows and from the stored filings.
CREATE TABLE scan_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_week TEXT NOT NULL,
    scan_date TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    items TEXT NOT NULL,               -- JSON array
    sic_codes TEXT NOT NULL,           -- JSON array
    run_status TEXT NOT NULL,          -- 'failed'  did not finish. Every run starts like this
                                       -- 'partial' finished with gaps: cut off at 1000 hits, a text that
                                       --           could not be fetched, or a hit without ticker or CIK
                                       -- 'success' finished without gaps
    raw_count INTEGER,                 -- NULL for a failed run: the count is unknown, not zero
    error TEXT,                        -- why this run is not a complete scan of its days: it failed, or it was
                                       -- cut off at 1000 hits. NULL if every filing was listed and asked for
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE weekly_scans (
    scan_week TEXT PRIMARY KEY,
    scan_date TEXT NOT NULL,
    raw_count INTEGER NOT NULL,
    parsed_count INTEGER NOT NULL,
    sic_match_count INTEGER NOT NULL,
    cap_match_count INTEGER NOT NULL,
    triaged_count INTEGER NOT NULL,
    candidate_count INTEGER NOT NULL,
    rejection_distribution TEXT,       -- JSON, e.g. {"noise_only": 14}
    scan_status TEXT NOT NULL,         -- 'failed'  a run did not finish and later complete runs do not
                                       --           cover its days, or a run is going on right now
                                       -- 'partial' a day from Monday to Friday has no complete run, a search
                                       --           was cut off, a text is missing in raw_hits and no person
                                       --           has decided, or a hit is only in meta_unparseable_hits
                                       -- 'success' none of these
    scan_duration_seconds REAL,
    notes TEXT
);

-- Hits whose search result has no ticker or no CIK, so they cannot go into raw_hits.
-- They are not tagged and not counted in weekly_scans; the full search result is
-- kept so that they can be looked up by hand.
CREATE TABLE meta_unparseable_hits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_week TEXT NOT NULL,           -- ISO 'YYYY-WNN' of the scan that surfaced it
    scan_date TEXT NOT NULL,           -- ISO date the scan ran
    accession_number TEXT NOT NULL UNIQUE,  -- recoverable key; idempotent via INSERT OR IGNORE
    trigger_item TEXT,                 -- the queried 8-K Item that matched (e.g. '1.01')
    ticker TEXT,                       -- partial parse; NULL is the whole point (why the row is here)
    cik TEXT,                          -- partial parse; may be NULL
    display_name TEXT,                 -- raw FTS display_names[0]
    sic_code TEXT,                     -- _source.sics[0] if present
    filing_type TEXT,                  -- _source.form / root_forms[0]
    filed_date TEXT,                   -- _source.file_date
    items TEXT,                        -- JSON array of _source.items
    raw_source_json TEXT,              -- full FTS _source dict as JSON (maximal recoverability)
    reason TEXT,                       -- why unparseable (which of ticker/cik was missing)
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_raw_hits_scan_week ON raw_hits(scan_week);
CREATE INDEX idx_raw_hits_ticker ON raw_hits(ticker);
CREATE INDEX idx_triage_accession ON triage_decisions(accession_number);
CREATE INDEX idx_triage_label ON triage_decisions(rejection_label);
CREATE INDEX idx_meta_unparseable_scan_week ON meta_unparseable_hits(scan_week);

-- The version of this schema, also in scripts/init_funnel_log.py. Files of the earlier
-- versions have the same tables, but the scripts refuse them. Version 1 has no number, and a
-- run that was cut off at 1000 hits has no error in it. In version 2, a run could cover
-- several weeks and was stored under one of them.
PRAGMA user_version = 3;
