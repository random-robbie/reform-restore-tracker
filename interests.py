#!/usr/bin/env python3
"""
Fetch Register of Members' Financial Interests via TheyWorkForYou API and flag
potential conflicts of interest on divisions.

Requires a free TheyWorkForYou API key: https://www.theyworkforyou.com/api/key/
Set TWFY_API_KEY env var before running.

Usage:
  python interests.py --map         # Build member_id -> twfy_person_id mapping (run once)
  python interests.py --fetch       # Fetch and store interests for all tracked MPs
  python interests.py --flag        # Keyword-match interests against division titles
  python interests.py               # Run all three in sequence
"""

import argparse
import json
import os
import re
import time

import requests

from db import get_db, init_db

TWFY_BASE = "https://www.theyworkforyou.com/api"
API_KEY   = os.environ.get("TWFY_API_KEY", "")


def _twfy(endpoint: str, **params) -> dict | list:
    if not API_KEY:
        raise RuntimeError("Set TWFY_API_KEY env var — get a free key at https://www.theyworkforyou.com/api/key/")
    params = {"key": API_KEY, "output": "json", **params}
    r = requests.get(f"{TWFY_BASE}/{endpoint}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------------------
# 1. Mapping: Parliament member_id -> TWFY person_id
# ---------------------------------------------------------------------------

def _normalise_name(name: str) -> str:
    """Lowercase, strip titles, collapse whitespace."""
    name = re.sub(r"\b(Sir|Dame|Dr|Rt Hon|The Rt Hon|Lord|Lady|Baron|Baroness)\b", "", name, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", name).strip().lower()


def build_mapping():
    """Match tracked MPs (by name) to TWFY person_ids. Stored in mp_twfy_id column."""
    print("=== Building Parliament member_id -> TWFY person_id mapping ===")

    with get_db() as conn:
        # Add column if missing
        try:
            conn.execute("ALTER TABLE mps ADD COLUMN twfy_person_id INTEGER")
        except Exception:
            pass

        mps = conn.execute("SELECT member_id, name FROM mps").fetchall()

    twfy_mps = _twfy("getMPs", parliament=0)  # all current parliament
    twfy_lookup = {_normalise_name(mp["name"]): mp["person_id"] for mp in twfy_mps}

    matched = 0
    for row in mps:
        norm = _normalise_name(row["name"])
        person_id = twfy_lookup.get(norm)
        if not person_id:
            # Try last-name only as fallback
            last = norm.split()[-1] if norm.split() else norm
            candidates = [(n, pid) for n, pid in twfy_lookup.items() if n.endswith(last)]
            if len(candidates) == 1:
                person_id = candidates[0][1]
                print(f"  Fuzzy match: {row['name']} -> {candidates[0][0]} ({person_id})")

        if person_id:
            with get_db() as conn:
                conn.execute("UPDATE mps SET twfy_person_id = ? WHERE member_id = ?",
                             (person_id, row["member_id"]))
            matched += 1
        else:
            print(f"  WARNING: no TWFY match for {row['name']}")

    print(f"  Mapped {matched}/{len(mps)} MPs")


# ---------------------------------------------------------------------------
# 2. Fetch interests for all tracked MPs
# ---------------------------------------------------------------------------

# High-conflict categories (financial/property/employment)
_CONFLICT_CATEGORIES = {
    "1. Employment and earnings",
    "2. (a) Support linked to an MP but received by a local party organisation",
    "2. (b) Any other support not included in Category 2(a)",
    "3. Gifts, benefits and hospitality from UK sources",
    "4. Visits outside the UK",
    "5. Gifts and benefits from sources outside the UK",
    "6. Land and property portfolio",
    "7. (i) Shareholdings: over 15% of issued share capital",
    "7. (ii) Other shareholdings, valued at over £70,000",
    "8. Miscellaneous",
}


def fetch_interests():
    print("\n=== Fetching financial interests from TheyWorkForYou ===")
    with get_db() as conn:
        mps = conn.execute("SELECT member_id, name, twfy_person_id FROM mps WHERE twfy_person_id IS NOT NULL").fetchall()

    if not mps:
        print("  No TWFY IDs mapped — run with --map first")
        return

    for mp in mps:
        print(f"  {mp['name']} (TWFY {mp['twfy_person_id']}) ...", end=" ", flush=True)
        try:
            info = _twfy("getMPInfo", id=mp["twfy_person_id"])
            interests = info.get("register_member_interests", {})

            with get_db() as conn:
                # Clear old entries for this MP
                conn.execute("DELETE FROM mp_interests WHERE member_id = ?", (mp["member_id"],))
                count = 0
                for category, entries in interests.items():
                    if not isinstance(entries, list):
                        entries = [str(entries)]
                    for entry in entries:
                        entry = str(entry).strip()
                        if not entry or entry in ("None", "nil"):
                            continue
                        conn.execute("""
                            INSERT INTO mp_interests (member_id, category, description)
                            VALUES (?, ?, ?)
                        """, (mp["member_id"], category, entry))
                        count += 1

            print(f"{count} interests stored")
        except Exception as e:
            print(f"ERROR: {e}")
        time.sleep(0.3)  # Stay within rate limits


# ---------------------------------------------------------------------------
# 3. Flag potential conflicts per division
# ---------------------------------------------------------------------------

# Terms to skip — too generic to be meaningful
_SKIP_TERMS = {
    "the", "and", "or", "in", "of", "for", "a", "an", "to", "is", "are",
    "that", "this", "which", "with", "from", "on", "at", "as", "by",
    "parliament", "government", "minister", "policy", "public", "support",
    "pay", "tax", "funding", "services", "committee", "house", "commons",
    "legislation", "amendment", "clause", "bill", "act", "order",
}


def _extract_keywords(text: str) -> set[str]:
    """Extract meaningful multi-character words from an interest description."""
    words = re.findall(r"[A-Za-z]{4,}", text.lower())
    return {w for w in words if w not in _SKIP_TERMS}


def flag_conflicts():
    """Keyword-match MP interests against division titles; store flags."""
    print("\n=== Flagging potential conflicts of interest ===")
    with get_db() as conn:
        mps = conn.execute("SELECT member_id, name FROM mps").fetchall()
        # Only unflagged divisions
        divs = conn.execute("""
            SELECT d.division_id, d.title
            FROM divisions d
            WHERE d.analyzed = 1
              AND d.division_id NOT IN (
                  SELECT DISTINCT division_id FROM division_interest_flags
              )
            ORDER BY d.date DESC
        """).fetchall()

    if not divs:
        print("  All analysed divisions already flagged (or none exist)")
        return

    print(f"  Checking {len(divs)} divisions against interests for {len(mps)} MPs")
    flags_added = 0

    with get_db() as conn:
        # Pre-load all interests
        interests_by_mp: dict[int, list[dict]] = {}
        for row in conn.execute("SELECT member_id, category, description FROM mp_interests").fetchall():
            interests_by_mp.setdefault(row["member_id"], []).append(dict(row))

    for div in divs:
        div_keywords = _extract_keywords(div["title"])
        if not div_keywords:
            continue

        for mp in mps:
            mp_interests_list = interests_by_mp.get(mp["member_id"], [])
            for interest in mp_interests_list:
                cat = interest["category"]
                # Only flag high-conflict categories
                if not any(cat.startswith(hc[:5]) for hc in _CONFLICT_CATEGORIES):
                    continue
                int_keywords = _extract_keywords(interest["description"])
                overlap = div_keywords & int_keywords
                if len(overlap) >= 2:  # require at least 2-word overlap to reduce noise
                    match_reason = f"Keywords: {', '.join(sorted(overlap)[:5])}"
                    with get_db() as conn:
                        try:
                            conn.execute("""
                                INSERT INTO division_interest_flags
                                    (division_id, member_id, category, match_reason)
                                VALUES (?, ?, ?, ?)
                            """, (div["division_id"], mp["member_id"], cat, match_reason))
                            flags_added += 1
                        except Exception:
                            pass  # UNIQUE constraint — already flagged
                    break  # one flag per MP per division

    print(f"  Added {flags_added} conflict flags")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TheyWorkForYou financial interests integration")
    parser.add_argument("--map",   action="store_true", help="Build member_id -> TWFY person_id mapping")
    parser.add_argument("--fetch", action="store_true", help="Fetch interests from TWFY")
    parser.add_argument("--flag",  action="store_true", help="Flag conflicts against division titles")
    args = parser.parse_args()

    init_db()

    run_all = not (args.map or args.fetch or args.flag)
    if args.map  or run_all: build_mapping()
    if args.fetch or run_all: fetch_interests()
    if args.flag  or run_all: flag_conflicts()
