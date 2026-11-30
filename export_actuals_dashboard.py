import json
import math
from collections import defaultdict
from roster_and_trends import extract_stats, parse_line, CATS

with open("league_data.json") as f:
    league = json.load(f)
with open("players_data.json") as f:
    players_raw = json.load(f)

rostered = {}
player_objs = {}
for t in league["teams"]:
    for e in t["roster"]["entries"]:
        p = e["playerPoolEntry"]["player"]
        pid = p["id"]
        rostered[pid] = {"team_id": t["id"], "team_abbrev": t.get("abbrev", str(t["id"])), "slot_id": e["lineupSlotId"]}
        player_objs[pid] = p

for entry in players_raw.get("players", []):
    p = entry.get("player", {})
    pid = p.get("id")
    if pid and pid not in player_objs:
        player_objs[pid] = p

injured_by_nba = defaultdict(list)
records = []
for pid, p in player_objs.items():
    pro_tid = p.get("proTeamId", 0)
    if pro_tid == 0:
        continue
    act_avg, act_gp = extract_stats(p, 0, 0)
    l7_avg, l7_gp = extract_stats(p, 0, 1)
    l15_avg, l15_gp = extract_stats(p, 0, 2)
    act = parse_line(act_avg)
    l7 = parse_line(l7_avg)
    l15 = parse_line(l15_avg)
    if not act or act_gp == 0:
        continue
    r_info = rostered.get(pid, {"team_id": 0, "team_abbrev": "FA", "slot_id": -1})
    inj = p.get("injuryStatus", "ACTIVE")
    if inj in ("OUT", "SUSPENSION") and act["MIN"] >= 22:
        injured_by_nba[pro_tid].append(f"{p['fullName']} ({act['PTS']:.0f}ppg)")
    records.append({
        "id": pid, "name": p["fullName"], "pro_tid": pro_tid, "inj": inj,
        "team_id": r_info["team_id"], "team_abbrev": r_info["team_abbrev"], "slot_id": r_info["slot_id"],
        "gp": int(act_gp), "l7_gp": int(l7_gp), "l15_gp": int(l15_gp),
        "act": act, "l7": l7, "l15": l15,
    })

rostered_played = [r for r in records if r["team_id"] > 0 and r["gp"] >= 3]
baseline = sorted(rostered_played, key=lambda r: r["act"]["MIN"], reverse=True)[:200]
base_lines = [r["act"] for r in baseline]
lg_fg = sum(l["FGM"] for l in base_lines) / sum(l["FGA"] for l in base_lines)
lg_ft = sum(l["FTM"] for l in base_lines) / sum(l["FTA"] for l in base_lines)

def cat_val(line, cat):
    if cat == "FG%": return (line["FG%"] - lg_fg) * line["FGA"]
    if cat == "FT%": return (line["FT%"] - lg_ft) * line["FTA"]
    return line[cat]

means, stds = {}, {}
for cat in CATS:
    vals = [cat_val(l, cat) for l in base_lines]
    m = sum(vals) / len(vals)
    v = sum((x - m) ** 2 for x in vals) / len(vals)
    means[cat] = m
    stds[cat] = math.sqrt(v) if v > 0 else 1.0

def calc_z(line):
    if not line: return None, {}
    z = {}
    for cat in CATS:
        val = (cat_val(line, cat) - means[cat]) / stds[cat]
        z[cat] = -val if cat == "TO" else val
    return sum(z.values()), z

PUNT3 = {"PTS", "AST", "STL", "3PM", "FT%", "TO"}
for r in records:
    r["z_act"], r["zc_act"] = calc_z(r["act"])
    r["z_punt3"] = sum(r["zc_act"][c] for c in PUNT3)
    r["z_l7"], _ = calc_z(r["l7"] if r["l7_gp"] >= 1 else None)
    r["z_l15"], _ = calc_z(r["l15"] if r["l15_gp"] >= 1 else None)

by_team = defaultdict(list)
for r in records:
    if r["team_id"] > 0:
        by_team[r["team_id"]].append(r)

