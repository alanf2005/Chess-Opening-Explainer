"""Download plain-text Wikipedia articles listed in config/wikipedia_pages.json.

Uses the MediaWiki API (TextExtracts, plain text with == Section == markers),
one page per request, with redirects followed. Raw JSON is cached in
data/raw/wikipedia/ and skipped on later runs unless --force is given.

Wikipedia text is CC BY-SA 4.0; credit it in the README.

Usage:
    python -m chess_explainer.fetch_wikipedia
"""

import argparse
import json
import re
import time
from datetime import datetime, timezone

import requests

from .common import CONFIG_DIR, RAW_DIR, load_json, polite_get, user_agent

API = "https://en.wikipedia.org/w/api.php"
PAUSE_SECONDS = 1


def slug(title):
    return re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")


def fetch_page(session, title):
    params = {
        "action": "query", "format": "json", "formatversion": "2",
        "prop": "extracts|info", "inprop": "url",
        "explaintext": "1", "exsectionformat": "wiki",
        "redirects": "1", "titles": title,
    }
    resp = polite_get(session, API, params=params)
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing") or not pages[0].get("extract"):
        return None
    p = pages[0]
    return {
        "requested_title": title,
        "title": p["title"],
        "pageid": p.get("pageid"),
        "url": p.get("fullurl", f"https://en.wikipedia.org/wiki/{p['title'].replace(' ', '_')}"),
        "extract": p["extract"],
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="re-download even if cached")
    args = ap.parse_args()

    pages = load_json(CONFIG_DIR / "wikipedia_pages.json")["pages"]
    out_dir = RAW_DIR / "wikipedia"
    out_dir.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers["User-Agent"] = user_agent()

    missing = []
    for page in pages:
        title = page["title"]
        out_path = out_dir / f"{slug(title)}.json"
        if out_path.exists() and not args.force:
            print(f"  cached   {title}")
            continue
        data = fetch_page(session, title)
        if data is None:
            print(f"  MISSING  {title}  (fix the title in config/wikipedia_pages.json)")
            missing.append(title)
        else:
            data["config"] = page
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            note = f" -> {data['title']}" if data["title"] != title else ""
            print(f"  ok       {title}{note}  ({len(data['extract'].split())} words)")
        time.sleep(PAUSE_SECONDS)

    print(f"Done. {len(pages) - len(missing)} pages available, {len(missing)} missing.")


if __name__ == "__main__":
    main()
