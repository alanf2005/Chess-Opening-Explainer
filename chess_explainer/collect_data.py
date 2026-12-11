"""Run the whole data collection pipeline in order.

    python -m chess_explainer.collect_data                 # fetch everything, parse, build corpus
    python -m chess_explainer.collect_data --batch batch_1 # only the first 18 Lichess authors
    python -m chess_explainer.collect_data --skip-fetch    # re-parse cached raw data only

Fetching is cached, so re-running only downloads what is missing.
"""

import argparse
import subprocess
import sys

from .common import RAW_DIR


def run(module, *args):
    print(f"\n=== {module} {' '.join(args)}")
    result = subprocess.run([sys.executable, "-m", f"chess_explainer.{module}", *args])
    if result.returncode != 0:
        sys.exit(f"{module} failed (exit {result.returncode}); fix the error above and re-run.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--batch", default="all", choices=["batch_1", "batch_2", "all"])
    ap.add_argument("--skip-fetch", action="store_true")
    args = ap.parse_args()

    if not args.skip_fetch:
        run("fetch_wikipedia")
        run("fetch_wikibooks")
        run("fetch_lichess", "--batch", args.batch)
        run("fetch_stackexchange")
    run("parse_wikipedia")
    run("parse_wikibooks")
    run("parse_lichess")
    if (RAW_DIR / "stackexchange" / "answers.jsonl").exists():
        run("parse_stackexchange")
    else:
        print("\n=== parse_stackexchange skipped (nothing downloaded yet)")
    run("build_corpus")


if __name__ == "__main__":
    main()
