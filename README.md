# Chess Opening Explainer

CS 410 (Text Information Systems) course project. A search tool that retrieves
passages explaining the strategic ideas behind chess openings: typical plans,
pawn structures and common mistakes, rather than only engine moves.


## Setup

Python 3.9+.

```bash
pip install -r requirements.txt
```

Lichess and Wikipedia require a User-Agent that identifies the app and gives a
contact. Set yours once per terminal session:

```bash
export CHESS_EXPLAINER_CONTACT=your_netid@illinois.edu      # macOS / Linux
set CHESS_EXPLAINER_CONTACT=your_netid@illinois.edu         # Windows cmd
$env:CHESS_EXPLAINER_CONTACT="your_netid@illinois.edu"      # Windows PowerShell
```

## Building the corpus

```bash
python -m chess_explainer.collect_data                  # all sources, all Lichess authors
python -m chess_explainer.collect_data --batch batch_1  # only the first 18 Lichess authors
python -m chess_explainer.collect_data --skip-fetch # re-parse cached downloads only
```

Downloads are cached in `data/raw/`, so re-runs only fetch what is missing.
The result is `data/corpus.jsonl` (one passage per line) and
`data/corpus_stats.json`.

To check the parsers without network access: `python tests/smoke_test.py`.

### Pipeline

| Step | Module | What it does |
|---|---|---|
| 1 | `fetch_wikipedia` | Plain-text articles from the MediaWiki API for the pages in `config/wikipedia_pages.json` |
| 1b | `fetch_wikibooks` | The whole Wikibooks *Chess Opening Theory* book (wikitext, 50 pages per request) |
| 1c | `fetch_stackexchange` | Chess Stack Exchange through the official API: all question titles and tags, then the answers to questions about openings or strategy. Progress is saved, so it resumes if the daily quota runs out |
| 2 | `fetch_lichess` | Every public study of each author in `config/authors.json`, one request per author via `GET /api/study/by/{username}/export.pgn` |
| 3 | `parse_wikipedia` | Splits articles at section headings, drops reference sections, packs text into passages of at most ~200 words |
| 3b | `parse_wikibooks` | Reads each page's move sequence from its title, replays it to get the exact position, names the opening from the opening table, strips board diagrams, theory tables, references and stub notices, and packs the prose into passages |
| 3c | `parse_stackexchange` | Keeps answers with at least one vote to questions whose title or tags name an opening or are about strategy (not rules, ratings, engines, puzzles or endgames), converts the HTML to text and packs it into passages; each answer is one section in the results |
| 4 | `parse_lichess` | Assigns each chapter an opening family, walks the move tree to collect comments, strips Lichess drawing tags (`[%cal]`, `[%csl]`, `[%eval]`), and groups comments into passages of ~60-220 words, keeping the moves played between comments so merged text reads in order (side lines in parentheses) |
| 5 | `build_corpus` | Merges both sources, removes duplicates, writes statistics |

Corpus size is reported by `build_corpus` and saved in `data/corpus_stats.json`.

### Passage format

```json
{
  "id": "lichess:AbCd1234:Ch000001:1",
  "source": "lichess",
  "family": "caro_kann",
  "variation": "advance",
  "title": "The Caro-Kann Defense",
  "section": "Advance Variation",
  "author": "sample_author",
  "url": "https://lichess.org/study/AbCd1234/Ch000001",
  "moves": "1.e4 c6 2.d4 d5 3.e5 Bf5 4.Nf3 e6",
  "text": "Solid. Black now plans ...c5 and ...Nc6. ...",
  "context": "Caro-Kann Defense | advance | The Caro-Kann Defense | Advance Variation"
}
```

### How studies are selected and filtered

- **Choosing authors:** Lichess has no study search in its API, so the authors
  come from the site's study browser: the topics "opening", "openings" and
  "opening theory", sorted by popularity. The usernames of the authors of the
  top studies were transcribed from screenshots of those pages into
  `config/authors.json`, and `fetch_lichess` then downloads every public study
  by each author through the API; the filters below keep only the annotated
  opening chapters.
- **Topic filter:** a chapter is kept only if its study or chapter name names
  an opening, or its PGN `Opening` header does. Ten target families have
  hand-written aliases and variations (`config/openings.json`); every other
  family in Lichess's opening table (Scotch Game, Pirc Defense, Nimzo-Indian
  Defense, ...) is recognized automatically. For non-target openings the
  `Opening` header only counts if the title also mentions that opening, so a
  checkmate collection that happens to start 1.e4 e5 is not filed as an
  opening study. Look-alike names are kept apart (for example "King's Indian
  Attack" is not the King's Indian Defense, and "Reversed Sicilian" is an
  English line), and when names overlap the target family, then the longest
  name, wins.
