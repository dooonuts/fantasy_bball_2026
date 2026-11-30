import json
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
        rostered[pid] = {
            "team_id": t["id"],
            "team_abbrev": t.get("abbrev", str(t["id"])),
            "slot_id": e["lineupSlotId"],
        }
        player_objs[pid] = p

for entry in players_raw.get("players", []):
    p = entry.get("player", {})
    pid = p.get("id")
    if pid and pid not in player_objs:
        player_objs[pid] = p

injured_by_nba_team = defaultdict(list)
records = []
for pid, p in player_objs.items():
    pro_tid = p.get("proTeamId", 0)
    if pro_tid == 0:
        continue  # skip non-NBA free agents like KPJ
    act_avg, act_gp = extract_stats(p, 0, 0)
    l7_avg, l7_gp = extract_stats(p, 0, 1)
    proj_avg, proj_gp = extract_stats(p, 1, 0)

    act = parse_line(act_avg)
    l7 = parse_line(l7_avg)
    proj = parse_line(proj_avg)
    if not act and not proj:
        continue

    r_info = rostered.get(pid, {"team_id": 0, "team_abbrev": "FA", "slot_id": -1})
    # Skip retired/inactive FAs with 0 games played
    if r_info["team_id"] == 0 and act_gp == 0:
        continue

    inj = p.get("injuryStatus", "ACTIVE")
    base_min = (proj["MIN"] if proj else 0) or (act["MIN"] if act else 0)
    base_pts = (proj["PTS"] if proj else 0) or (act["PTS"] if act else 0)
    if inj in ("OUT", "SUSPENSION") and base_min >= 22:
        injured_by_nba_team[pro_tid].append(f"{p['fullName']} ({base_pts:.0f}ppg)")

    records.append({
        "id": pid,
        "name": p["fullName"],
        "pro_tid": pro_tid,
        "injury": inj,
        "team_id": r_info["team_id"],
        "team_abbrev": r_info["team_abbrev"],
        "slot_id": r_info["slot_id"],
        "act_gp": int(act_gp),
        "l7_gp": int(l7_gp),
        "proj_gp": int(proj_gp),
        "act": act,
        "l7": l7,
        "proj": proj,
    })

# Hashtag N=200 baseline
non_ir = [r for r in records if r["team_id"] > 0 and r["slot_id"] != 13 and (r["act"] or r["proj"])]
baseline = sorted(non_ir, key=lambda r: (r["act"]["MIN"] if r["act"] else r["proj"]["MIN"]), reverse=True)[:200]
base_lines = [(r["act"] if (r["act"] and r["act_gp"] >= 1) else r["proj"]) for r in baseline]

import math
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

players_out = []
for r in records:
    z_act, zc_act = calc_z(r["act"] if r["act_gp"] >= 1 else None)
    z_l7, _ = calc_z(r["l7"] if r["l7_gp"] >= 1 else None)
    z_proj, zc_proj = calc_z(r["proj"])
    # Blended
    w_act = min(r["act_gp"], 15) / 20.0 if r["act_gp"] > 0 else 0.0
    if not r["proj"] and r["act"]: w_act = 1.0
    elif not r["act"] and r["proj"]: w_act = 0.0
    z_blend = (w_act * (z_act or 0) + (1 - w_act) * (z_proj or 0))
    zc_blend = {c: (w_act * zc_act.get(c, 0) + (1 - w_act) * zc_proj.get(c, 0)) for c in CATS}
    z_punt3 = sum(zc_blend[c] for c in PUNT3)
    mates = [m for m in injured_by_nba_team.get(r["pro_tid"], []) if not m.startswith(r["name"])]
    ref = r["act"] if r["act_gp"] >= 1 else r["proj"]
    players_out.append({
        "name": r["name"],
        "team": r["team_abbrev"],
        "team_id": r["team_id"],
        "slot_id": r["slot_id"],
        "inj": r["injury"],
        "gp": r["act_gp"],
        "min": round(ref["MIN"], 1),
        "pts": round(ref["PTS"], 1),
        "reb": round(ref["REB"], 1),
        "ast": round(ref["AST"], 1),
        "stl": round(ref["STL"], 1),
        "blk": round(ref["BLK"], 1),
        "tpm": round(ref["3PM"], 1),
        "fg": round(ref["FG%"], 3),
        "ft": round(ref["FT%"], 3),
        "to": round(ref["TO"], 1),
        "usg": round(ref["USG_p36"], 1),
        "ts": round(ref["TS%"], 3),
        "proj_ts": round(r["proj"]["TS%"], 3) if r["proj"] else None,
        "z_act": round(z_act, 2) if z_act is not None else None,
        "z_proj": round(z_proj, 2) if z_proj is not None else None,
        "z_blend": round(z_blend, 2),
        "z_punt3": round(z_punt3, 2),
        "z_l7": round(z_l7, 2) if z_l7 is not None else None,
        "mates_out": mates[:2],
    })

# Build 20-team actual & projected summaries
by_team = defaultdict(list)
for r in records:
    if r["team_id"] > 0:
        r["_z_act"], _ = calc_z(r["act"] if r["act_gp"] >= 1 else None)
        r["_z_proj"], _ = calc_z(r["proj"])
        by_team[r["team_id"]].append(r)

def build_team_table(mode):
    rows = []
    for t in league["teams"]:
        tid = t["id"]
        roster = by_team[tid]
        if mode == "actual":
            cands = [r for r in roster if r["slot_id"] != 13 and r["act"] and r["act_gp"] > 0]
            cands.sort(key=lambda x: x["_z_act"] or -99, reverse=True)
            top = cands[:10]
            lines = [r["act"] for r in top]
            zsum = sum((r["_z_act"] or 0) for r in top)
        else:
            cands = [r for r in roster if r["slot_id"] != 13 and r["proj"]]
            cands.sort(key=lambda x: x["_z_proj"] or -99, reverse=True)
            top = cands[:10]
            lines = [r["proj"] for r in top]
            zsum = sum((r["_z_proj"] or 0) for r in top)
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
            "stats": stats, "zsum": round(zsum, 2), "ranks": {}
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
        r["ap_w"], r["ap_l"], r["ap_t"] = aw, al, at
        r["ap_pct"] = round((aw + 0.5 * at) / 19.0, 3)
        r["stats"] = {k: round(v, 3 if "%" in k else 1) for k, v in r["stats"].items()}
    rows.sort(key=lambda x: (x["ap_pct"], x["zsum"]), reverse=True)
    return rows

out = {
    "teams_actual": build_team_table("actual"),
    "teams_proj": build_team_table("proj"),
    "players": sorted(players_out, key=lambda x: x["z_blend"], reverse=True)[:260],
}
with open("dashboard_data.json", "w") as f:
    json.dump(out, f)
print("Exported dashboard_data.json:", len(out["teams_actual"]), "teams,", len(out["players"]), "players")

