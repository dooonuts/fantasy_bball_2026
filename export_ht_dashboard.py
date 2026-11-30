import json
from hashtag_analysis import ht_list, team_rows, norm_name, by_team
from actuals_only import records as act_records

act_by_name = {norm_name(r["name"]): r for r in act_records}

players_out = []
seen = set()
for p in ht_list:
    n = norm_name(p["name"])
    if p["rank"] > 105 and p["espn_team_id"] != 20 and p["espn_team_id"] != 0:
        continue
    if p["espn_team_id"] == 0 and p["rank"] > 235:
        continue
    if n in seen:
        continue
    seen.add(n)
    ar = act_by_name.get(n)
    players_out.append({
        "rk": p["rank"],
        "name": p["name"],
        "team": p["espn_abbrev"],
        "tid": p["espn_team_id"],
        "inj": p["inj"],
        "ht": round(p["ht_total"], 2),
        "p3": round(p["z_punt3"], 2),
        "act_z": round(ar["z_act"], 2) if ar else None,
        "l7_z": round(ar["z_l7"], 2) if (ar and ar["z_l7"] is not None) else None,
        "usg": round(ar["act"]["USG_p36"], 1) if ar else None,
        "ts": round(ar["act"]["TS%"], 3) if ar else None,
        "pts": p["PTS"], "ast": p["AST"], "stl": p["STL"], "tpm": p["3PM"], "ft": p["FT%"], "to": p["TO"],
    })

teams_ht = [{
    "id": r["id"], "abbrev": r["abbrev"], "name": r["name"], "rec": r["rec"],
    "ap_w": r["ap_w"], "ap_l": r["ap_l"], "ap_pct": round(r["ap_w"] / 19.0, 3),
    "zsum": round(r["ht_sum"], 2),
    "stats": {k: round(v, 3 if "%" in k else 1) for k, v in r["stats"].items()},
    "ranks": r["ranks"],
} for r in team_rows]

with open("actuals_dashboard.json") as f:
    act_dash = json.load(f)

out = {"teams_ht": teams_ht, "teams_actual": act_dash["teams_active"], "players": players_out}
s = json.dumps(out)
with open("ht_dashboard.json", "w") as f:
    f.write(s)
print("ht_dashboard.json:", len(s), "bytes, players:", len(players_out))