- **Annotation filter:** many studies are bare move trees. Studies whose
  on-topic chapters have fewer than 150 words of comments, and chapters with
  fewer than 25, are dropped (adjustable with `--min-study-words` and
  `--min-chapter-words`).

### Rate limits

The Lichess fetcher follows the API rules: one request at a time, a pause
between requests, a User-Agent with a contact, and a 60-second wait on HTTP 429.

## Searching

### Web interface

```bash
python -m chess_explainer.web     # opens http://localhost:8000 in your browser
```

Type a question, pick a retrieval method, and see the ranked passages with
their opening, variation, source, move sequence and a link to the original.
The page also shows the query terms after tokenization (and after expansion,
for the `+prf` methods). It uses only Python's standard library.

### What a result shows

Search scores ~60-200-word **passages** (that is also what the evaluation
measures), but results are grouped by **source section**: the Lichess chapter
or the Wikipedia/Wikibooks article section a passage came from.

- **Ranking:** a section's score is its best passage's score (the "MaxP"
  rule) plus 5% for each other strongly matching passage in it (scoring at
  least 60% of the best), up to +20%. A section that stays on topic beats one
  with a single lucky sentence, without long chapters winning on length.
- **Display:** only the strongly matching passages are shown, in reading
  order, with "…" where text is skipped (about 700 words at most). The
  best-matching part is marked and words that matched the query are
  highlighted. For Lichess chapters the moves played between comments are
  restored (side lines in parentheses), and the full move line from move 1 to
  the best-matching comment is shown.
- **Board diagram:** each Lichess and Wikibooks result shows a board. Many
  Lichess chapters start from a set-up position rather than move 1, so their
  move lines begin mid-game (for example at move 9); for those the board
  shows the chapter's starting position, from which the moves and text
  follow, and the chapter is labelled. Otherwise the board shows the
  position reached by the move line.
- **Other views:** "full sections" (`--full`) shows the whole section;
  "fragments only" (`--passages`) shows the raw ranked passages.

### Command line

```bash
python -m chess_explainer.search "plans for black in the najdorf"
python -m chess_explainer.search "minority attack" --method ql_dir+context -k 3
python -m chess_explainer.search        # interactive mode; blank line quits
```

Each result shows the opening and variation, the source study or article,
the move sequence where the comment appears (Lichess), the passage, and a link.

### Retrieval methods

All models are implemented directly in `chess_explainer/retrieval.py` over an
inverted index; no search library is used.

| Method | Model | Course topic |
|---|---|---|
| `bm25` | Okapi BM25 (k1 = 1.2, b = 0.75) on passage text | Week 2 |
| `bm25+context` | BM25 on text plus metadata (opening, variation, title, chapter) | |
| `ql_dir`, `ql_dir+context` | Query likelihood, Dirichlet prior smoothing (mu = 1000) | Week 4 |
| `ql_jm+context` | Query likelihood, Jelinek-Mercer smoothing (lambda = 0.7) | Week 4 |
| `bm25+context+prf`, `ql_dir+context+prf` | Pseudo-relevance feedback: add the 10 best terms from the top 10 passages, then search again | Week 5 |
| `bm25+context+prox`, `ql_dir+context+prox` | Term-proximity reranking of the top 100: rewards passages where query words occur within 8 words of each other ("Black's plan is ...") over passages where they are scattered | Sequential-dependence idea (Metzler & Croft, 2005) |

**Why "+context":** many Lichess comments never name the opening (for example
"Black now plans ...c5 and ...Nc6"); the opening is only in the study or
chapter title. Indexing that metadata with the text lets a query like
"Caro-Kann advance plan" find those comments. The evaluation measures whether
this helps.

**Tokenizer** (`chess_explainer/text.py`): lowercases, drops move numbers so
"5...a6" becomes "a6", strips + # ! ?, turns O-O / O-O-O into single tokens,
removes common English stopwords, and stems words (not moves) with the
Snowball stemmer. The same function processes passages and queries.

## Evaluation

The evaluation follows the Cranfield method from Week 3.

1. **Queries** are in `eval/queries.json`.
2. **Pooling:** `python -m chess_explainer.make_pool` runs every method and
   writes the union of their top 5 results per query to `eval/judgments.csv`,
   sorted by passage id so the judge can't tell which method found what.
