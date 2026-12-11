"""Lookups against Lichess's open opening-name table (resources/chess_openings.tsv).

The table (github.com/lichess-org/chess-openings, CC0 public domain) lists about
3,900 named lines such as "Sicilian Defense: Najdorf Variation" with their moves.
It is used to:
  - name the opening reached by a move sequence, matching by position so
    transpositions are recognized (classify);
  - turn the ~150 opening families in the table into extra families for the
    matcher, so openings beyond the ten target families can be tagged too.
"""

import csv
import re
from functools import lru_cache

import chess

from .common import ROOT, normalize

TABLE = ROOT / "resources" / "chess_openings.tsv"

# Words too common to identify a family on their own.
GENERIC = {
    "game", "defense", "defence", "opening", "attack", "gambit", "system", "variation",
    "accepted", "declined", "countergambit", "kings", "queens", "pawn", "pawns", "indian",
    "with", "the", "four", "three", "two", "knights", "knight", "bishops", "bishop", "center",
    "centre", "modern", "old", "new", "english", "french", "scandinavian", "italian", "spanish",
    "classical", "irregular", "accelerated", "advance", "exchange", "closed", "open", "main",
    "line", "symmetrical", "reversed", "fianchetto", "early", "rare", "normal", "semi",
}


def family_display(name):
    """'King's Gambit Accepted: Fischer Defense' -> "King's Gambit"."""
    fam = name.split(":")[0].split(",")[0].strip()
    fam = re.sub(r"\s+(Accepted|Declined)$", "", fam)
    return fam


def slug(text):
    return "_".join(normalize(text).split())


def variation_display(name):
    """'Sicilian Defense: Najdorf Variation, English Attack' -> 'Najdorf Variation'."""
    if ":" not in name:
        return None
    return name.split(":", 1)[1].split(",")[0].strip() or None


@lru_cache(maxsize=1)
def load_table():
    """Returns {epd: (eco, name, ply_count)} keeping the most specific name per position."""
    by_epd = {}
    with open(TABLE, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            board = chess.Board()
            ok = True
            for tok in row["pgn"].split():
                if tok.endswith("."):
                    continue
                tok = re.sub(r"^\d+\.+", "", tok)
                try:
                    board.push_san(tok)
                except ValueError:
                    ok = False
                    break
            if not ok:
                continue
            epd = board.epd()
            prev = by_epd.get(epd)
            if prev is None or len(board.move_stack) > prev[2]:
                by_epd[epd] = (row["eco"], row["name"], len(board.move_stack))
    return by_epd


def table_names():
    return sorted({v[1] for v in load_table().values()})


def classify_board_sequence(boards):
    """Given the boards along a line (start to end), return (eco, name) of the
    deepest position that has a name, or (None, None)."""
    table = load_table()
    for b in reversed(boards):
        hit = table.get(b.epd())
        if hit:
            return hit[0], hit[1]
    return None, None


def classify_moves(sans, start=None):
    """Replay SAN moves and name the opening. Returns (eco, name, boards) where
    boards holds every position along the line; raises ValueError on an illegal move."""
    board = chess.Board(start) if start else chess.Board()
    boards = [board.copy()]
    for san in sans:
        board.push_san(san)
        boards.append(board.copy())
    eco, name = classify_board_sequence(boards)
    return eco, name, boards


# Ordinary English words that happen to name an obscure opening.
COMMON_WORDS = {"special", "simul", "formation", "global", "east", "lion", "pseudo", "fried",
                "wade", "ware", "amazon", "mexican", "irish", "portuguese", "czech", "vant"}


@lru_cache(maxsize=1)
def extra_families():
    """Families from the table, as {key: {"name", "aliases"}}.

    Aliases are the full family name, plus shorter forms ('Vienna Game' ->
    'vienna', 'Pirc Defense' -> 'pirc') only when they are distinctive: the
    word or phrase must appear in at least as many table names of its own
    family as of other families. Names of people who lend their name to
    variations of many openings (Rubinstein, Tarrasch, Richter, Lasker, ...)
    therefore never identify an opening on their own, so a chapter called
    'Tarrasch Variation' is not filed as the Tarrasch Defense. Possessive
    forms are added ("Alekhine's Defence")."""
    all_names = table_names()
    names = {}
    for full in all_names:
        disp = family_display(full)
        names.setdefault(slug(disp), disp)
    norm_names = [(slug(family_display(n)), normalize(n)) for n in all_names]

    def uses(phrase, key):
        p = f" {phrase} "
        own = sum(1 for fam, n in norm_names if fam == key and p in n)
        return own, sum(1 for fam, n in norm_names if fam != key and p in n)

    def possessive(alias):
        first, *rest = alias.split()
        return " ".join([first + "s"] + rest) if not first.endswith("s") else alias

    fams = {}
    for key, disp in names.items():
        words = normalize(disp).split()
        if len(words) == 1 and (words[0] in GENERIC or words[0] in COMMON_WORDS):
            # e.g. a family literally called "Formation": too common a word to
            # match in titles; it can still be named from moves.
            fams[key] = {"name": disp, "aliases": [], "variations": {}}
            continue
        aliases = {" ".join(words)}
        candidates = []
        if len(words) > 1 and words[-1] in GENERIC:
            candidates.append(" ".join(words[:-1]))
        candidates += [w for w in words if w not in GENERIC and len(w) >= 4]
        for c in candidates:
            if c in GENERIC or c in COMMON_WORDS or len(c) < 4:
                continue
            own, foreign = uses(c, key)
            if foreign <= own:
                aliases.add(c)
        aliases |= {possessive(a) for a in aliases}
        fams[key] = {"name": disp, "aliases": sorted(aliases), "variations": {}}
    return fams
