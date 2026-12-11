"""Download the Wikibooks 'Chess Opening Theory' book.

Every page of the book lives under a title that is its move sequence, e.g.
'Chess Opening Theory/1. e4/1...c5/2. Nf3/2...d6'. This script lists all
non-redirect pages under that prefix and downloads their wikitext, 50 pages
per request (MediaWiki generator=allpages + prop=revisions), one request at a
time with a short pause and maxlag, per Wikimedia API etiquette.

Saved to data/raw/wikibooks/pages.jsonl. Wikibooks text is CC BY-SA 4.0.

Usage:
    python -m chess_explainer.fetch_wikibooks
    python -m chess_explainer.fetch_wikibooks --force     # re-download
    python -m chess_explainer.fetch_wikibooks --limit 200 # quick test
"""

import argparse
import json
import time
from datetime import datetime, timezone

import requests

from .common import RAW_DIR, polite_get, user_agent

API = "https://en.wikibooks.org/w/api.php"
PREFIX = "Chess Opening Theory/"
PAUSE_SECONDS = 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="stop after this many pages (0 = all)")
    args = ap.parse_args()

    out_dir = RAW_DIR / "wikibooks"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "pages.jsonl"
    if out_path.exists() and out_path.stat().st_size > 0 and not args.force:
        n = sum(1 for _ in open(out_path, encoding="utf-8"))
        print(f"  cached  {n} Wikibooks pages in {out_path} (use --force to re-download)")
        return

    session = requests.Session()
    session.headers["User-Agent"] = user_agent()

    params = {
        "action": "query", "format": "json", "formatversion": "2", "maxlag": "5",
        "generator": "allpages", "gapprefix": PREFIX, "gapnamespace": "0",
        "gapfilterredir": "nonredirects", "gaplimit": "50",
        "prop": "revisions", "rvprop": "content", "rvslots": "main",
    }
    pages, cont, requests_made = {}, {}, 0
    fetched_at = datetime.now(timezone.utc).isoformat()
    while True:
        resp = polite_get(session, API, params={**params, **cont})
        requests_made += 1
        resp.raise_for_status()
        data = resp.json()
        if data.get("error", {}).get("code") == "maxlag":
            print("  server busy (maxlag); waiting 10s")
            time.sleep(10)
            continue
        if "error" in data:
            raise SystemExit(f"API error: {data['error']}")
        for p in data.get("query", {}).get("pages", []):
            revs = p.get("revisions")
            if not revs:
                continue  # content arrives in a later continuation
            content = revs[0].get("slots", {}).get("main", {}).get("content")
            if content is not None:
                pages[p["pageid"]] = {"title": p["title"], "pageid": p["pageid"], "wikitext": content}
        print(f"  request {requests_made}: {len(pages)} pages so far")
        if args.limit and len(pages) >= args.limit:
            break
        if "continue" not in data:
            break
        cont = data["continue"]
        time.sleep(PAUSE_SECONDS)

    with open(out_path, "w", encoding="utf-8") as f:
        for p in pages.values():
            p["fetched_at"] = fetched_at
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    print(f"Done. {len(pages)} pages saved to {out_path}")


if __name__ == "__main__":
    main()