3. **Judging:** each row gets a label: 2 = directly explains what the query
   asks, 1 = partially relevant (right opening and a related idea, e.g. White's
   plan when Black's was asked), 0 = not relevant (wrong opening, history,
   move lists without explanation). Re-running `make_pool` keeps existing labels.
   **The 487 labels in `eval/judgments.csv` were assigned by the AI assistant
   (Claude)**, reading each passage in full, blind to which method retrieved it.
   To check them, the author independently re-labelled two random samples of
   40 passages each, stratified by AI label (12 labelled 2, 14 labelled 1, 14
   labelled 0) and labelled without seeing the AI label: sample 1 from the
   first 337 judgments (`eval/spot_check.csv`) and sample 2 from the 150 newer
   ones, mostly Stack Exchange (`eval/spot_check2.csv`).
   `python -m chess_explainer.agreement` writes the result to
   `eval/agreement.md`:

   | sample | n | exact (0/1/2) | kappa | relevant (1-2) vs not (0) | kappa |
   |---|---|---|---|---|---|
   | sample 1 | 40 | 65.0% | 0.48 | 80.0% | 0.57 |
   | sample 2 | 40 | 67.5% | 0.51 | 85.0% | 0.67 |
   | combined | 80 | 66.2% | 0.49 | 82.5% | 0.62 |

   This is moderate agreement on the three-level scale and substantial
   agreement on relevant vs not, typical for relevance judging. All 27
   disagreements differ by exactly one step, mostly around the "partly
   relevant" label, and neither judge was systematically stricter (the AI
   label was higher 14 times, the author's 13 times). The agreement is about
   the same on the newer Stack Exchange-heavy labels as on the older ones.
   Because the samples are stratified, these figures are an estimate, not the
   exact agreement over all 487 labels.
   The published `judgments.csv`, `spot_check.csv` and `spot_check2.csv` contain ids and labels
   but not passage text (removed with `python -m chess_explainer.strip_eval_text`,
   since Lichess study text belongs to its authors); after building the
   corpus, each passage can be looked up by id in `data/corpus.jsonl`.
4. **Scoring:** `python -m chess_explainer.evaluate` reports P@5, P@10, MAP,
   MRR and nDCG@10 per method, plus a paired randomization test against BM25,
   and writes `eval/results.md` and `eval/results_per_query.csv`.
   Unjudged passages count as not relevant; the `judged@10` column shows how
   much of each top 10 was judged.

## Results

Evaluated on 22 queries and 487 relevance judgments over the full corpus
(Lichess, Wikibooks, Wikipedia and Stack Exchange; `eval/results.md`).
p-values are from a paired randomization test (10,000 permutations); the
first pair is against plain BM25, the last pair against `bm25+context`
(`eval/results_vs_bm25_context.md`).

| method | P@5 | P@10 | MAP | MRR | nDCG@10 | judged@10 | p vs bm25 (MAP / nDCG) | p vs bm25+context (MAP / nDCG) |
|---|---|---|---|---|---|---|---|---|
| bm25 | 0.655 | 0.491 | 0.290 | 0.848 | 0.448 | 0.827 | - | 0.000 / 0.000 |
| bm25+context | 0.855 | 0.718 | 0.486 | 0.924 | 0.651 | 0.882 | 0.000 / 0.000 | - |
| ql_dir | 0.555 | 0.414 | 0.239 | 0.801 | 0.369 | 0.764 | 0.116 / 0.054 | 0.000 / 0.000 |
| ql_dir+context | 0.791 | 0.650 | 0.435 | 0.955 | 0.626 | 0.864 | 0.002 / 0.003 | 0.088 / 0.457 |
| ql_jm+context | 0.736 | 0.586 | 0.359 | 0.902 | 0.524 | 0.823 | 0.013 / 0.015 | 0.000 / 0.001 |
| bm25+context+prf | 0.800 | 0.650 | 0.434 | 0.840 | 0.586 | 0.800 | 0.005 / 0.012 | 0.099 / 0.091 |
| ql_dir+context+prf | 0.782 | 0.559 | 0.367 | 0.886 | 0.533 | 0.750 | 0.060 / 0.069 | 0.002 / 0.006 |
| **bm25+context+prox** | **0.882** | **0.741** | **0.519** | 0.955 | **0.711** | 0.859 | 0.000 / 0.000 | 0.182 / **0.041** |
| ql_dir+context+prox | 0.836 | 0.659 | 0.456 | **0.977** | 0.671 | 0.841 | 0.000 / 0.000 | 0.303 / 0.540 |

**Findings**

