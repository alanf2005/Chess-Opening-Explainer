"""Retrieval models over the passage corpus, implemented from the course formulas.

Models (see score functions below):
  bm25     Okapi BM25 (Week 2)
  ql_dir   Query likelihood, Dirichlet prior smoothing (Week 4)
  ql_jm    Query likelihood, Jelinek-Mercer smoothing (Week 4)
  + prf    Pseudo-relevance feedback (Week 5): expand the query with the top
           terms of the first-round top-k passages, then search again.
  + prox   Term-proximity reranking: rescore the top 100 passages, rewarding
           ones where query words occur close together ("Black's plan is ...")
           rather than scattered ("Black ..." in one sentence, "plan" in another).
           Bag-of-words models cannot see word order; this is a simple form of
           the sequential-dependence idea (Metzler & Croft, 2005).

Index fields:
  text     the passage text only
  context  the passage text plus its metadata (opening family, variation,
           study/article title, chapter/section). Many Lichess comments never
           name the opening ("Black now plays ...c5"), so the metadata carries
           that information.

A method name combines these, e.g. "bm25", "bm25+context", "ql_dir+context+prf",
"bm25+context+prox".
"""

import hashlib
import math
import pickle
import re
from collections import Counter, defaultdict

from .common import DATA_DIR, read_jsonl
from .text import tokenize

DEFAULTS = {"k1": 1.2, "b": 0.75, "mu": 1000.0, "lam": 0.7,
            "fb_docs": 10, "fb_terms": 10, "fb_weight": 0.5,
            "prox_depth": 100, "prox_window": 8, "prox_weight": 0.3}

METHODS = [
    "bm25", "bm25+context",
    "ql_dir", "ql_dir+context",
    "ql_jm+context",
    "bm25+context+prf", "ql_dir+context+prf",
    "bm25+context+prox", "ql_dir+context+prox",
]


def doc_text(doc, field):
    if field == "context":
        return f"{doc.get('context', '')} {doc['text']}"
    return doc["text"]


class Index:
    """Inverted index with the statistics BM25 and the language models need."""

    def __init__(self, docs, field="text"):
        self.docs = docs
        self.field = field
        self.N = len(docs)
        self.doc_len = []
        self.doc_tf = []                     # per-document Counter (used by PRF)
        self.postings = defaultdict(list)    # term -> [(doc_idx, tf), ...]
        self.coll_tf = Counter()
        for i, d in enumerate(docs):
            tf = Counter(tokenize(doc_text(d, field)))
            self.doc_tf.append(tf)
            self.doc_len.append(sum(tf.values()))
            for term, c in tf.items():
                self.postings[term].append((i, c))
            self.coll_tf.update(tf)
        self.coll_len = sum(self.doc_len)
        self.avgdl = self.coll_len / max(self.N, 1)

    def df(self, term):
        return len(self.postings.get(term, ()))

    def idf(self, term):
        # BM25 idf with +1 inside the log so it never goes negative.
        df = self.df(term)
        return math.log(1 + (self.N - df + 0.5) / (df + 0.5))

    def p_coll(self, term):
        return self.coll_tf.get(term, 0) / self.coll_len


# ------------------------------------------------------------- scoring ---

def score_bm25(index, query_weights, k1, b, **_):
    scores = defaultdict(float)
    for term, qw in query_weights.items():
        if term not in index.postings:
            continue
        idf = index.idf(term)
        for i, tf in index.postings[term]:
            norm = k1 * (1 - b + b * index.doc_len[i] / index.avgdl)
            scores[i] += qw * idf * tf * (k1 + 1) / (tf + norm)
    return scores


def score_ql_dirichlet(index, query_weights, mu, **_):
    """Rank-equivalent form of sum_w c(w,q) log p(w|d) with
    p(w|d) = (c(w,d) + mu p(w|C)) / (|d| + mu). Only documents containing at
    least one query term are scored (the standard inverted-index shortcut)."""
    scores = defaultdict(float)
    qlen = 0.0
    for term, qw in query_weights.items():
        pc = index.p_coll(term)
        if pc == 0:
            continue
        qlen += qw
        for i, tf in index.postings[term]:
            scores[i] += qw * math.log(1 + tf / (mu * pc))
    for i in scores:
        scores[i] += qlen * math.log(mu / (index.doc_len[i] + mu))
    return scores


