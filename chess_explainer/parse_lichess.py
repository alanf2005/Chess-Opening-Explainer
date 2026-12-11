"""Turn raw Lichess study PGNs into tagged text passages.

For every chapter it:
  1. assigns an opening family from the study or chapter name, or from the
     PGN Opening header (the ten target families in config/openings.json plus
     the other families in Lichess's opening table); chapters that name no
     opening, such as checkmate or tactics collections, are dropped;
  2. walks the move tree (main line and side variations) and collects every
     comment, stripping Lichess drawing/eval tags such as [%cal ...] and [%csl ...];
  3. groups consecutive comments into passages of roughly 60-220 words and
     records the move sequence where each passage starts.

Studies with too little commentary are dropped, since many studies are bare
move trees. Output: data/processed/lichess_passages.jsonl

Usage:
    python -m chess_explainer.parse_lichess
    python -m chess_explainer.parse_lichess --min-study-words 300
"""

import argparse
import logging
import re
from collections import Counter, defaultdict

import chess
import chess.pgn

from .common import PROCESSED_DIR, RAW_DIR, OpeningMatcher, normalize, word_count, write_jsonl
from .openings_table import GENERIC, slug, variation_display

# python-chess logs "illegal san" for broken moves in imported games; it keeps
# the chapter up to that point, so count these instead of printing them.
logging.getLogger("chess.pgn").setLevel(logging.CRITICAL)

TAG_RE = re.compile(r"\[%[^\]]*\]")
PASSAGE_MIN = 60      # flush a passage once it reaches this many words
PASSAGE_MAX = 220     # split single comments longer than this
TAIL_MIN = 15         # shorter leftovers get merged into the previous passage
MAX_PATH_PLIES = 40


# ------------------------------------------------------------ PGN helpers ---

def node_comments(node):
    """Comment list after a move (python-chess 2.x uses lists, 1.x a string)."""
    if hasattr(node, "comments"):
        return list(node.comments)
    return [node.comment] if getattr(node, "comment", "") else []


def node_starting_comments(node):
    if hasattr(node, "starting_comments"):
        return list(node.starting_comments)
    return [node.starting_comment] if getattr(node, "starting_comment", "") else []


def clean_comment(text):
    text = TAG_RE.sub(" ", text or "")
    return " ".join(text.split())


def mostly_latin(text):
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    return sum(c.isascii() for c in letters) / len(letters) >= 0.6


def format_path(path):
    """[(fullmove, is_white, san), ...] -> '1.e4 c5 2.Nf3 d6'"""
    out = []
    for i, (num, white, san) in enumerate(path[:MAX_PATH_PLIES]):
        if white:
            out.append(f"{num}.{san}")
        elif i == 0:
            out.append(f"{num}...{san}")
        else:
            out.append(san)
    if len(path) > MAX_PATH_PLIES:
        out.append("...")
    return " ".join(out)


def collect_comments(game):
    """Depth-first walk returning [(move_path, comment_text), ...] in reading order."""
    found = []
    for c in node_comments(game):
        found.append(([], c))

    def walk(node, board, path):
        for child in node.variations:
            san = board.san(child.move)
            step = path + [(board.fullmove_number, board.turn == chess.WHITE, san)]
            for c in node_starting_comments(child):
                found.append((path, c))
            board.push(child.move)
            for c in node_comments(child):
                found.append((step, c))
            walk(child, board, step)
            board.pop()

    walk(game, game.board(), [])
    cleaned = []
    for path, text in found:
        text = clean_comment(text)
        if text and mostly_latin(text):
            cleaned.append((path, text))
    return cleaned


def split_long(text, limit=PASSAGE_MAX):
    """Split an over-long comment at sentence boundaries."""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    chunks, cur = [], []
    for s in sentences:
        if cur and word_count(" ".join(cur + [s])) > limit:
            chunks.append(" ".join(cur))
            cur = []
        cur.append(s)
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def moves_between(prev, cur):
    """Moves played between two comments, so merged comments still read in order.
    Same line: the new moves, e.g. '3...Bf5 4.Nf3'. Branch to a side line:
    the side line from where it splits off, in parentheses, e.g. '(4.h4)'."""
    if cur[:len(prev)] == prev:
        return format_path(cur[len(prev):])
    common = 0
    while common < min(len(prev), len(cur)) and prev[common] == cur[common]:
        common += 1
    seg = format_path(cur[common:])
    return f"({seg})" if seg else ""


