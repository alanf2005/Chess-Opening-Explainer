import argparse
import csv
from pathlib import Path

from .common import ROOT, load_json
from .retrieval import METHODS, Searcher

EVAL_DIR = ROOT / "eval"
JUDGMENTS = EVAL_DIR / "judgments.csv"
FIELDS = ["query_id", "query", "doc_id", "relevance", "family", "variation", "title", "section", "moves", "text"]


def load_judgments(path=JUDGMENTS):
    """Returns {(query_id, doc_id): row} for every row in the file."""
    if not Path(path).exists():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {(r["query_id"], r["doc_id"]): r for r in csv.DictReader(f)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--depth", type=int, default=5, help="top-N passages per method to pool")
    args = ap.parse_args()

    queries = load_json(EVAL_DIR / "queries.json")["queries"]
    existing = load_judgments()
    searcher = Searcher()

    rows, new = [], 0
    for q in queries:
        pool = {}
        for m in METHODS:
            for r in searcher.search(q["query"], m, k=args.depth):
                pool[r["id"]] = r
        for doc_id in sorted(pool):
            key = (q["id"], doc_id)
            if key in existing:
                row = existing[key]
                row["query"] = q["query"]
            else:
                d = pool[doc_id]
                row = {"query_id": q["id"], "query": q["query"], "doc_id": doc_id, "relevance": "",
                       "family": d["family"], "variation": d.get("variation") or "",
                       "title": d["title"], "section": d["section"], "moves": d.get("moves", ""),
                       "text": d["text"]}
                new += 1
            rows.append(row)
        print(f"  {q['id']}: {len(pool)} passages in pool")

    # keep labels for passages that dropped out of the pool (e.g. after tuning)
    pooled = {(r["query_id"], r["doc_id"]) for r in rows}
    rows += [r for k, r in existing.items() if k not in pooled and r.get("relevance", "").strip()]

    # utf-8-sig so Excel on Windows shows accents and dashes correctly
    with open(JUDGMENTS, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    todo = sum(1 for r in rows if not str(r.get("relevance", "")).strip())
    print(f"\nWrote {len(rows)} rows ({new} new) to {JUDGMENTS}")
    print(f"{todo} rows still need a relevance label (2 / 1 / 0).")


if __name__ == "__main__":
    main()
