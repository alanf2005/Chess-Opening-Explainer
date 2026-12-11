"""Turn downloaded Chess Stack Exchange answers into passages.

A question is relevant if its title or tags name an opening (same matcher as
the other sources), or its tags are about strategy or plans (e.g. 'opening',
'strategy', 'middlegame', 'pawn-structure'). Endgame, rules, ratings, engines
and puzzle questions are left out. For each relevant question, answers with a
score of at least --min-score (default 1) are kept: voting is a free quality
filter. Answer HTML is converted to plain text and packed into passages of at
most ~200 words; all passages of one answer form one section in the results.

Output: data/processed/stackexchange_passages.jsonl

Usage:
    python -m chess_explainer.parse_stackexchange
    python -m chess_explainer.parse_stackexchange --min-score 2
"""

import argparse
import html
import re
from collections import Counter
from html.parser import HTMLParser

from .common import PROCESSED_DIR, RAW_DIR, OpeningMatcher, read_jsonl, word_count, write_jsonl
from .parse_wikipedia import pack

# Tag fragments that mark a question as being about openings or plans.
RELEVANT_TAG_WORDS = ("opening", "strateg", "middlegame", "middle-game", "pawn-structure", "positional",
                      "plan", "gambit", "defense", "defence", "attack", "variation", "repertoire")
# Tags that mark a question as off-topic for this project even if a word above matches.
EXCLUDED_TAGS = {"rules", "rating", "elo", "chess-engines", "engine", "computer-chess", "puzzle", "problem",
                 "chess-problems", "tournament", "history", "endgame", "endgames", "tablebase", "notation",
                 "software", "online-chess", "fide", "time-control", "draw", "stalemate", "variants"}

_MATCHER = None


def matcher():
    global _MATCHER
    if _MATCHER is None:
        _MATCHER = OpeningMatcher()
    return _MATCHER


def question_family(q):
    title = html.unescape(q.get("title", ""))
    tags = " ".join(t.replace("-", " ") for t in q.get("tags", []))
    return matcher().family_for(title, tags)


def is_relevant(q):
    tags = set(q.get("tags", []))
    if question_family(q):
        return True
    if tags & EXCLUDED_TAGS:
        return False
    return any(w in t for t in tags for w in RELEVANT_TAG_WORDS)


class _Text(HTMLParser):
    """Minimal HTML -> text: block tags become line breaks, images are dropped."""
    BLOCK = {"p", "br", "li", "ul", "ol", "pre", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "div", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        self.out.append(data)


def html_to_paragraphs(body):
    p = _Text()
    p.feed(body or "")
    text = "".join(p.out)
    paras = []
    for line in text.split("\n"):
        line = " ".join(line.split())
        if line and re.search(r"[A-Za-z]{3}", line):
            paras.append(line)
    return paras


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-score", type=int, default=1, help="keep answers with at least this many votes")
    args = ap.parse_args()

    raw = RAW_DIR / "stackexchange"
    qpath, apath = raw / "questions.jsonl", raw / "answers.jsonl"
    if not apath.exists():
        raise SystemExit("No Stack Exchange answers cached. Run fetch_stackexchange first.")
    questions = {q["question_id"]: q for q in read_jsonl(qpath)}
    m = matcher()
    stats = Counter()
    rows = []
    for a in read_jsonl(apath):
        stats["answers"] += 1
        q = questions.get(a["question_id"])
        if q is None or not is_relevant(q):
            stats["off_topic"] += 1
            continue
        if a.get("score", 0) < args.min_score:
            stats["low_score"] += 1
            continue
        family = question_family(q) or "general"
        title = html.unescape(q["title"])
        variation = m.variation_for(family, title)
        author = html.unescape((a.get("owner") or {}).get("display_name", "anonymous"))
        section = f"Answer by {author}" + (" (accepted)" if a.get("is_accepted") else "")
        chunks = pack(html_to_paragraphs(a.get("body", "")))
        if not chunks:
            stats["too_short"] += 1
            continue
        stats["kept"] += 1
        for n, chunk in enumerate(chunks):
            rows.append({
                "id": f"stackexchange:{a['answer_id']}:{n}",
                "source": "stackexchange",
                "family": family,
                "family_name": m.family_name(family),
                "variation": variation,
                "title": title,
                "section": section,
                "author": author,
                "url": f"https://chess.stackexchange.com/a/{a['answer_id']}",
                "moves": "",
                "eco": "",
                "text": chunk,
                "n_words": word_count(chunk),
                "score_votes": a.get("score", 0),
                "tags": q.get("tags", []),
            })

    out = PROCESSED_DIR / "stackexchange_passages.jsonl"
    write_jsonl(out, rows)
    print(f"Answers {stats['answers']}: kept {stats['kept']}, off-topic {stats['off_topic']}, "
          f"score below {args.min_score} {stats['low_score']}, too short {stats['too_short']}")
    print(f"Wrote {len(rows)} passages to {out}")
    for k, v in Counter(r["family"] for r in rows).most_common(15):
        print(f"  {k:25s} {v}")


if __name__ == "__main__":
    main()
