"""Fetch 2026-27 and 2025-26 NBA player Shot Quality (xeFG%) and shot-zone splits from PBPStats."""

import json
import os
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = os.path.join(ROOT, "shot_quality.json")
URL = "https://api.pbpstats.com/get-totals/nba"


def fetch_season(season):
    """Fetch player shot-quality rows for one NBA season."""
    params = {
        "Season": season,
        "SeasonType": "Regular Season",
        "Type": "Player",
    }
    r = requests.get(URL, params=params, timeout=30)
    print(f"PBPStats {season} status:", r.status_code)
    r.raise_for_status()
    rows = r.json().get("multi_row_table_data", [])
    out = {}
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
        out[name] = {
            "name": name,
            "nba_id": row.get("EntityId"),
            "fga": int(fga),
            "sq": round(float(sq), 4),
            "efg": round(float(efg), 4),
            "sm": round(float(efg) - float(sq), 4),
            "rim_pct": round(rim_a / fga, 3),
            "mid_pct": round((smid_a + lmid_a) / fga, 3),
            "three_pct": round((c3_a + a3_a) / fga, 3),
        }
    return out


def main():
    cur = fetch_season("2026-27")
    prev = fetch_season("2025-26")
    players = []
    for name, row in cur.items():
        p26 = prev.get(name)
        if p26 and p26["fga"] >= 50:
            row["sq_26"] = p26["sq"]
            row["efg_26"] = p26["efg"]
            row["sm_26"] = p26["sm"]
            row["fga_26"] = p26["fga"]
        players.append(row)
    with open(OUT_PATH, "w") as f:
        json.dump({"season": "2026-27", "baseline_season": "2025-26", "players": players}, f, indent=2)
    print(f"Saved shot_quality.json ({len(players)} players)")


if __name__ == "__main__":
    main()
