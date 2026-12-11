"""Download opening and strategy Q&A from Chess Stack Exchange.

Uses the official Stack Exchange API (api.stackexchange.com, v2.3, site=chess),
not the website. To stay inside the free quota (about 300 requests per day per
IP without a key), it works in two phases:

  1. list every question's title, tags and score (100 per request, no bodies);
  2. pick the questions about openings or strategy (same opening matcher as
     the other sources, plus strategy tags), and download only their answers,
     with full text, 100 question ids per request.

Progress is saved after every request in data/raw/stackexchange/, so if the
quota runs out you can simply run it again later and it continues where it
stopped. It obeys the API's 'backoff' field (seconds to wait) on every reply.

Optional: a free API key from stackapps.com raises the quota to 10,000/day:
    set CHESS_EXPLAINER_SE_KEY=yourkey      (Windows cmd)
    $env:CHESS_EXPLAINER_SE_KEY="yourkey"   (PowerShell)

Stack Exchange content is licensed CC BY-SA; every passage keeps its author and
answer link.

Usage:
    python -m chess_explainer.fetch_stackexchange
    python -m chess_explainer.fetch_stackexchange --force   # start over
"""

import argparse
import json
import os
import time

import requests

from .common import RAW_DIR, polite_get, user_agent

API = "https://api.stackexchange.com/2.3"
SITE = "chess"
PAUSE_SECONDS = 0.5
PAGE_LIMIT = 25     # deep paging is restricted, so page by date window instead


class QuotaExhausted(Exception):
    pass


def se_get(session, path, params):
    p = {"site": SITE, "pagesize": 100, **params}
    key = os.environ.get("CHESS_EXPLAINER_SE_KEY", "").strip()
    if key:
        p["key"] = key
    resp = polite_get(session, f"{API}{path}", params=p)
    try:
        data = resp.json()
    except ValueError:
        raise SystemExit(f"Unexpected reply from the API (HTTP {resp.status_code}): {resp.text[:200]}")
    if "error_id" in data:
        name = data.get("error_name", "")
        msg = data.get("error_message", "")
        if data["error_id"] == 502 or "throttle" in name or "quota" in msg.lower():
            raise QuotaExhausted(f"{name}: {msg}")
        raise SystemExit(f"API error {data['error_id']} {name}: {msg}")
    if data.get("backoff"):
        print(f"  API asked to wait {data['backoff']}s")
        time.sleep(int(data["backoff"]) + 1)
    else:
        time.sleep(PAUSE_SECONDS)
    if data.get("quota_remaining", 1) <= 0:
        raise QuotaExhausted("daily quota used up")
    return data


def load_state(path):
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"questions_done": False, "todate": None, "answered_qids": []}


def save_state(path, state):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f)


def append_jsonl(path, items):
    with open(path, "a", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")


def read_ids(path, field):
    if not path.exists():
        return {}
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                it = json.loads(line)
                out[it[field]] = it
    return out


def fetch_questions(session, out_dir, state, state_path):
    """Phase 1: every question's title, tags, score, newest first, paging by
    creation date so no request goes beyond page 25."""
    qpath = out_dir / "questions.jsonl"
    seen = set(read_ids(qpath, "question_id"))
    n_req = 0
    while not state["questions_done"]:
        page = 1
        oldest = None
        while True:
            params = {"order": "desc", "sort": "creation", "page": page}
            if state["todate"]:
                params["todate"] = state["todate"]
            data = se_get(session, "/questions", params)
            n_req += 1
            items = [q for q in data.get("items", []) if q["question_id"] not in seen]
            for q in items:
                seen.add(q["question_id"])
            append_jsonl(qpath, items)
            if data.get("items"):
                oldest = min(q["creation_date"] for q in data["items"])
            print(f"  questions: {len(seen)} listed (request {n_req})")
            if not data.get("has_more"):
                state["questions_done"] = True
                break
            if page >= PAGE_LIMIT:
                state["todate"] = oldest   # continue from the oldest seen
                break
            page += 1
        save_state(state_path, state)
    return read_ids(qpath, "question_id")


def fetch_answers(session, out_dir, qids, state, state_path):
    """Phase 2: answers (with bodies) for the selected questions."""
    apath = out_dir / "answers.jsonl"
    done = set(state["answered_qids"])
    todo = [q for q in qids if q not in done]
    seen = set(read_ids(apath, "answer_id"))
    for start in range(0, len(todo), 100):
        batch = todo[start:start + 100]
        ids = ";".join(str(q) for q in batch)
        page = 1
        while True:
            data = se_get(session, f"/questions/{ids}/answers",
                          {"filter": "withbody", "order": "desc", "sort": "votes", "page": page})
            items = [a for a in data.get("items", []) if a["answer_id"] not in seen]
            for a in items:
                seen.add(a["answer_id"])
            append_jsonl(apath, items)
            if not data.get("has_more") or page >= PAGE_LIMIT:
                break
            page += 1
        state["answered_qids"] = sorted(done | set(batch))
        done |= set(batch)
        save_state(state_path, state)
        print(f"  answers: {len(seen)} downloaded, questions done {len(done)}/{len(qids)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="delete earlier downloads and start over")
    args = ap.parse_args()

    from .parse_stackexchange import is_relevant  # same selection rule as the parser

    out_dir = RAW_DIR / "stackexchange"
    out_dir.mkdir(parents=True, exist_ok=True)
    state_path = out_dir / "_state.json"
    if args.force:
        for name in ("questions.jsonl", "answers.jsonl", "_state.json"):
            (out_dir / name).unlink(missing_ok=True)
    state = load_state(state_path)

    session = requests.Session()
    session.headers["User-Agent"] = user_agent()
    try:
        questions = fetch_questions(session, out_dir, state, state_path)
        relevant = [qid for qid, q in questions.items() if is_relevant(q) and q.get("answer_count", 1) > 0]
        print(f"  {len(relevant)} of {len(questions)} questions are about openings or strategy")
        fetch_answers(session, out_dir, relevant, state, state_path)
    except QuotaExhausted as e:
        print(f"\nStopped: {e}\nProgress is saved. Run this again later (the quota resets daily), "
              f"or set CHESS_EXPLAINER_SE_KEY for a larger quota.")
        return
    print("Done.")


if __name__ == "__main__":
    main()