def score_ql_jm(index, query_weights, lam, **_):
    """Rank-equivalent JM form: sum_w c(w,q) log(1 + (1-lam) c(w,d) / (lam |d| p(w|C)))."""
    scores = defaultdict(float)
    for term, qw in query_weights.items():
        pc = index.p_coll(term)
        if pc == 0:
            continue
        for i, tf in index.postings[term]:
            scores[i] += qw * math.log(1 + (1 - lam) * tf / (lam * index.doc_len[i] * pc))
    return scores


SCORERS = {"bm25": score_bm25, "ql_dir": score_ql_dirichlet, "ql_jm": score_ql_jm}


def expand_query(index, query_weights, top_docs, fb_terms, fb_weight, **_):
    """Pseudo-relevance feedback: weight each term in the top-ranked passages by
    its average relative frequency there times its idf, add the best new terms
    to the query (normalized, scaled by fb_weight)."""
    cand = Counter()
    for i in top_docs:
        dl = index.doc_len[i] or 1
        for term, tf in index.doc_tf[i].items():
            cand[term] += tf / dl
    for term in cand:
        cand[term] = cand[term] / len(top_docs) * index.idf(term)
    new = [(t, w) for t, w in cand.most_common() if t not in query_weights][:fb_terms]
    expanded = dict(query_weights)
    if new:
        top = new[0][1]
        for t, w in new:
            expanded[t] = fb_weight * w / top
    return expanded


def proximity_score(tokens, terms, window):
    """Sum over pairs of distinct query terms of log(1 + number of times the
    two occur within `window` tokens of each other, in either order)."""
    pos = defaultdict(list)
    for i, t in enumerate(tokens):
        if t in terms:
            pos[t].append(i)
    present = [t for t in terms if pos[t]]
    total = 0.0
    for a in range(len(present)):
        for b in range(a + 1, len(present)):
            pa, pb = pos[present[a]], pos[present[b]]
            n, j = 0, 0
            for x in pa:   # two-pointer count of pb positions within the window of x
                while j < len(pb) and pb[j] < x - window:
                    j += 1
                k = j
                while k < len(pb) and pb[k] <= x + window:
                    n += 1
                    k += 1
            total += math.log1p(n)
    return total


# ------------------------------------------------------------ searcher ---

def parse_method(method):
    parts = method.split("+")
    model = parts[0]
    if model not in SCORERS:
        raise ValueError(f"unknown model '{model}' in method '{method}'; choose from {list(SCORERS)}")
    field = "context" if "context" in parts else "text"
    unknown = set(parts[1:]) - {"context", "prf", "prox"}
    if unknown:
        raise ValueError(f"unknown option(s) {sorted(unknown)} in method '{method}'")
    return model, field, "prf" in parts, "prox" in parts


