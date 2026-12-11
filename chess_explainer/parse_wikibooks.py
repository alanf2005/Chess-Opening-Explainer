"""Turn the downloaded Wikibooks 'Chess Opening Theory' pages into passages.

For each page:
  1. the move sequence is read from the page title ('.../1. e4/1...c5/2. Nf3')
     and replayed with python-chess, giving the exact position;
  2. the opening is named from Lichess's opening table by position, and mapped
     to a family (a target family or another table family);
  3. tables, references and templates (board diagrams etc.) are removed, the
     page is split at its section headings, reference-style sections and stub
     notices are dropped, and the text is packed into passages of <= ~200 words.

Output: data/processed/wikibooks_passages.jsonl

Usage:
    python -m chess_explainer.parse_wikibooks
"""

import re
from collections import Counter
from urllib.parse import quote

import chess
import mwparserfromhell

from .common import PROCESSED_DIR, RAW_DIR, OpeningMatcher, read_jsonl, word_count, write_jsonl
from .openings_table import classify_moves, slug, variation_display
from .parse_lichess import format_path
from .parse_wikipedia import pack

PREFIX = "Chess Opening Theory/"
HEADING_RE = re.compile(r"^(={1,6})\s*(.*?)\s*\1\s*$")
SEG_RE = re.compile(r"^\s*(\d+)\s*(?:\.\s*\.\s*\.|\.|…)\s*(\S+?)\s*$")
SKIP_SECTION_WORDS = ("reference", "theory table", "statistic", "see also", "external link",
                      "further reading", "notes", "sources", "bibliography", "all possible", "footnote")
BOILERPLATE = re.compile(r"\b(stub|you can help|help wikibooks|this page (?:is|needs|has)|expand this|"
                         r"wikibooks|edit this page|please add)\b", re.I)


def title_to_sans(title):
    """'Chess Opening Theory/1. e4/1...c5' -> ['e4', 'c5'], or None if any part
    of the title is not a move (e.g. an index or appendix page)."""
    if not title.startswith(PREFIX):
        return None
    sans = []
    for seg in title[len(PREFIX):].split("/"):
        m = SEG_RE.match(seg)
        if not m:
            return None
        sans.append(m.group(2))
    return sans


def clean_wikitext(text):
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"<ref[^>/]*/>", " ", text)
    text = re.sub(r"<ref[^>]*>.*?</ref>", " ", text, flags=re.S)
    text = re.sub(r"<references\s*/?>", " ", text)
    text = re.sub(r"<gallery.*?</gallery>", " ", text, flags=re.S)
    # tables: remove innermost {| ... |} repeatedly to handle nesting
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"\{\|(?:(?!\{\|).)*?\|\}", " ", text, flags=re.S)
    return text


def sections(wikitext):
    path, body = ["Introduction"], []
    for line in wikitext.splitlines():
        m = HEADING_RE.match(line.strip())
        if m:
            if body:
                yield list(path), "\n".join(body)
            depth = max(len(m.group(1)) - 2, 0)
            path = path[:depth] + [m.group(2)]
            body = []
        else:
            body.append(line)
    if body:
        yield list(path), "\n".join(body)


def to_paragraphs(body):
    plain = mwparserfromhell.parse(body).strip_code(normalize=True, collapse=True)
    plain = re.sub(r"'{2,}", "", plain)
    paras = []
    for line in plain.splitlines():
        line = re.sub(r"^[*#:;]+\s*", "", line).strip()
        line = " ".join(line.split())
        if not line or BOILERPLATE.search(line):
            continue
        if not re.search(r"[A-Za-z]{3}", line):
            continue
        paras.append(line)
    return paras


def page_url(title):
    return "https://en.wikibooks.org/wiki/" + quote(title.replace(" ", "_"), safe="/'(),._-")


def main():
    raw = RAW_DIR / "wikibooks" / "pages.jsonl"
    if not raw.exists():
        raise SystemExit("No Wikibooks pages cached. Run fetch_wikibooks first.")
    matcher = OpeningMatcher()
    stats = Counter()
    rows = []
    for page in read_jsonl(raw):
        stats["pages"] += 1
        sans = title_to_sans(page["title"])
        if not sans:
            stats["not_a_move_page"] += 1
            continue
        try:
            eco, name, boards = classify_moves(sans)
        except ValueError:
            stats["illegal_move_in_title"] += 1
            continue
        family = matcher.family_for(name) if name else None
        if family is None:
            stats["no_opening_name"] += 1
            continue
        variation = matcher.variation_for(family, name)
        if variation is None and variation_display(name):
            variation = slug(variation_display(name))

        # move path as (fullmove, is_white, san) for consistent formatting
        path = []
        for b, san in zip(boards[:-1], sans):
            path.append((b.fullmove_number, b.turn == chess.WHITE, san))

        wikitext = clean_wikitext(page["wikitext"])
        n = 0
        for heading_path, body in sections(wikitext):
            if any(w in heading_path[0].lower() for w in SKIP_SECTION_WORDS):
                continue
            for chunk in pack(to_paragraphs(body)):
                rows.append({
                    "id": f"wikibooks:{page['pageid']}:{n}",
                    "source": "wikibooks",
                    "family": family,
                    "family_name": matcher.family_name(family),
                    "variation": variation,
                    "title": name,
                    "section": " > ".join(heading_path),
                    "author": "Wikibooks contributors",
                    "url": page_url(page["title"]),
                    "moves": format_path(path),
                    "eco": eco or "",
                    "epd": boards[-1].epd(),
                    "text": chunk,
                    "n_words": word_count(chunk),
                })
                n += 1
        stats["pages_with_text" if n else "pages_without_prose"] += 1

    out = PROCESSED_DIR / "wikibooks_passages.jsonl"
    write_jsonl(out, rows)
    print(f"Pages {stats['pages']}: with prose {stats['pages_with_text']}, no prose (stub/table only) "
          f"{stats['pages_without_prose']}, not a move page {stats['not_a_move_page']}, "
          f"illegal move {stats['illegal_move_in_title']}, unnamed position {stats['no_opening_name']}")
    print(f"Wrote {len(rows)} passages to {out}")
    for k, v in Counter(r["family"] for r in rows).most_common(15):
        print(f"  {k:25s} {v}")


if __name__ == "__main__":
    main()
