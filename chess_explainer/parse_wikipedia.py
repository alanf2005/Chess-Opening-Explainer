"""Split cached Wikipedia articles into section-tagged passages.

Each article is cut at its == Section == headings; reference-style sections
(See also, References, ...) are dropped; long sections are packed paragraph by
paragraph into passages of at most ~200 words. A passage's variation comes
from its section heading when it names one (e.g. 'Najdorf Variation'),
otherwise from the page's default in config/wikipedia_pages.json.

Output: data/processed/wikipedia_passages.jsonl

Usage:
    python -m chess_explainer.parse_wikipedia
"""

import re
from collections import Counter

from .common import CONFIG_DIR, PROCESSED_DIR, RAW_DIR, OpeningMatcher, load_json, word_count, write_jsonl

HEADING_RE = re.compile(r"^(={2,6})\s*(.*?)\s*\1\s*$")
SKIP_SECTIONS = {
    "see also", "references", "notes", "further reading", "external links",
    "bibliography", "sources", "citations", "footnotes", "notes and references",
}
MAX_WORDS = 200
MIN_WORDS = 25


def sections(extract):
    """Yield (heading_path, paragraphs) for each section of a TextExtracts article."""
    path = ["Introduction"]
    paras = []
    for line in extract.splitlines():
        m = HEADING_RE.match(line)
        if m:
            if paras:
                yield list(path), paras
            depth = len(m.group(1)) - 2          # == H2 == -> 0, === H3 === -> 1
            path = path[:depth] + [m.group(2)]
            paras = []
        elif line.strip():
            paras.append(line.strip())
    if paras:
        yield list(path), paras


def pack(paragraphs):
    """Greedy-pack paragraphs into chunks of at most MAX_WORDS words."""
    chunks, cur = [], []
    for p in paragraphs:
        if word_count(p) > MAX_WORDS:            # very long paragraph: split by sentence
            if cur:
                chunks.append(" ".join(cur)); cur = []
            sent_buf = []
            for s in re.split(r"(?<=[.!?])\s+", p):
                if sent_buf and word_count(" ".join(sent_buf + [s])) > MAX_WORDS:
                    chunks.append(" ".join(sent_buf)); sent_buf = []
                sent_buf.append(s)
            if sent_buf:
                chunks.append(" ".join(sent_buf))
            continue
        if cur and word_count(" ".join(cur + [p])) > MAX_WORDS:
            chunks.append(" ".join(cur)); cur = []
        cur.append(p)
    if cur:
        chunks.append(" ".join(cur))
    # merge a too-short trailing chunk into its neighbour
    if len(chunks) > 1 and word_count(chunks[-1]) < MIN_WORDS:
        tail = chunks.pop()
        chunks[-1] = chunks[-1] + " " + tail
    return [c for c in chunks if word_count(c) >= MIN_WORDS]


def main():
    matcher = OpeningMatcher()
    current_cfg = {p["title"]: p for p in load_json(CONFIG_DIR / "wikipedia_pages.json")["pages"]}
    files = sorted((RAW_DIR / "wikipedia").glob("*.json"))
    if not files:
        raise SystemExit("No Wikipedia pages cached. Run fetch_wikipedia first.")

    rows = []
    seen_titles = set()
    for path in files:
        page = load_json(path)
        # Only parse pages still listed in the config, and each resolved
        # article once (two titles can redirect to the same page).
        if page["requested_title"] not in current_cfg:
            print(f"  skip {page['requested_title']} (no longer in config)")
            continue
        if page["title"] in seen_titles:
            print(f"  skip {page['requested_title']} (duplicate of {page['title']})")
            continue
        seen_titles.add(page["title"])
        cfg = current_cfg[page["requested_title"]]
        family = cfg.get("family", "general")
        default_var = cfg.get("variation")
        if family == "auto":   # let the opening matcher name it from the title
            family = matcher.family_for(page["title"], page["requested_title"]) or "general"
            default_var = default_var or matcher.variation_for(family, page["title"])
        n = 0
        for heading_path, paras in sections(page["extract"]):
            if heading_path[0].lower() in SKIP_SECTIONS:
                continue
            section = " > ".join(heading_path)
            variation = matcher.variation_for(family, *reversed(heading_path)) or default_var
            for chunk in pack(paras):
                rows.append({
                    "id": f"wikipedia:{page['pageid']}:{n}",
                    "source": "wikipedia",
                    "family": family,
                    "family_name": matcher.family_name(family),
                    "variation": variation,
                    "title": page["title"],
                    "section": section,
                    "author": "Wikipedia contributors",
                    "url": page["url"],
                    "moves": "",
                    "eco": "",
                    "text": chunk,
                    "n_words": word_count(chunk),
                    "concept": bool(cfg.get("concept")),
                })
                n += 1
        print(f"  {page['title']}: {n} passages")

    out = PROCESSED_DIR / "wikipedia_passages.jsonl"
    write_jsonl(out, rows)
    print(f"\nWrote {len(rows)} passages to {out}")
    for k, v in Counter(r["family"] for r in rows).most_common():
        print(f"  {k:15s} {v}")


if __name__ == "__main__":
    main()
