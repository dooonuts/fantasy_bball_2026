import json
from hashtag_analysis import ht_list, team_rows, norm_name, CATS
from actuals_only import records as act_records
from playoff_sim import PLAYOFF_SCHED, week_stats

act_by_name = {norm_name(r["name"]): r for r in act_records}

def build_week(w_idx):
    rows = []
    for t in team_rows:
        st, g = week_stats(t["top10"], w_idx)
        rows.append({"id": t["id"], "abbrev": t["abbrev"], "name": t["name"], "games": g, "stats": st, "ranks": {}})
    for c in CATS:
        sr = sorted(rows, key=lambda x: x["stats"][c], reverse=(c != "TO"))
        for idx, r in enumerate(sr, 1):
            r["ranks"][c] = idx
    for r in rows:
        aw = sum(1 for opp in rows if opp["id"] != r["id"] and sum(1 for c in CATS if (r["stats"][c] < opp["stats"][c] if c == "TO" else r["stats"][c] > opp["stats"][c])) >= 5)
        r["ap_w"] = aw
        r["ap_l"] = 19 - aw
        r["ap_pct"] = round(aw / 19.0, 3)
        r["stats"] = {k: round(v, 3 if "%" in k else 1) for k, v in r["stats"].items() if k in CATS}
    rows.sort(key=lambda x: (x["ap_w"], x["games"]), reverse=True)
    return rows

players_out = []
seen = set()
for p in ht_list:
    n = norm_name(p["name"])
    if p["rank"] > 105 and p["espn_team_id"] not in (20, 0):
        continue
    if p["espn_team_id"] == 0 and p["rank"] > 235:
        continue
    if n in seen:
        continue
    seen.add(n)
    ar = act_by_name.get(n)
    sc = PLAYOFF_SCHED.get(p["nba"], (0, 0, 0))
    players_out.append({
        "rk": p["rank"], "name": p["name"], "nba": p["nba"],
        "po": f"{sc[0]}-{sc[1]}-{sc[2]}", "pot": sum(sc),
        "team": p["espn_abbrev"], "tid": p["espn_team_id"], "inj": p["inj"],
        "ht": round(p["ht_total"], 2), "p3": round(p["z_punt3"], 2),
        "act_z": round(ar["z_act"], 2) if ar else None,
        "l7_z": round(ar["z_l7"], 2) if (ar and ar["z_l7"] is not None) else None,
        "usg": round(ar["act"]["USG_p36"], 1) if ar else None,
        "ts": round(ar["act"]["TS%"], 3) if ar else None,
    })

with open("ht_dashboard.json") as f:
    ht_dash = json.load(f)

out = {
    "teams_ht": ht_dash["teams_ht"],
    "teams_actual": ht_dash["teams_actual"],
    "playoffs": {"w19": build_week(0), "w20": build_week(1), "w21": build_week(2)},
    "players": players_out,
}
s = json.dumps(out)
with open("playoff_dashboard.json", "w") as f:
    f.write(s)
print("playoff_dashboard.json:", len(s), "bytes")

