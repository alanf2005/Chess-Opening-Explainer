"""Merge Lichess and Wikipedia passages into one corpus file.

Removes exact and near-exact duplicates (the same comment often appears in
several chapters of a study), adds a short 'context' string (family,
variation, title, section) that retrieval can index alongside the text, and
writes summary statistics.

Output: data/corpus.jsonl and data/corpus_stats.json

Usage:
    python -m chess_explainer.build_corpus
"""

import hashlib
import json
from collections import Counter

from .common import DATA_DIR, PROCESSED_DIR, normalize, read_jsonl, write_jsonl

SOURCES = ["lichess_passages.jsonl", "wikipedia_passages.jsonl", "wikibooks_passages.jsonl",
           "stackexchange_passages.jsonl"]


def fingerprint(text):
    return hashlib.sha1(normalize(text).encode()).hexdigest()


def main():
    rows = []
    for name in SOURCES:
        path = PROCESSED_DIR / name
        if path.exists():
            got = read_jsonl(path)
            print(f"  {name}: {len(got)} passages")
            rows.extend(got)
        else:
            print(f"  {name}: not found (skipped)")
    if not rows:
        raise SystemExit("No processed passages. Run the parse_* scripts first.")

    seen, corpus, dupes = set(), [], 0
    for r in rows:
        fp = fingerprint(r["text"])
        if fp in seen:
            dupes += 1
            continue
        seen.add(fp)
        variation = (r.get("variation") or "").replace("_", " ")
        r["context"] = " | ".join(x for x in [r["family_name"], variation, r["title"], r["section"]] if x)
        corpus.append(r)

    write_jsonl(DATA_DIR / "corpus.jsonl", corpus)

    stats = {
        "passages": len(corpus),
        "duplicates_removed": dupes,
        "total_words": sum(r["n_words"] for r in corpus),
        "by_source": dict(Counter(r["source"] for r in corpus)),
        "by_family": dict(Counter(r["family"] for r in corpus).most_common()),
        "by_family_and_source": {},
        "lichess_authors": dict(Counter(r["author"] for r in corpus if r["source"] == "lichess").most_common()),
    }
    for r in corpus:
        stats["by_family_and_source"].setdefault(r["family"], Counter())[r["source"]] += 1
    stats["by_family_and_source"] = {k: dict(v) for k, v in stats["by_family_and_source"].items()}
    with open(DATA_DIR / "corpus_stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)

    print(f"\nCorpus: {stats['passages']} passages, {stats['total_words']:,} words "
          f"({dupes} duplicates removed) -> data/corpus.jsonl")
    from .common import OpeningMatcher
    targets = OpeningMatcher(include_extras=False).targets
    srcs = ["lichess", "wikipedia", "wikibooks", "stackexchange"]
    print(f"{'family':25s}" + "".join(f"{x:>14s}" for x in srcs))
    fams = stats["by_family_and_source"]
    for fam in sorted(fams, key=lambda f: (f not in targets and f != "general", -sum(fams[f].values()))):
        if fam in targets or fam == "general":
            print(f"{fam:25s}" + "".join(f"{fams[fam].get(x, 0):>14d}" for x in srcs))
    others = [f for f in fams if f not in targets and f != "general"]
    if others:
        tot = Counter()
        for f in others:
            tot.update(fams[f])
        print(f"{'+ ' + str(len(others)) + ' other openings':25s}" + "".join(f"{tot.get(x, 0):>14d}" for x in srcs))
    thin = [f for f in targets if sum(fams.get(f, {}).values()) < 20]
    if thin:
        print(f"\nThin coverage (<20 passages): {', '.join(thin)}. Consider adding authors or pages.")


if __name__ == "__main__":
    main()
