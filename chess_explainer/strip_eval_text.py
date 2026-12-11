"""Remove passage text from the evaluation files before publishing them.

eval/judgments.csv and the spot-check files carry each judged passage's text
to make judging easier. The evaluation only needs query ids, passage ids and
labels, and Lichess study text belongs to its authors, so this command blanks
the 'text' column in these files (titles and sections are kept). The passages
can always be looked up by id in data/corpus.jsonl after building the corpus,
and make_pool fills in text again for any new rows it adds.

    python -m chess_explainer.strip_eval_text
"""

import csv

from .make_pool import EVAL_DIR


def strip(path):
    if not path.exists():
        print(f"  {path.name}: not found, skipped")
        return
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return
    fields = list(rows[0].keys())
    n = 0
    for r in rows:
        if r.get("text"):
            r["text"] = ""
            n += 1
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"  {path.name}: removed text from {n} of {len(rows)} rows")


def main():
    for name in ("judgments.csv", "spot_check.csv", "spot_check2.csv"):
        strip(EVAL_DIR / name)
    print("Labels and ids are unchanged; evaluate and agreement still work.")


if __name__ == "__main__":
    main()
