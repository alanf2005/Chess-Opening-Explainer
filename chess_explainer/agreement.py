"""Agreement between the AI relevance labels and the author's spot-check.

eval/spot_check.csv (and eval/spot_check2.csv, a second sample drawn from the
newer labels) hold random samples of judged passages (stratified by label)
with the AI's label in 'ai_label'. The author fills 'your_label'
(2 / 1 / 0) without changing anything else. This script reports exact
agreement, agreement on relevant-vs-not, and Cohen's kappa for both, per
sample and combined, and writes eval/agreement.md.

    python -m chess_explainer.agreement
"""

import csv
from collections import Counter

from .make_pool import EVAL_DIR


def cohen_kappa(a, b):
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(a) | set(b)) / (n * n)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def measures(rows):
    ai = [int(r["ai_label"]) for r in rows]
    you = [int(r["your_label"]) for r in rows]
    ai_bin = [int(x > 0) for x in ai]
    you_bin = [int(x > 0) for x in you]
    return {
        "n": len(rows),
        "exact": sum(x == y for x, y in zip(ai, you)) / len(rows),
        "kappa": cohen_kappa(ai, you),
        "binary": sum(x == y for x, y in zip(ai_bin, you_bin)) / len(rows),
        "kappa_bin": cohen_kappa(ai_bin, you_bin),
        "ai_higher": sum(x > y for x, y in zip(ai, you)),
        "author_higher": sum(x < y for x, y in zip(ai, you)),
    }


def load(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [r for r in csv.DictReader(f) if r.get("your_label", "").strip() in ("0", "1", "2")]


def main():
    samples = [("spot_check.csv", "sample 1 (first 337 labels)"),
               ("spot_check2.csv", "sample 2 (150 newer labels, mostly Stack Exchange)")]
    groups = [(desc, load(EVAL_DIR / name)) for name, desc in samples]
    groups = [(d, rows) for d, rows in groups if rows]
    if not groups:
        raise SystemExit(f"No spot-check rows with 'your_label' filled in under {EVAL_DIR}.")
    if len(groups) > 1:
        groups.append(("all samples combined", [r for _, rows in groups for r in rows]))

    lines = ["Agreement between the AI relevance labels and the author's labels.", "",
             "| sample | n | exact (0/1/2) | kappa | relevant vs not | kappa | AI higher | author higher |",
             "|---|---|---|---|---|---|---|---|"]
    for desc, rows in groups:
        m = measures(rows)
        lines.append(f"| {desc} | {m['n']} | {m['exact']:.1%} | {m['kappa']:.2f} | {m['binary']:.1%} | "
                     f"{m['kappa_bin']:.2f} | {m['ai_higher']} | {m['author_higher']} |")
    disagree = [r for _, rows in groups[: len(samples)] for r in rows if r["ai_label"] != r["your_label"]]
    if disagree:
        lines += ["", "Disagreements (query: passage, AI label -> author label):"]
        lines += [f"- {r['query_id']}: {r['doc_id']}, {r['ai_label']} -> {r['your_label']}" for r in disagree]
    report = "\n".join(lines)
    print(report)
    (EVAL_DIR / "agreement.md").write_text(report + "\n", encoding="utf-8")
    print(f"\nSaved {EVAL_DIR / 'agreement.md'}")


if __name__ == "__main__":
    main()
