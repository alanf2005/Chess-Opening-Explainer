"""Download every public study of each author in config/authors.json.

Uses GET /api/study/by/{username}/export.pgn (one request per author), one
request at a time, with a pause between authors and a 60s wait on HTTP 429,
as the Lichess API docs require. Raw PGN is cached in data/raw/lichess/ and
skipped on later runs unless --force is given.

Usage:
    python -m chess_explainer.fetch_lichess              # batch_1
    python -m chess_explainer.fetch_lichess --batch all  # batch_1 + batch_2
    python -m chess_explainer.fetch_lichess --user LeninPerez
"""

import argparse
import json
import time
from datetime import datetime, timezone

import requests

from .common import CONFIG_DIR, RAW_DIR, load_json, polite_get, user_agent

EXPORT_URL = "https://lichess.org/api/study/by/{username}/export.pgn"
PARAMS = {"comments": "true", "variations": "true", "clocks": "false", "orientation": "false"}
PAUSE_SECONDS = 3


def authors_for(batch):
    cfg = load_json(CONFIG_DIR / "authors.json")
    if batch == "all":
        entries = cfg["batch_1"] + cfg["batch_2"]
    else:
        entries = cfg[batch]
    return [e["username"] for e in entries]


def fetch_author(session, username, out_dir, force=False):
    out_path = out_dir / f"{username}.pgn"
    if out_path.exists() and out_path.stat().st_size > 0 and not force:
        print(f"  cached  {username}")
        return "cached", out_path

    resp = polite_get(session, EXPORT_URL.format(username=username), params=PARAMS, stream=True)
    if resp.status_code == 404:
        print(f"  404     {username}  (check the spelling in config/authors.json)")
        return "not_found", None
    if resp.status_code != 200:
        print(f"  HTTP {resp.status_code} {username}")
        return f"http_{resp.status_code}", None

    tmp = out_path.with_suffix(".pgn.part")
    size = 0
    with open(tmp, "wb") as f:
        for chunk in resp.iter_content(chunk_size=65536):
            f.write(chunk)
            size += len(chunk)
    tmp.replace(out_path)
    print(f"  ok      {username}  ({size / 1024:.0f} KB)")
    return ("empty" if size == 0 else "ok"), out_path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--batch", default="batch_1", choices=["batch_1", "batch_2", "all"])
    ap.add_argument("--user", action="append", help="fetch only these usernames (repeatable)")
    ap.add_argument("--force", action="store_true", help="re-download even if cached")
    args = ap.parse_args()

    usernames = args.user or authors_for(args.batch)
    out_dir = RAW_DIR / "lichess"
    out_dir.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers["User-Agent"] = user_agent()
    session.headers["Accept"] = "application/x-chess-pgn"

    print(f"Fetching studies for {len(usernames)} authors (one at a time)...")
    log = {}
    for i, name in enumerate(usernames):
        status, _ = fetch_author(session, name, out_dir, force=args.force)
        log[name] = status
        if status not in ("cached",) and i < len(usernames) - 1:
            time.sleep(PAUSE_SECONDS)

    log_path = out_dir / "_fetch_log.json"
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump({"fetched_at": datetime.now(timezone.utc).isoformat(), "results": log}, f, indent=2)
    problems = {k: v for k, v in log.items() if v not in ("ok", "cached")}
    print(f"Done. {len(log) - len(problems)} ok, {len(problems)} problems. Log: {log_path}")
    for k, v in problems.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