def group_passages(comments):
    """Merge consecutive short comments into passages, keeping the moves
    played between them in the text. Returns [(start_path, text, end_path)];
    end_path lets the display join neighbouring passages without losing moves."""
    passages, buf, buf_path, prev_path = [], [], None, None
    for path, text in comments:
        pieces = split_long(text) if word_count(text) > PASSAGE_MAX else [text]
        for piece in pieces:
            if not buf:
                buf_path = path
            else:
                between = moves_between(prev_path, path)
                if between:
                    buf.append(between)
            buf.append(piece)
            prev_path = path
            if word_count(" ".join(buf)) >= PASSAGE_MIN:
                passages.append((buf_path, " ".join(buf), prev_path))
                buf = []
    if buf:
        tail = " ".join(buf)
        if passages and word_count(tail) < TAIL_MIN:
            p_path, p_text, _ = passages[-1]
            passages[-1] = (p_path, p_text + " " + tail, prev_path)
        elif word_count(tail) >= TAIL_MIN:
            passages.append((buf_path, tail, prev_path))
    return passages


# ------------------------------------------------------------ main logic ---

def chapter_info(headers):
    event = headers.get("Event", "")
    study = headers.get("StudyName") or (event.split(": ", 1)[0] if ": " in event else event)
    chapter = headers.get("ChapterName") or (event.split(": ", 1)[1] if ": " in event else "")
    url = headers.get("ChapterURL") or headers.get("Site", "")
    m = re.search(r"/study/([A-Za-z0-9]+)(?:/([A-Za-z0-9]+))?", url)
    study_id = m.group(1) if m else re.sub(r"\W+", "_", study)[:40]
    chapter_id = (m.group(2) if m and m.group(2) else None) or re.sub(r"\W+", "_", chapter)[:40]
    return study, chapter, url, study_id, chapter_id


def parse_file(path, author, matcher, stats):
    chapters = []
    with open(path, encoding="utf-8", errors="replace") as f:
        while True:
            try:
                game = chess.pgn.read_game(f)
            except Exception as e:  # python-chess normally records errors instead of raising
                stats["parse_errors"] += 1
                print(f"    parse error in {path.name}, stopping this file: {e}")
                break
            if game is None:
                break
            stats["chapters_seen"] += 1
            if game.errors:
                stats["chapters_with_move_errors"] += 1
            h = game.headers
            study, chapter, url, study_id, chapter_id = chapter_info(h)
            opening = h.get("Opening", "")
            family = assign_family(matcher, study, chapter, opening)
            if family is None:
                stats["chapters_off_topic"] += 1
                continue
            variation = matcher.variation_for(family, chapter, opening, study)
            if variation is None and opening and matcher.family_for(opening) == family:
                variation = table_variation(opening)
            comments = collect_comments(game)
            chapters.append({
                "author": author, "study": study, "chapter": chapter, "url": url,
                "study_id": study_id, "chapter_id": chapter_id,
                "family": family, "variation": variation,
                "opening_header": opening, "eco": h.get("ECO", ""),
                "start_fen": game.board().fen(),
                "comments": comments,
                "comment_words": sum(word_count(t) for _, t in comments),
            })
    return chapters


def title_mentions(name, title):
    """True if a distinctive word of an opening name appears in a title, e.g.
    'Four Knights Game: Halloween Gambit' and the study 'The Halloween Gambit!'."""
    t = normalize(title)
    return any(len(w) >= 4 and w not in GENERIC and f" {w} " in t for w in normalize(name).split())


