#!/usr/bin/env python3
"""
eval_tags.py - build a label sheet for the tags, and score the tags against it.

    python scripts/eval_tags.py build   # write or refresh the sheet
    python scripts/eval_tags.py score   # precision and recall, confirmed rows only

The sheet (data/eval/item_101_labels.csv) has one row per filing. The suggested
tags come from the rules themselves, so they say nothing about accuracy until a
person has read the filing and filled in confirmed_tags and confirmed_by.
data/eval/README.md explains how to fill them in.

Neither command uses the network.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from harbinger.records import FULL_TEXT, OPENING_LINES  # noqa: E402
from harbinger.rule_engine import COMMERCIAL_TAGS, NOISE_TAGS, TRIAGE_METHOD, find_tags, triage  # noqa: E402
from harbinger.scan_log import stored_text  # noqa: E402
from harbinger.sec import filing_url  # noqa: E402

from edgar_monitor import extract_item_section  # noqa: E402

DEFAULT_LABELS = REPO_ROOT / "data" / "eval" / "item_101_labels.csv"
DEFAULT_DB = REPO_ROOT / "data" / "funnel_log.db"
BODIES = REPO_ROOT / "tests" / "fixtures" / "week1_bodies"

COLUMNS = ["accession", "ticker", "company", "filed_date", "url", "text_source",
           "suggested_tags", "suggested_by", "evidence", "confirmed_tags", "confirmed_by"]
ALL_TAGS = (*COMMERCIAL_TAGS, *NOISE_TAGS)
NO_TAGS = "none"  # what a person writes when no tag applies; an empty cell means "not checked"

_SENTENCE_END = re.compile(r"(?<!Inc)(?<!Ltd)(?<!Corp)(?<!Co)(?<!No)\.\s+(?=[A-Z\u201c])")


def load_filings(db_path: Path) -> dict[str, dict]:
    """accession -> filing with its best stored text. Filings with no stored text are left out."""
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    filings = {}
    for row in conn.execute("SELECT * FROM raw_hits"):
        filing = dict(row)
        body_file = BODIES / f"{row['accession_number']}.txt"
        text, source = stored_text(filing)
        if source != FULL_TEXT and body_file.exists():
            text, source = body_file.read_text(encoding="utf-8"), FULL_TEXT
        if text:
            filings[row["accession_number"]] = {**filing, "text": text, "text_source": source}
    conn.close()
    return filings


def sentence_around(text: str, start: int, end: int) -> str:
    """The sentence that holds text[start:end], cut to whole words with "…" if it is long."""
    breaks = [m.end() for m in _SENTENCE_END.finditer(text, 0, start)]
    begin = breaks[-1] if breaks else 0
    before = text[begin:start]
    if len(before) > 180:
        before = "…" + before[-180:].partition(" ")[2]
    stop = _SENTENCE_END.search(text, end)
    after = text[end:stop.start() + 1 if stop else len(text)]
    if len(after) > 120:
        after = after[:120].rpartition(" ")[0] + "…"
    return (before + text[start:end] + after).strip()


def evidence(text: str) -> str:
    """The sentence behind each suggested tag."""
    parts: dict[str, list[str]] = {}
    for t in find_tags(text):
        parts.setdefault(sentence_around(text, t.start, t.end), []).append(t.tag)
    if not parts:
        opening = extract_item_section(text, "1.01", 300)
        return f"[no tag] {text[:300] if opening.startswith('[') else opening}"
    return " ".join(f"[{', '.join(tags)}] {sentence}" for sentence, tags in parts.items())


def read_labels(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def build(db_path: Path, labels_path: Path) -> int:
    old = {r["accession"]: r for r in read_labels(labels_path)} if labels_path.exists() else {}
    filings = load_filings(db_path)
    # Full texts first, then an order that does not depend on the tags, so that
    # checking the first N rows is not a hand-picked sample.
    order = sorted(filings, key=lambda a: (filings[a]["text_source"] != FULL_TEXT, hashlib.sha256(a.encode()).hexdigest()))
    rows = []
    for accession in order:
        f = filings[accession]
        rows.append({
            "accession": accession,
            "ticker": f["ticker"],
            "company": f["company_name"],
            "filed_date": f["filed_date"],
            "url": filing_url(f["cik"], accession),
            "text_source": f["text_source"],
            "suggested_tags": "; ".join(t.tag for t in find_tags(f["text"])) or NO_TAGS,
            "suggested_by": f"machine ({TRIAGE_METHOD})",
            "evidence": evidence(f["text"]),
            "confirmed_tags": old.get(accession, {}).get("confirmed_tags", ""),
            "confirmed_by": old.get(accession, {}).get("confirmed_by", ""),
        })
    # A confirmed label is a person's work: keep it even if this database lacks the filing.
    rows += [r for a, r in old.items() if a not in filings and r["confirmed_tags"].strip()]
    labels_path.parent.mkdir(parents=True, exist_ok=True)
    with labels_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    sources = Counter(r["text_source"] for r in rows)
    print(f"{labels_path}: {len(rows)} filings ({sources[FULL_TEXT]} with full text, "
          f"{sources[OPENING_LINES]} with opening lines only), "
          f"{sum(bool(r['confirmed_tags'].strip()) for r in rows)} confirmed by a person")
    return 0


def confirmed_rows(labels_path: Path) -> list[tuple[str, set[str], str]]:
    """(accession, tags, who) for every confirmed row. Raises ValueError on a bad cell."""
    out = []
    for r in read_labels(labels_path):
        cell, who = r["confirmed_tags"].strip().lower(), r["confirmed_by"].strip()
        if not cell and not who:
            continue
        tags = set(re.split(r"[;,\s]+", cell.strip("; ,"))) - {NO_TAGS}
        unknown = tags - set(ALL_TAGS)
        if not cell or unknown:
            raise ValueError(f"{r['accession']}: confirmed_tags must be '{NO_TAGS}' or tags from RULES.md, "
                             f"got {r['confirmed_tags']!r}")
        if not who:
            raise ValueError(f"{r['accession']}: confirmed_by is empty; write who read the filing")
        out.append((r["accession"], tags, who))
    return out


def _ratio(part: int, whole: int) -> str:
    return f"{part / whole:.2f}" if whole else "n/a"


def score(db_path: Path, labels_path: Path) -> int:
    try:
        confirmed = confirmed_rows(labels_path)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    if not confirmed:
        print(f"No confirmed rows in {labels_path}, so there is nothing to score.", file=sys.stderr)
        return 1
    filings = load_filings(db_path)
    who = Counter(name for _, _, name in confirmed)
    print("Labels confirmed by " + ", ".join(f"{name} ({n})" for name, n in who.most_common())
          + ". The machine's suggestion was visible next to each label.")

    for source, note in ((FULL_TEXT, "full text of the filing"),
                         (OPENING_LINES, "opening lines only; this is not a score for whole filings")):
        group = [(filings[a]["text"], truth) for a, truth, _ in confirmed
                 if a in filings and filings[a]["text_source"] == source]
        if not group:
            continue
        # tag -> [true positives, false positives, false negatives]
        counts = {tag: [0, 0, 0] for tag in (*ALL_TAGS, "surfaced")}
        for text, truth in group:
            guess = {t.tag for t in find_tags(text)} | ({"surfaced"} if triage(text).surfaced else set())
            truth = truth | ({"surfaced"} if truth & set(COMMERCIAL_TAGS) else set())
            for tag, c in counts.items():
                c[0] += tag in guess and tag in truth
                c[1] += tag in guess and tag not in truth
                c[2] += tag not in guess and tag in truth
        print(f"\n{len(group)} filings, {note}")
        print(f"  {'tag':<20}{'right':>6}{'extra':>7}{'missed':>8}{'precision':>11}{'recall':>8}")
        for tag, (tp, fp, fn) in counts.items():
            if tp or fp or fn:
                print(f"  {tag:<20}{tp:>6}{fp:>7}{fn:>8}{_ratio(tp, tp + fp):>11}{_ratio(tp, tp + fn):>8}")
        print("  'surfaced' is right when the person confirmed at least one commercial tag.")

    missing = sum(a not in filings for a, _, _ in confirmed)
    if missing:
        print(f"\n{missing} confirmed filings have no stored text in {db_path} and were not scored.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the label sheet, or score the tags against confirmed labels.")
    ap.add_argument("command", choices=["build", "score"])
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help=f"Database with the filings (default: {DEFAULT_DB}).")
    ap.add_argument("--labels", type=Path, default=DEFAULT_LABELS, help=f"The label sheet (default: {DEFAULT_LABELS}).")
    args = ap.parse_args()
    try:
        return (build if args.command == "build" else score)(args.db, args.labels)
    except sqlite3.Error as e:
        print(f"ERROR: cannot read filings from {args.db}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
