"""Fetch 2026-27 NBA player Shot Quality (xeFG%) and shot-zone splits from PBPStats."""

import json
import os
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = os.path.join(ROOT, "shot_quality.json")
URL = "https://api.pbpstats.com/get-totals/nba"


def main():
    params = {
        "Season": "2026-27",
        "SeasonType": "Regular Season",
        "Type": "Player",
    }
    r = requests.get(URL, params=params, timeout=30)
    print("PBPStats status:", r.status_code)
    r.raise_for_status()
    rows = r.json().get("multi_row_table_data", [])
    players = []
    for row in rows:
        name = (row.get("Name") or "").strip()
        if not name:
            continue
        rim_a = row.get("AtRimFGA") or 0
        smid_a = row.get("ShortMidRangeFGA") or 0
        lmid_a = row.get("LongMidRangeFGA") or 0
        c3_a = row.get("Corner3FGA") or 0
        a3_a = row.get("Arc3FGA") or 0
        fga = rim_a + smid_a + lmid_a + c3_a + a3_a
        sq = row.get("ShotQualityAvg")
        efg = row.get("EfgPct")
        if fga <= 0 or sq is None or efg is None:
            continue
        players.append({
            "name": name,
            "nba_id": row.get("EntityId"),
            "fga": int(fga),
            "sq": round(float(sq), 4),
            "efg": round(float(efg), 4),
            "sm": round(float(efg) - float(sq), 4),
            "rim_pct": round(rim_a / fga, 3),
            "mid_pct": round((smid_a + lmid_a) / fga, 3),
            "three_pct": round((c3_a + a3_a) / fga, 3),
        })
    with open(OUT_PATH, "w") as f:
        json.dump({"season": "2026-27", "players": players}, f, indent=2)
    print(f"Saved shot_quality.json ({len(players)} players)")


if __name__ == "__main__":
    main()
