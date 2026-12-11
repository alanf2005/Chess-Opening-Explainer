"""Tokenizer for chess prose. The same function is used for passages and queries.

Chess-specific handling:
  - move numbers ("6.", "6...") are dropped, so "5...a6" yields the token "a6";
  - check/annotation symbols (+ # ! ?) are stripped, so "Nf3+" and "Nf3!" both become "nf3";
  - castling "O-O" / "O-O-O" become single tokens "oo" / "ooo";
  - apostrophes are removed ("King's" -> "kings") and dashes split words ("Caro-Kann" -> "caro kann");
  - words (not moves) are stemmed with the Snowball English stemmer, so
    "attack", "attacks" and "attacking" match.
"""

import re

import snowballstemmer

_STEMMER = snowballstemmer.stemmer("english")
_STEM_CACHE = {}

# A small English stopword list. Chess words like "open", "closed", "black",
# "white" and "up" are deliberately NOT here.
STOPWORDS = set("""
a an and are as at be been but by can could did do does for from had has have he her his how i if
in into is it its itself me more most my of on or our she should so some such than that the their
them then there these they this those to too very was we were what when where which while who whom
why will with would you your also just about after before because both each few further here
only other own same any all against between through during am being doing
""".split())

_MOVE_NUM = re.compile(r"\b\d+\s*\.(?:\s*\.\s*\.)?")
_ANNOT = re.compile(r"[+#!?]")
_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text, stem=True, stopwords=True):
    t = (text or "").lower()
    t = t.replace("’", "'").replace("'", "")
    t = re.sub(r"\b[o0]-[o0]-[o0]\b", " ooo ", t)
    t = re.sub(r"\b[o0]-[o0]\b", " oo ", t)
    t = _MOVE_NUM.sub(" ", t)
    t = _ANNOT.sub("", t)
    out = []
    for tok in _TOKEN.findall(t):
        if tok.isdigit():
            continue
        if stopwords and tok in STOPWORDS:
            continue
        if stem and tok.isalpha() and len(tok) > 3:
            cached = _STEM_CACHE.get(tok)
            if cached is None:
                cached = _STEM_CACHE[tok] = _STEMMER.stemWord(tok)
            tok = cached
        out.append(tok)
    return out
