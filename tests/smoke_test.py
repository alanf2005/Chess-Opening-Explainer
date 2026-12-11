"""Offline smoke test: runs the parsers and corpus builder on small fixtures
that mimic real Lichess and Wikipedia output, in a scratch data folder.

    python tests/smoke_test.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"

tmp = Path(tempfile.mkdtemp(prefix="chess_explainer_test_"))
(tmp / "raw" / "lichess").mkdir(parents=True)
(tmp / "raw" / "wikipedia").mkdir(parents=True)
(tmp / "raw" / "wikibooks").mkdir(parents=True)
shutil.copy(FIX / "wikibooks_pages.jsonl", tmp / "raw" / "wikibooks" / "pages.jsonl")
(tmp / "raw" / "stackexchange").mkdir(parents=True)
shutil.copy(FIX / "stackexchange_questions.jsonl", tmp / "raw" / "stackexchange" / "questions.jsonl")
shutil.copy(FIX / "stackexchange_answers.jsonl", tmp / "raw" / "stackexchange" / "answers.jsonl")
shutil.copy(FIX / "sample_author.pgn", tmp / "raw" / "lichess" / "sample_author.pgn")
shutil.copy(FIX / "Sicilian_Defence.json", tmp / "raw" / "wikipedia" / "Sicilian_Defence.json")

env = dict(os.environ, CHESS_EXPLAINER_DATA=str(tmp))
for mod in ["parse_lichess", "parse_wikipedia", "parse_wikibooks", "parse_stackexchange", "build_corpus"]:
    subprocess.run([sys.executable, "-m", f"chess_explainer.{mod}"], cwd=ROOT, env=env, check=True)

sys.path.insert(0, str(ROOT))
os.environ["CHESS_EXPLAINER_DATA"] = str(tmp)   # keep the test index cache out of data/
from chess_explainer.common import read_jsonl
corpus = read_jsonl(tmp / "corpus.jsonl")
lich = [r for r in corpus if r["source"] == "lichess"]
wiki = [r for r in corpus if r["source"] == "wikipedia"]
books = [r for r in corpus if r["source"] == "wikibooks"]
se = [r for r in corpus if r["source"] == "stackexchange"]
assert {r["id"].split(":")[1] for r in se} == {"9001", "9004"}, "keep voted on-topic answers only"
assert {r["family"] for r in se} == {"caro_kann", "general"}
assert all("&#39;" not in r["title"] + r["author"] for r in se)
assert {r["family"] for r in books} == {"sicilian", "scotch_game"}, {r["family"] for r in books}
assert any(r["variation"] == "najdorf" and r["moves"].endswith("5.Nc3 a6") for r in books)
assert not any(w in r["text"] for r in books for w in ("stub", "Nf3 || d4", "Some book", "rd|nd"))
assert all(r.get("epd") for r in books + lich)

assert lich and all(r["family"] == "caro_kann" for r in lich), "only Caro-Kann chapters should survive"
assert not any("[%" in r["text"] for r in corpus), "Lichess tags must be stripped"
assert not any("Anastasia" in r["section"] for r in corpus), "off-topic chapter leaked"
assert not any("Kings Indian Attack" in r["section"].replace("'", "") for r in corpus), "KIA leaked into KID"
assert {r["variation"] for r in lich} >= {"advance", "exchange"}
assert any(r["variation"] == "najdorf" for r in wiki) and any(r["variation"] == "dragon" for r in wiki)
assert not any(r["section"].startswith(("See also", "References")) for r in wiki)
from chess_explainer.retrieval import METHODS, Searcher
searcher = Searcher(corpus)
for m in METHODS:
    # feedback can reorder results on a 12-passage corpus, so only require the top 3
    top = searcher.search("plans for black in the najdorf", m, k=1 if "prf" not in m else 3)
    assert top and any(r["variation"] == "najdorf" for r in top), f"{m} missed the Najdorf passages"
top = searcher.search("caro kann advance plan with c5", "bm25+context", k=1)
assert top[0]["family"] == "caro_kann"
print(f"\nSMOKE TEST PASSED ({len(lich)} lichess + {len(wiki)} wikipedia + {len(books)} wikibooks + {len(se)} stackexchange passages)")
for r in corpus:
    print(f"- [{r['id']}] {r['context']}  moves='{r['moves']}'\n    {r['text'][:110]}...")
shutil.rmtree(tmp)
