# Checking the tags by hand

No person has confirmed the tags yet. This folder has a list of filings for doing that, and this page
says how.

It is about the tags only: which types of agreement a filing names. The piles and the names of the
other side were compared with the notes of AI readers. The counts are in the
[README](../../README.md#how-it-was-checked), and the notes are not in this repository.

`item_101_labels.csv` lists 258 of the 260 filings in the committed log. The other
two have no stored text. The `suggested_tags` column was written by the tagger
itself (`suggested_by` says so). It is a starting point, not a label.

## How to check a filing

1. Open the `url` and read Item 1.01.
2. In `confirmed_tags`, write the tags that are right, separated by `;`. Use the
   names in [RULES.md](../../RULES.md). Write `none` if none of them fits.
3. In `confirmed_by`, write who read the filing.

Tag what the filing reports as signed or changed. Do not tag an old contract that
is only mentioned. Leave both cells empty if you did not check the row.

Work from the top. The first 18 rows have full text. The rest are in a fixed order
that does not depend on the tags, so the first N rows are not a hand-picked sample.

## Getting the score

```
pip install ".[scripts]"
python scripts/eval_tags.py score
```

It uses only rows with both cells filled in, and prints who confirmed them. With no
such rows, it prints no score.

| Column | Meaning |
|---|---|
| right | the tagger and the person both chose the tag |
| extra | only the tagger chose it |
| missed | only the person chose it |
| precision | right / (right + extra) |
| recall | right / (right + missed) |

## What to keep in mind

- For 240 filings the log holds only the opening lines, up to about 300 characters.
  The script scores those separately. That number says nothing about whole filings.
- To get full text for them, scan the same weeks again into your own database, then
  score against it. Your labels stay valid, because they are about the filing:

  ```
  python scripts/run_weekly_scan.py --week 2026-W22 --execute
  python scripts/eval_tags.py score --db data/scans.db
  ```

- The person sees the machine's suggestion while labelling. That can pull labels
  towards the suggestion. Say so if you publish a score.
- The rules were written while looking at these same filings, and at those of 14 to
  18 December 2026. A fair test needs filings from other weeks. Scan those weeks, then
  make a second sheet:

  ```
  python scripts/eval_tags.py build --db data/scans.db --labels data/eval/new_weeks.csv
  python scripts/eval_tags.py score --db data/scans.db --labels data/eval/new_weeks.csv
  ```
