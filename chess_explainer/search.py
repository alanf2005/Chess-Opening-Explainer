"""Search the corpus from the command line.

    python -m chess_explainer.search "plans for black in the najdorf"
    python -m chess_explainer.search "minority attack" --method ql_dir+context -k 3
    python -m chess_explainer.search            # interactive: type queries, blank line to quit
    python -m chess_explainer.search "..." --passages   # raw fragments instead of sections

By default each result is a source section (a Lichess chapter or an article
section) showing only its strongly matching parts, in reading order, with
"..." where text is skipped; the best-matching part is marked with >>.
--full shows the whole section.

Methods: bm25, bm25+context, ql_dir, ql_dir+context, ql_jm+context,
         bm25+context+prf, ql_dir+context+prf,
         bm25+context+prox, ql_dir+context+prox   (default: bm25+context+prox,
         the best method in the evaluation)
"""

import argparse
import textwrap

from .retrieval import METHODS, Searcher


def show(results, width=100):
    if not results:
        print("  no results\n")
        return
    for r in results:
        var = f" / {r['variation'].replace('_', ' ')}" if r.get("variation") else ""
        print(f"#{r['rank']}  [{r['family_name']}{var}]  score {r['score']}")
        print(f"    {r['title']} > {r['section']}  ({r['source']}, {r['author']})")
        if r.get("moves"):
            print(f"    moves: {r['moves']}")
        ls = r.get("line_start")
        if ls and (ls[0][0] != 1 or not ls[0][1]):
            print("    (chapter starts from a set-up position, not move 1)")
        if r.get("start_epd"):
            print(f"    chapter starts from (FEN): {r['start_epd']}")
        elif r.get("epd"):
            print(f"    position (FEN): {r['epd']}")
        if "parts" in r:
            if r["truncated_before"]:
                print("    ...")
            for p in r["parts"]:
                if p.get("gap_before"):
                    print("    ...")
                text = (f"{p['moves_before']} " if p["moves_before"] else "") + p["text"]
                mark = ">>  " if p["best"] else "    "
                print(textwrap.fill(text, width=width, initial_indent=mark, subsequent_indent="    "))
            if r["truncated_after"]:
                print("    ...")
        else:
            print(textwrap.fill(r["text"], width=width, initial_indent="    ", subsequent_indent="    "))
        print(f"    {r['url']}\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query", nargs="*")
    ap.add_argument("--method", default="bm25+context+prox", choices=METHODS)
    ap.add_argument("-k", type=int, default=5, help="number of results")
    ap.add_argument("--show-query", action="store_true", help="print the (expanded) query terms")
    ap.add_argument("--passages", action="store_true",
                    help="show the raw ranked fragments instead of sections")
    ap.add_argument("--full", action="store_true",
                    help="show whole sections, not only their matching parts")
    args = ap.parse_args()

    searcher = Searcher()
    print(f"Loaded {len(searcher.docs)} passages. Method: {args.method}\n")

    def run(q):
        if args.passages:
            results, qw = searcher.search(q, args.method, args.k, return_query=True)
        else:
            results, qw = searcher.search_sections(q, args.method, args.k, full=args.full, return_query=True)
        if args.show_query:
            terms = ", ".join(f"{t}:{w:.2f}" for t, w in sorted(qw.items(), key=lambda x: -x[1]))
            print(f"query terms: {terms}\n")
        show(results)

    if args.query:
        run(" ".join(args.query))
        return
    while True:
        try:
            q = input("query> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q:
            break
        run(q)


if __name__ == "__main__":
    main()
