"""Shared helpers: paths, config loading, polite HTTP, and opening-name matching."""

import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
# CHESS_EXPLAINER_DATA lets tests point the pipeline at a scratch folder.
DATA_DIR = Path(os.environ.get("CHESS_EXPLAINER_DATA", ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"

# Lichess and Wikipedia both ask for a User-Agent that identifies the app and a
# contact. Set CHESS_EXPLAINER_CONTACT to your email (or repo URL) before fetching.
UA_TEMPLATE = "CS410-ChessOpeningExplainer/1.0 ({contact})"


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def user_agent():
    contact = os.environ.get("CHESS_EXPLAINER_CONTACT", "").strip()
    if not contact:
        sys.exit(
            "Set CHESS_EXPLAINER_CONTACT to your email or repo URL first, e.g.\n"
            "  export CHESS_EXPLAINER_CONTACT=netid@illinois.edu   (macOS/Linux)\n"
            "  set CHESS_EXPLAINER_CONTACT=netid@illinois.edu      (Windows cmd)\n"
            "Lichess and Wikipedia require a User-Agent with a contact."
        )
    return UA_TEMPLATE.format(contact=contact)


def polite_get(session, url, params=None, stream=False, max_retries=3, timeout=120):
    """GET one URL at a time. On HTTP 429, wait 60s and retry (Lichess API rule)."""
    for attempt in range(max_retries + 1):
        resp = session.get(url, params=params, stream=stream, timeout=timeout)
        if resp.status_code != 429:
            return resp
        resp.close()
        if attempt == max_retries:
            break
        wait = 60 * (attempt + 1)
        print(f"  429 rate limited; waiting {wait}s before retry {attempt + 1}/{max_retries}")
        time.sleep(wait)
    return resp


# ---------------------------------------------------------------- matching ---

def normalize(text):
    """Lowercase, fold accents (Grünfeld -> grunfeld), drop apostrophes, spell
    'defence' as 'defense', and turn all other punctuation into spaces."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("\u2019", "'").replace("'", "")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    text = re.sub(r"\bdefence\b", "defense", text)
    return " " + " ".join(text.split()) + " "


def _contains(norm_text, phrase):
    return normalize(phrase) in norm_text


class OpeningMatcher:
    """Maps free-text titles (study names, chapter names, section headings) to
    an opening family and variation.

    Families come from config/openings.json (the ten target families, with
    hand-written aliases and variations) plus, with include_extras, the other
    opening families in Lichess's opening table (Scotch Game, Pirc Defense, ...).
    When aliases overlap, the longest match wins: 'Nimzo-Indian Defense' is the
    Nimzo-Indian, not the generic 'Indian Defense'."""

    def __init__(self, path=CONFIG_DIR / "openings.json", include_extras=True):
        self.targets = load_json(path)["families"]
        self.families = dict(self.targets)
        if include_extras:
            from .openings_table import extra_families
            for key, fam in extra_families().items():
                if key not in self.families and not self._match(fam["name"], self.targets):
                    self.families[key] = fam
        self._norm = {
            key: ([normalize(a) for a in fam["aliases"]], [normalize(e) for e in fam.get("exclude", [])])
            for key, fam in self.families.items()
        }

    def _match(self, text, families):
        """Families named in text, longest match first, ignoring matches nested
        inside a longer match of another family."""
        t = normalize(text)
        spans = []
        for key, fam in families.items():
            aliases = [normalize(a) for a in fam["aliases"]]
            excludes = [normalize(e) for e in fam.get("exclude", [])]
            if families is self.families:
                aliases, excludes = self._norm[key]
            tt = t
            for ex in excludes:
                tt = tt.replace(ex, " " * len(ex))
            for a in aliases:
                start = tt.find(a)
                while start != -1:
                    spans.append((start, start + len(a), key))
                    start = tt.find(a, start + 1)
        kept = [s for s in spans
                if not any(o[2] != s[2] and o[0] <= s[0] and s[1] <= o[1] and (o[1] - o[0]) > (s[1] - s[0])
                           for o in spans)]
        # the ten target families first, then the longest match
        kept.sort(key=lambda s: (s[2] not in self.targets, -(s[1] - s[0])))
        out = []
        for _, _, key in kept:
            if key not in out:
                out.append(key)
        return out

    def families_in(self, text):
        return self._match(text, self.families)

    def is_target(self, family):
        return family in self.targets

    def family_for(self, *texts):
        """First text that names exactly one family wins. Earlier texts take
        priority (pass the most specific title first)."""
        for text in texts:
            fams = self.families_in(text)
            if len(fams) == 1:
                return fams[0]
        # Fall back to the first text naming any family at all.
        for text in texts:
            fams = self.families_in(text)
            if fams:
                return fams[0]
        return None

    def variation_for(self, family, *texts):
        if family not in self.families:
            return None
        variations = self.families[family].get("variations", {})
        for text in texts:
            t = normalize(text)
            # Longer alias lists first isn't needed; dict order is deliberate
            # (e.g. accelerated_dragon is listed before dragon).
            for key, aliases in variations.items():
                if any(_contains(t, a) for a in aliases):
                    return key
        return None

    def family_name(self, family):
        if family == "general":
            return "General concepts"
        return self.families.get(family, {}).get("name", family)


def word_count(text):
    return len(text.split())