def build_teams(incl_ir):
    rows = []
    for t in league["teams"]:
        tid = t["id"]
        cands = [r for r in by_team[tid] if r["gp"] >= (3 if incl_ir else 1) and (incl_ir or r["slot_id"] != 13)]
        cands.sort(key=lambda x: x["z_act"], reverse=True)
        top = cands[:10]
        lines = [r["act"] for r in top]
        stats = {
            "PTS": sum(l["PTS"] for l in lines),
            "REB": sum(l["REB"] for l in lines),
            "AST": sum(l["AST"] for l in lines),
            "STL": sum(l["STL"] for l in lines),
            "BLK": sum(l["BLK"] for l in lines),
            "3PM": sum(l["3PM"] for l in lines),
            "TO": sum(l["TO"] for l in lines),
            "FG%": sum(l["FGM"] for l in lines) / sum(l["FGA"] for l in lines),
            "FT%": sum(l["FTM"] for l in lines) / sum(l["FTA"] for l in lines),
        }
        rec = t.get("record", {}).get("overall", {})
        rows.append({
            "id": tid, "abbrev": t["abbrev"], "name": t["name"],
            "rec": f"{rec.get('wins',0)}-{rec.get('losses',0)}-{rec.get('ties',0)}",
            "stats": stats, "zsum": round(sum(r["z_act"] for r in top), 2), "ranks": {}
        })
    for c in CATS:
        sr = sorted(rows, key=lambda x: x["stats"][c], reverse=(c != "TO"))
        for idx, r in enumerate(sr, 1):
            r["ranks"][c] = idx
    for r in rows:
        aw, al, at = 0, 0, 0
        for opp in rows:
            if opp["id"] == r["id"]: continue
            cw = sum(1 for c in CATS if (r["stats"][c] < opp["stats"][c] if c == "TO" else r["stats"][c] > opp["stats"][c]))
            cl = sum(1 for c in CATS if (r["stats"][c] > opp["stats"][c] if c == "TO" else r["stats"][c] < opp["stats"][c]))
            if cw > cl: aw += 1
            elif cl > cw: al += 1
            else: at += 1
        r["ap_w"], r["ap_l"], r["ap_pct"] = aw, al, round((aw + 0.5 * at) / 19.0, 3)
        r["stats"] = {k: round(v, 3 if "%" in k else 1) for k, v in r["stats"].items()}
    rows.sort(key=lambda x: (x["ap_pct"], x["zsum"]), reverse=True)
    return rows

players_out = []
for r in sorted(records, key=lambda x: x["z_act"], reverse=True):
    if r["gp"] < 3:
        continue
    mates = [m for m in injured_by_nba.get(r["pro_tid"], []) if not m.startswith(r["name"])]
    a = r["act"]
    players_out.append({
        "name": r["name"], "team": r["team_abbrev"], "team_id": r["team_id"], "inj": r["inj"],
        "gp": r["gp"], "min": round(a["MIN"], 1), "pts": round(a["PTS"], 1), "usg": round(a["USG_p36"], 1),
        "ts": round(a["TS%"], 3), "fg": round(a["FG%"], 3), "ft": round(a["FT%"], 3),
        "z_act": round(r["z_act"], 2), "z_punt3": round(r["z_punt3"], 2),
        "z_l15": round(r["z_l15"], 2) if r["z_l15"] is not None else None,
        "z_l7": round(r["z_l7"], 2) if r["z_l7"] is not None else None,
        "l7_min": round(r["l7"]["MIN"], 1) if r["l7"] else None,
        "l7_usg": round(r["l7"]["USG_p36"], 1) if r["l7"] else None,
        "mates_out": mates[:2],
    })

keep = []
seen = set()
for p in players_out:
    if len(keep) < 95 or p["team_id"] == 20 or (p["usg"] >= 20 and p["min"] >= 26 and p["ts"] < 0.555):
        if p["name"] not in seen:
            keep.append(p); seen.add(p["name"])
fas = [p for p in players_out if p["team_id"] == 0 and p["name"] not in seen][:12]

out = {"teams_top10": build_teams(True), "teams_active": build_teams(False), "players": keep + fas}
s = json.dumps(out)
with open("actuals_dashboard.json", "w") as f:
    f.write(s)
print("actuals_dashboard.json:", len(s), "bytes, players:", len(out["players"]))