1. **Indexing passage metadata is by far the largest improvement.** Adding
   the opening, variation and study/chapter title to the indexed text raises
   BM25's P@5 from 0.655 to 0.855, MAP from 0.290 to 0.486 and nDCG@10 from
   0.448 to 0.651 (all p < 0.001), and helps query likelihood just as much.
   Many Lichess comments never name the opening they discuss ("Black now plans
   ...c5"); that information is only in the study and chapter titles.
2. **Proximity reranking is the best method** (P@5 0.882, P@10 0.741,
   nDCG@10 0.711) and is the default in the web page and command line. Its
   improvement over `bm25+context` is significant for nDCG@10 (p = 0.041) but
   not for MAP (p = 0.18). It helps on queries where a common word must be
   tied to another, e.g. "plans for **black**" in an opening where most text
   describes White's plans.
3. **BM25 is at least as good as query likelihood on this collection.**
   Dirichlet smoothing (mu = 1000) with metadata is statistically tied with
   `bm25+context` (p = 0.09 / 0.46), while Jelinek-Mercer (lambda = 0.7) is
   significantly worse (p < 0.001). A likely reason is that mu = 1000 is a
   typical value for full-length documents, while these passages are short
   (about 100 words on average), so the collection model dominates; the
   smoothing parameters were not tuned.
4. **Pseudo-relevance feedback does not help.** It lowers every measure
   compared with `bm25+context` (nDCG@10 0.651 -> 0.586, p = 0.09) and
   significantly for query likelihood (p = 0.006). Top-ranked chess passages
   share many generic words (pawn, move, white, black), so expansion terms
   drift away from the query.
5. **Adding Chess Stack Exchange raised precision at the top.** Before it
   was added (16,452 passages), `bm25+context` had P@5 0.818 and P@10 0.645;
   after (25,030 passages) 0.855 and 0.718. MAP and nDCG are not comparable
   across the two corpora, because the number of known relevant passages per
   query grew. Stack Exchange also added many loosely related answers (book
   recommendations, definitions), so it is a mixed source.

**Limitations**

- **Incomplete judgments.** The pool takes each method's top 5, so 12-25% of
  a method's top 10 is unjudged and counted as not relevant (`judged@10`).
  This slightly favors methods that contributed most to the pool.
- **AI-assigned labels.** The relevance labels were assigned by the AI
  assistant (see Evaluation). Agreement with the author on two 40-passage
  spot-checks is moderate (kappa 0.49 overall, 0.62 for relevant vs not, and
  every disagreement is one step apart), so the large
  effects (metadata indexing, feedback, Jelinek-Mercer) are reliable, while
  small differences such as proximity vs `bm25+context` should be read with
  caution.
- **Bag-of-words limits.** Retrieval matches words, not meaning: a passage
  that explains a plan in different words (e.g. "q-side attack" for
  "queenside plan") can rank low, and the models cannot tell whose plan a
  sentence describes beyond what proximity captures.
- **User-written sources.** Lichess studies and Stack Exchange answers vary
  in quality and sometimes contain off-topic remarks; Wikipedia and Wikibooks
  are more consistent.
- **Small query set.** 22 queries is enough to see large effects (metadata
  indexing) but not to separate methods that differ by a few points.

## Opening coverage

Ten target families have hand-tuned names and variations: Ruy Lopez, Italian
Game, Sicilian Defense, French Defense, Caro-Kann Defense, Queen's Gambit
(including the Slav), King's Indian Defense, London System, English Opening
and Scandinavian Defense. Any other named opening (Scotch, Vienna, Pirc,
Nimzo-Indian, Grünfeld, Dutch, ...) is tagged from Lichess's opening table, and
general strategy articles and Stack Exchange questions (isolated pawn,
minority attack, pawn structure, outposts, ...) are tagged "General concepts".

## Data sources and licensing

- **Wikipedia** article text is licensed CC BY-SA 4.0. Each passage keeps its
  source URL.
- **Wikibooks** *Chess Opening Theory* text is licensed CC BY-SA 4.0. Each
  passage keeps its page URL.
- **Chess Stack Exchange** answers are licensed CC BY-SA. Each passage
  keeps the answer's author and link. They are downloaded through the
  official Stack Exchange API; set `CHESS_EXPLAINER_SE_KEY` to a free
  stackapps.com key for a larger daily quota.
- **Opening names** come from Lichess's
  [chess-openings](https://github.com/lichess-org/chess-openings) table, which
  is CC0 (public domain) and included in `resources/chess_openings.tsv`.
- **Lichess studies** are written by the credited Lichess users. Their text is
  not stored in this repository: the scripts download it from the public
  Lichess API when you run them, and each passage keeps the author and study URL.

## Use of AI

The author used Claude, an AI assistant, for help writing the code and
documentation. The relevance labels used in the evaluation were assigned by
Claude and checked against two 40-passage samples labelled independently by
the author (see Evaluation).