class Searcher:
    """Holds one index per field and runs any method name over them."""

    def __init__(self, docs=None, params=None):
        self.docs = docs if docs is not None else load_corpus()
        self.params = dict(DEFAULTS, **(params or {}))
        self._indexes = {}

    def index(self, field):
        """Build the index for a field, or load it from data/index_cache/ if
        it was built for exactly this corpus before (saves time on startup)."""
        if field not in self._indexes:
            key = hashlib.sha1("".join(d["id"] + d["text"][:40] for d in self.docs).encode()).hexdigest()[:16]
            path = DATA_DIR / "index_cache" / f"{field}-{len(self.docs)}-{key}.pkl"
            idx = None
            if path.exists():
                try:
                    with open(path, "rb") as f:
                        idx = pickle.load(f)
                    idx.docs = self.docs
                except Exception:
                    idx = None
            if idx is None:
                idx = Index(self.docs, field)
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    for old in path.parent.glob(f"{field}-*.pkl"):
                        old.unlink()
                    docs, idx.docs = idx.docs, None   # don't pickle the corpus itself
                    with open(path, "wb") as f:
                        pickle.dump(idx, f, protocol=pickle.HIGHEST_PROTOCOL)
                    idx.docs = docs
                except OSError:
                    pass
            self._indexes[field] = idx
        return self._indexes[field]

    def _ranked(self, query, method):
        model, field, prf, prox = parse_method(method)
        idx = self.index(field)
        qw = dict(Counter(tokenize(query)))
        original_terms = set(qw)
        scorer = SCORERS[model]
        scores = scorer(idx, qw, **self.params)
        if prf and scores:
            top = sorted(scores, key=scores.get, reverse=True)[: self.params["fb_docs"]]
            qw = expand_query(idx, qw, top, **self.params)
            scores = scorer(idx, qw, **self.params)
        ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))
        if prox and ranked and len(original_terms) > 1:
            ranked = self._rerank_proximity(ranked, original_terms, field)
        return ranked, qw

    def _rerank_proximity(self, ranked, terms, field):
        """Rerank the top passages by normalized base score plus a weighted,
        normalized proximity score. Passages below the rerank depth keep their
        order and stay below the reranked block."""
        depth = self.params["prox_depth"]
        head, tail = ranked[:depth], ranked[depth:]
        prox = {i: proximity_score(tokenize(doc_text(self.docs[i], field)), terms, self.params["prox_window"])
                for i, _ in head}
        top_base = max(s for _, s in head) or 1.0
        top_prox = max(prox.values()) or 1.0
        w = self.params["prox_weight"]
        combined = [(i, s / top_base + w * prox[i] / top_prox) for i, s in head]
        combined.sort(key=lambda x: (-x[1], x[0]))
        floor = min(s for _, s in combined) if combined else 0
        # keep the tail strictly below the reranked head
        tail = [(i, min(s / top_base, floor) - 1e-9) for i, s in tail]
        return combined + tail

    def search(self, query, method="bm25+context", k=10, return_query=False):
        """Ranked passages. This is what the evaluation measures."""
        ranked, qw = self._ranked(query, method)
        results = [dict(self.docs[i], score=round(s, 4), rank=r + 1) for r, (i, s) in enumerate(ranked[:k])]
        return (results, qw) if return_query else results

    # ---------------------------------------------------- section view ---

    def _units(self):
        """Group passages into their reading unit (a Lichess chapter, or one
        section of a Wikipedia/Wikibooks article), in original order."""
        if not hasattr(self, "_unit_of"):
            units = defaultdict(list)
            self._unit_of = []
            for i, d in enumerate(self.docs):
                base, _, n = d["id"].rpartition(":")
                key = (base, d.get("section", ""))
                units[key].append((int(n) if n.isdigit() else 0, i))
                self._unit_of.append(key)
            self._unit_members = {k: [i for _, i in sorted(v)] for k, v in units.items()}
        return self._unit_of, self._unit_members

    def search_sections(self, query, method="bm25+context", k=10, max_words=700, full=False,
                        return_query=False, part_threshold=0.6, part_bonus=0.05, max_bonus_parts=4):
        """Ranked sources (a Lichess chapter or an article section) instead of
        fragments.

        Ranking: a section's score is its best passage's score (the 'MaxP'
        rule) plus a small bonus for each other strongly matching passage in
        it (score at least part_threshold of the best): +part_bonus per
        passage, up to max_bonus_parts. A section that stays on topic beats one
        with a single lucky sentence, without letting long chapters win on
        length alone.

        Display: by default only the strongly matching passages are shown, in
        reading order, with a gap marker where text is skipped (up to max_words
        in total, best passages first). With full=True the whole section is
        shown (or a max_words window around the best passage). Lichess
        passages are joined with the moves played between them."""
        ranked, qw = self._ranked(query, method)
        unit_of, members = self._units()
        hits, order = defaultdict(list), []
        for i, sc in ranked:
            key = unit_of[i]
            if key not in hits:
                order.append(key)
            hits[key].append((i, sc))

        scored = []
        for pos, key in enumerate(order[: max(k * 5, 50)]):
            best_i, best_s = hits[key][0]
            strong = [(i, sc) for i, sc in hits[key] if best_s > 0 and sc >= part_threshold * best_s]
            bonus = part_bonus * min(len(strong) - 1, max_bonus_parts)
            scored.append((best_s * (1 + bonus) if best_s > 0 else best_s, pos, key, strong))
        scored.sort(key=lambda x: (-x[0], x[1]))

        qtokens = set(qw)
        results = []
        for rank, (sec_score, _, key, strong) in enumerate(scored[:k], 1):
            seq = members[key]
            best_i = strong[0][0]
            strong_ids = {i for i, _ in strong}
            if full:
                chosen = self._window(seq, seq.index(best_i), max_words)
            else:
                budget, picked = 0, []
                for i, _ in strong:                      # best first, within the word budget
                    w = self.docs[i]["n_words"]
                    if picked and budget + w > max_words:
                        continue
                    picked.append(i)
                    budget += w
                chosen = sorted(picked, key=seq.index)   # back into reading order
            parts, prev, prev_pos = [], None, None
            for i in chosen:
                d = self.docs[i]
                p = seq.index(i)
                gap = prev_pos is not None and p != prev_pos + 1
                before = ""
                if prev is not None and d.get("line_start") is not None and prev.get("line_end") is not None:
                    before = _moves_between_lists(prev["line_end"], d["line_start"])
                    if gap:
                        before = _shorten_moves(before)
                parts.append({"text": d["text"], "moves_before": before, "gap_before": gap,
                              "best": i == best_i, "matched": i in strong_ids, "id": d["id"]})
                prev, prev_pos = d, p
            row = dict(self.docs[best_i])
            row.update({
                "rank": rank, "score": round(sec_score, 4),
                "parts": parts,
                "truncated_before": seq.index(chosen[0]) != 0,
                "truncated_after": seq.index(chosen[-1]) != len(seq) - 1,
                "matching_passages": len(strong),
                "section_passages": len(seq),
                "highlight": sorted(_matching_words(" ".join(p["text"] for p in parts), qtokens)),
            })
            results.append(row)
        return (results, qw) if return_query else results

    def _window(self, seq, center, max_words):
        """All of seq if it fits in max_words, else grow outward from center."""
        words = [self.docs[i]["n_words"] for i in seq]
        if sum(words) <= max_words:
            return list(seq)
        lo = hi = center
        total = words[center]
        while True:
            grew = False
            if hi + 1 < len(seq) and total + words[hi + 1] <= max_words:
                hi += 1; total += words[hi]; grew = True
            if lo - 1 >= 0 and total + words[lo - 1] <= max_words:
                lo -= 1; total += words[lo]; grew = True
            if not grew:
                break
        return seq[lo:hi + 1]


def _moves_between_lists(prev_end, next_start):
    """Moves between where one Lichess passage ends and the next begins."""
    from .parse_lichess import moves_between
    return moves_between([tuple(m) for m in prev_end], [tuple(m) for m in next_start])


def _shorten_moves(moves, keep=10):
    """Keep the last few moves of a long skipped stretch: '… 12.g4 b4 13.Ne2'."""
    toks = moves.split()
    return moves if len(toks) <= keep else "… " + " ".join(toks[-keep:])


_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'\u2019-]*")


def _matching_words(text, qtokens):
    """Surface words in text whose tokens match the query, for highlighting."""
    out = set()
    for w in set(_WORD.findall(text)):
        if set(tokenize(w)) & qtokens:
            out.add(w)
    return out


def load_corpus(path=None):
    path = path or DATA_DIR / "corpus.jsonl"
    if not path.exists():
        raise SystemExit(f"{path} not found. Run: python -m chess_explainer.collect_data")
    return read_jsonl(path)
