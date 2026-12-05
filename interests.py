#!/usr/bin/env python3
"""
Fetch Register of Members' Financial Interests via the official Parliament Members API
(no API key required) and flag potential conflicts of interest on divisions.

Usage:
  python interests.py --fetch       # Fetch and store interests for all tracked MPs
  python interests.py --flag        # Keyword-match interests against division titles
  python interests.py               # Run both in sequence
"""

import argparse
import re
import time

import requests

from db import get_db, init_db

MEMBERS_API = "https://members-api.parliament.uk/api/Members"

# High-conflict categories from the Register (Parliament category names)
_CONFLICT_CATEGORIES = {
    "Employment and earnings",
    "Any other support not included in Category 2(a)",
    "Support linked to an MP but received by a local party organisation",
    "Gifts, benefits and hospitality from UK sources",
    "Gifts and benefits from sources outside the UK",
    "Land and property portfolio",
    "Shareholdings: over 15% of issued share capital",
    "Other shareholdings, valued at over £70,000",
    "Miscellaneous",
}

_SKIP_TERMS = {
    "the", "and", "or", "in", "of", "for", "a", "an", "to", "is", "are",
    "that", "this", "which", "with", "from", "on", "at", "as", "by",
    "parliament", "government", "minister", "policy", "public", "support",
    "pay", "tax", "funding", "services", "committee", "house", "commons",
    "legislation", "amendment", "clause", "bill", "act", "order", "members",
    "registered", "received", "accepted", "donor", "address", "amount",
    "date", "status", "nature", "value", "donation", "private",
    # too common to signal anything useful
    "work", "social", "children", "people", "local", "national", "general",
    "other", "new", "also", "income", "employment", "earnings", "paid",
    "payment", "role", "time", "made", "been", "have", "their", "they",
    "were", "will", "more", "than", "some", "about", "under", "into",
    # geographic boilerplate (appears in every UK address / bill title)
    "united", "kingdom", "england", "wales", "scotland", "london", "street",
    "road", "house", "avenue", "place", "limited", "company", "group",
    # month names (appear in bill dates and interest registration dates)
    "january", "february", "march", "april", "june", "july", "august",
    "september", "october", "november", "december",
    # common financial/registration boilerplate
    "registered", "registration", "director", "individual", "charitable",
    "trust", "foundation", "association",
}


def _extract_keywords(text: str) -> set:
    words = re.findall(r"[A-Za-z]{4,}", text.lower())
    return {w for w in words if w not in _SKIP_TERMS}


def fetch_interests():
    print("=== Fetching financial interests from Parliament Members API ===")
    with get_db() as conn:
        mps = conn.execute("SELECT member_id, name FROM mps").fetchall()

    for mp in mps:
        print(f"  {mp['name']} (member {mp['member_id']}) ...", end=" ", flush=True)
        try:
            url = f"{MEMBERS_API}/{mp['member_id']}/RegisteredInterests"
            r = requests.get(url, timeout=30, headers={"Accept": "application/json"})
            r.raise_for_status()
            data = r.json()
            categories = data.get("value", [])

            with get_db() as conn:
                conn.execute("DELETE FROM mp_interests WHERE member_id = ?", (mp["member_id"],))
                count = 0
                for cat in categories:
                    cat_name = cat.get("name", "").strip()
                    for interest in cat.get("interests", []):
                        desc = interest.get("interest", "").strip()
                        if not desc or desc.lower() in ("none", "nil"):
                            continue
                        # Skip deleted interests
                        if interest.get("deletedWhen"):
                            continue
                        conn.execute(
                            "INSERT INTO mp_interests (member_id, category, description) VALUES (?, ?, ?)",
                            (mp["member_id"], cat_name, desc),
                        )
                        count += 1
            print(f"{count} interests stored")
        except Exception as e:
            print(f"ERROR: {e}")
        time.sleep(0.3)


def flag_conflicts():
    print("\n=== Flagging potential conflicts of interest ===")
    with get_db() as conn:
        mps = conn.execute("SELECT member_id, name FROM mps").fetchall()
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
        print("  All analysed divisions already flagged (or none)")
        return

    print(f"  Checking {len(divs)} divisions x {len(mps)} MPs")
    flags_added = 0

    with get_db() as conn:
        interests_by_mp: dict = {}
        for row in conn.execute("SELECT member_id, category, description FROM mp_interests").fetchall():
            interests_by_mp.setdefault(row["member_id"], []).append(dict(row))

    for div in divs:
        div_kw = _extract_keywords(div["title"])
        if not div_kw:
            continue
        for mp in mps:
            for interest in interests_by_mp.get(mp["member_id"], []):
                cat = interest["category"]
                if not any(hc.lower() in cat.lower() for hc in _CONFLICT_CATEGORIES):
                    continue
                overlap = div_kw & _extract_keywords(interest["description"])
                # Require at least 2 overlapping words, each ≥5 chars (filters noise like "work/social")
                significant = {w for w in overlap if len(w) >= 5}
                if len(significant) >= 2:
                    with get_db() as conn:
                        try:
                            conn.execute("""
                                INSERT INTO division_interest_flags
                                    (division_id, member_id, category, match_reason)
                                VALUES (?, ?, ?, ?)
                            """, (div["division_id"], mp["member_id"], cat,
                                  f"Keywords: {', '.join(sorted(overlap)[:5])}"))
                            flags_added += 1
                        except Exception:
                            pass
                    break  # one flag per MP per division

    print(f"  Added {flags_added} conflict flags")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Parliament Members API financial interests")
    parser.add_argument("--fetch", action="store_true", help="Fetch interests from Parliament API")
    parser.add_argument("--flag",  action="store_true", help="Flag conflicts against division titles")
    args = parser.parse_args()

    init_db()
    run_all = not (args.fetch or args.flag)
    if args.fetch or run_all: fetch_interests()
    if args.flag  or run_all: flag_conflicts()
