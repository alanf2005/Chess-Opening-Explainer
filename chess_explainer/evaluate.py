import argparse
import csv
import math
import random

from .common import load_json
from .make_pool import EVAL_DIR, load_judgments
from .retrieval import METHODS, Searcher

BASELINE = "bm25"
K = 10


def qrels_from_judgments():
    qrels = {}
    for (qid, doc_id), row in load_judgments().items():
        label = str(row.get("relevance", "")).strip()
        if label in ("0", "1", "2"):
            qrels.setdefault(qid, {})[doc_id] = int(label)
    return qrels


def metrics(ranked_ids, judged):
    rels = [judged.get(d, 0) for d in ranked_ids[:K]]
    binary = [1 if r > 0 else 0 for r in rels]
    n_rel = sum(1 for v in judged.values() if v > 0)

    hits, ap = 0, 0.0
    for i, b in enumerate(binary, 1):
        if b:
            hits += 1
            ap += hits / i
    ap = ap / n_rel if n_rel else 0.0
    rr = next((1 / i for i, b in enumerate(binary, 1) if b), 0.0)

    dcg = sum((2 ** r - 1) / math.log2(i + 1) for i, r in enumerate(rels, 1))
    ideal = sorted(judged.values(), reverse=True)[:K]
    idcg = sum((2 ** r - 1) / math.log2(i + 1) for i, r in enumerate(ideal, 1))
    return {
        "P@5": sum(binary[:5]) / 5,
        "P@10": sum(binary) / K,
        "MAP": ap,
        "MRR": rr,
        "nDCG@10": dcg / idcg if idcg else 0.0,
        "judged@10": sum(1 for d in ranked_ids[:K] if d in judged) / K,
    }


def randomization_test(a, b, trials=10000, seed=0):
    """Two-sided paired randomization test on per-query scores a vs b."""
    rng = random.Random(seed)
    diffs = [x - y for x, y in zip(a, b)]
    observed = abs(sum(diffs))
    hits = 0
    for _ in range(trials):
        if abs(sum(d if rng.random() < 0.5 else -d for d in diffs)) >= observed - 1e-12:
            hits += 1
    return hits / trials


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--methods", nargs="*", default=METHODS)
    ap.add_argument("--baseline", default=BASELINE,
                    help="method the p-values compare against (default: bm25)")
    args = ap.parse_args()
    baseline = args.baseline

    queries = load_json(EVAL_DIR / "queries.json")["queries"]
    qrels = qrels_from_judgments()
    usable = [q for q in queries if any(v > 0 for v in qrels.get(q["id"], {}).values())]
    skipped = [q["id"] for q in queries if q not in usable]
    if not usable:
        raise SystemExit("No query has a passage labelled 1 or 2 yet. Label eval/judgments.csv first.")
    if skipped:
        print(f"Skipping queries with no relevant labels yet: {', '.join(skipped)}")

    searcher = Searcher()
    per_query, summary = [], {}
    for m in args.methods:
        rows = []
        for q in usable:
            ranked = [r["id"] for r in searcher.search(q["query"], m, k=K)]
            row = {"method": m, "query_id": q["id"], **metrics(ranked, qrels[q["id"]])}
            rows.append(row)
        per_query += rows
        summary[m] = {k: sum(r[k] for r in rows) / len(rows) for k in rows[0] if k not in ("method", "query_id")}
        summary[m]["_rows"] = rows

    names = ["P@5", "P@10", "MAP", "MRR", "nDCG@10", "judged@10"]
    base_rows = summary.get(baseline, {}).get("_rows")
    lines = [f"Evaluated on {len(usable)} queries ({sum(len(v) for v in qrels.values())} judgments). "
             f"p-values: paired randomization test against `{baseline}`.", "",
             "| method | " + " | ".join(names) + " | p (MAP) | p (nDCG@10) |",
             "|---|" + "---|" * (len(names) + 2)]
    for m in args.methods:
        s = summary[m]
        if base_rows and m != baseline:
            p_map = randomization_test([r["MAP"] for r in s["_rows"]], [r["MAP"] for r in base_rows])
            p_ndcg = randomization_test([r["nDCG@10"] for r in s["_rows"]], [r["nDCG@10"] for r in base_rows])
            ps = f"{p_map:.3f} | {p_ndcg:.3f}"
        else:
            ps = "- | -"
        lines.append(f"| {m} | " + " | ".join(f"{s[n]:.3f}" for n in names) + f" | {ps} |")

    report = "\n".join(lines)
    print("\n" + report)
    out_name = "results.md" if baseline == BASELINE else f"results_vs_{baseline.replace('+', '_')}.md"
    (EVAL_DIR / out_name).write_text(report + "\n", encoding="utf-8")
    with open(EVAL_DIR / "results_per_query.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["method", "query_id"] + names)
        w.writeheader()
        for r in per_query:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
    print(f"\nSaved {EVAL_DIR / out_name} and results_per_query.csv")
    low = [m for m in args.methods if summary[m]["judged@10"] < 0.7]
    if low:
        print(f"Note: judged@10 is below 0.7 for {', '.join(low)}. Run make_pool --depth 10 and label "
              f"the new rows for fairer numbers.")


if __name__ == "__main__":
    main()