def assign_family(matcher, study, chapter, opening):
    """Family from the study or chapter title first. Otherwise use Lichess's
    Opening header: accepted for the ten target families, and for other
    openings only if the title mentions the opening (so a checkmate puzzle that
    happens to start 1.e4 e5 is not filed under King's Pawn Game)."""
    family = matcher.family_for(study, chapter)
    if family is None and opening:
        fam = matcher.family_for(opening)
        if fam and (matcher.is_target(fam) or title_mentions(opening, f"{study} {chapter}")):
            family = fam
    return family


def table_variation(name):
    var = variation_display(name)
    return slug(var) if var else None


def epd_after(start_fen, path):
    """Board position (EPD) where a passage starts, for position search."""
    board = chess.Board(start_fen)
    try:
        for _, _, san in path:
            board.push_san(san)
    except ValueError:
        return None
    return board.epd()


def build_passages(chapters, matcher, min_study_words, min_chapter_words, stats):
    by_study = defaultdict(list)
    for ch in chapters:
        by_study[(ch["author"], ch["study_id"])].append(ch)

    rows = []
    for (author, study_id), chs in by_study.items():
        study_words = sum(c["comment_words"] for c in chs)
        if study_words < min_study_words:
            stats["studies_too_thin"] += 1
            continue
        stats["studies_kept"] += 1
        for ch in chs:
            if ch["comment_words"] < min_chapter_words:
                stats["chapters_too_thin"] += 1
                continue
            stats["chapters_kept"] += 1
            for n, (path, text, end_path) in enumerate(group_passages(ch["comments"])):
                rows.append({
                    "id": f"lichess:{ch['study_id']}:{ch['chapter_id']}:{n}",
                    "source": "lichess",
                    "family": ch["family"],
                    "family_name": matcher.family_name(ch["family"]),
                    "variation": ch["variation"],
                    "title": ch["study"],
                    "section": ch["chapter"],
                    "author": author,
                    "url": ch["url"],
                    "moves": format_path(path),
                    # full move paths (fullmove, white_to_move, san) where the
                    # passage starts and ends, used to join neighbours for display
                    "line_start": [list(m) for m in path],
                    "line_end": [list(m) for m in end_path],
                    "eco": ch["eco"],
                    "epd": epd_after(ch["start_fen"], path),
                    # set-up position the chapter starts from (only when it is
                    # not the normal starting position)
                    "start_epd": (chess.Board(ch["start_fen"]).epd()
                                  if ch["start_fen"] != chess.STARTING_FEN else None),
                    "text": text,
                    "n_words": word_count(text),
                })
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-study-words", type=int, default=150,
                    help="drop studies whose on-topic chapters have fewer comment words than this")
    ap.add_argument("--min-chapter-words", type=int, default=25,
                    help="drop individual chapters with fewer comment words than this")
    args = ap.parse_args()

    matcher = OpeningMatcher()
    stats = Counter()
    raw_dir = RAW_DIR / "lichess"
    files = sorted(p for p in raw_dir.glob("*.pgn"))
    if not files:
        raise SystemExit(f"No PGN files in {raw_dir}. Run fetch_lichess first.")

    chapters = []
    for path in files:
        author = path.stem
        got = parse_file(path, author, matcher, stats)
        print(f"  {author}: {len(got)} on-topic chapters")
        chapters.extend(got)

    rows = build_passages(chapters, matcher, args.min_study_words, args.min_chapter_words, stats)
    out = PROCESSED_DIR / "lichess_passages.jsonl"
    write_jsonl(out, rows)

    fam = Counter(r["family"] for r in rows)
    print(f"\nChapters seen {stats['chapters_seen']}, off-topic {stats['chapters_off_topic']}, "
          f"parse errors {stats['parse_errors']}, chapters with a broken move (kept up to it) "
          f"{stats['chapters_with_move_errors']}")
    print(f"Studies kept {stats['studies_kept']}, dropped as too thin {stats['studies_too_thin']}")
    print(f"Chapters kept {stats['chapters_kept']}, dropped as too thin {stats['chapters_too_thin']}")
    print(f"Wrote {len(rows)} passages to {out}")
    for k, v in fam.most_common():
        print(f"  {k:15s} {v}")


if __name__ == "__main__":
    main()
