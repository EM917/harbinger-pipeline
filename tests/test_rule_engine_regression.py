"""The 18 filings that a person labelled in the first week, run through the tagger.

The labels and texts are real: the labels come from the committed log
(data/funnel_log.db, week 2026-W21), the texts from tests/fixtures/week1_bodies/.
Each filing then had one label and all 18 were rejected.

Now each filing must still carry the tag that its old label stands for, and must
still be held back. NXL is the one exception, and RULES.md explains it.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from harbinger.rule_engine import triage

ROOT = Path(__file__).resolve().parent.parent
BODIES = ROOT / "tests" / "fixtures" / "week1_bodies"

TAG_FOR_OLD_LABEL = {
    "debt_marker": "debt",
    "financing_marker": "equity_financing",
    "ma_marker": "merger_acquisition",
    "ip_acquisition_marker": "merger_acquisition",
    "spac_marker": "spac",
}

# Labelled as financing because of a "Stock Purchase Agreement". That agreement buys
# another company, and the same filing announces a new Collaboration Agreement.
NXL = "0001829126-26-005453"


def labelled_filings() -> list[tuple[str, str, int, str]]:
    log = ROOT / "data" / "funnel_log.db"
    with sqlite3.connect(f"{log.as_uri()}?mode=ro", uri=True) as conn:
        return conn.execute(
            "SELECT accession_number, ticker, is_candidate, rejection_label "
            "FROM raw_hits JOIN triage_decisions USING (accession_number) "
            "WHERE triage_method = 'manual_week1_baseline' ORDER BY ticker"
        ).fetchall()


def test_there_are_18_labelled_filings_and_all_were_rejected():
    rows = labelled_filings()
    assert len(rows) == 18
    assert all(not surfaced for _, _, surfaced, _ in rows)


@pytest.mark.parametrize("accession, ticker, old_surfaced, old_label", labelled_filings(), ids=lambda v: str(v))
def test_labelled_filing(accession, ticker, old_surfaced, old_label):
    result = triage((BODIES / f"{accession}.txt").read_text(encoding="utf-8"))
    tags = {t.tag for t in result.tags}
    if accession == NXL:
        assert tags == {"merger_acquisition", "collaboration", "license"}
        assert result.surfaced
    else:
        assert TAG_FOR_OLD_LABEL[old_label] in tags
        assert (result.surfaced, result.reason) == (False, "noise_only")
