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
    l30_avg, l30_gp = extract_stats(p, 0, 3)
    act = parse_line(act_avg)
    l7 = parse_line(l7_avg)
    l15 = parse_line(l15_avg)
    l30 = parse_line(l30_avg)
    if not act or act_gp == 0:
        continue
    r_info = rostered.get(pid, {"team_id": 0, "team_abbrev": "FA", "slot_id": -1})
    inj = p.get("injuryStatus", "ACTIVE")
    if inj in ("OUT", "SUSPENSION") and act["MIN"] >= 22:
        injured_by_nba[pro_tid].append(f"{p['fullName']} ({act['PTS']:.0f}ppg)")
    records.append({
        "id": pid, "name": p["fullName"], "pro_tid": pro_tid, "inj": inj,
        "team_id": r_info["team_id"], "team_abbrev": r_info["team_abbrev"], "slot_id": r_info["slot_id"],
        "gp": int(act_gp), "l7_gp": int(l7_gp), "l15_gp": int(l15_gp), "l30_gp": int(l30_gp),
        "act": act, "l7": l7, "l15": l15, "l30": l30,
    })

# Hashtag N=200 baseline using 2026-27 ACTUALS ONLY (players with >= 3 GP)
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
    r["z_l7"], r["zc_l7"] = calc_z(r["l7"] if r["l7_gp"] >= 1 else None)
    r["z_l15"], r["zc_l15"] = calc_z(r["l15"] if r["l15_gp"] >= 1 else None)
    r["z_l30"], r["zc_l30"] = calc_z(r["l30"] if r["l30_gp"] >= 1 else None)

by_team = defaultdict(list)
for r in records:
    if r["team_id"] > 0:
        by_team[r["team_id"]].append(r)

print(f"100% Actuals N=200 Baseline: LgFG={lg_fg:.3f}, LgFT={lg_ft:.3f}")
print("\n=== 20-TEAM RANKINGS: TOP 10 PLAYERS INCL. IR (100% ACTUALS, HASHTAG STYLE) ===")
rows = []
for t in league["teams"]:
    tid = t["id"]
    # Top 10 by actual Z (minimum 3 GP so 1-2 game flukes don't distort, or all played)
    cands = [r for r in by_team[tid] if r["gp"] >= 3]
    cands.sort(key=lambda x: x["z_act"], reverse=True)
    top10 = cands[:10]
    stats = {
        "PTS": sum(r["act"]["PTS"] for r in top10),
        "REB": sum(r["act"]["REB"] for r in top10),
        "AST": sum(r["act"]["AST"] for r in top10),
        "STL": sum(r["act"]["STL"] for r in top10),
        "BLK": sum(r["act"]["BLK"] for r in top10),
        "3PM": sum(r["act"]["3PM"] for r in top10),
        "TO": sum(r["act"]["TO"] for r in top10),
        "FG%": sum(r["act"]["FGM"] for r in top10) / sum(r["act"]["FGA"] for r in top10),
        "FT%": sum(r["act"]["FTM"] for r in top10) / sum(r["act"]["FTA"] for r in top10),
    }
    rec = t.get("record", {}).get("overall", {})
    rows.append({
        "id": tid, "abbrev": t["abbrev"], "name": t["name"],
        "rec": f"{rec.get('wins',0)}-{rec.get('losses',0)}-{rec.get('ties',0)}",
        "stats": stats, "zsum": sum(r["z_act"] for r in top10)
    })

for r in rows:
    aw = al = at = 0
    for opp in rows:
        if opp["id"] == r["id"]:
            continue
        cw = sum(1 for c in CATS if (r["stats"][c] < opp["stats"][c] if c == "TO" else r["stats"][c] > opp["stats"][c]))
        cl = sum(1 for c in CATS if (opp["stats"][c] < r["stats"][c] if c == "TO" else opp["stats"][c] > r["stats"][c]))
        if cw > cl: aw += 1
        elif cl > cw: al += 1
        else: at += 1
    r["ap_w"], r["ap_l"], r["ap_t"] = aw, al, at

rows.sort(key=lambda x: (x["ap_w"], x["zsum"]), reverse=True)
for i, r in enumerate(rows, 1):
    ap_str = f"{r['ap_w']:2d}-{r['ap_l']:2d}-{r['ap_t']}" if r["ap_t"] else f"{r['ap_w']:2d}-{r['ap_l']:2d}  "
    print(f"{i:2d}. {r['abbrev']:4s} {r['name'][:26]:26s} | Rec {r['rec']} | AllPlay {ap_str} | ActZsum={r['zsum']:+6.2f}")

print("\n=== PURE ACTUALS BUY-LOWS: HIGH USAGE (USG/36 >= 20, MIN >= 26) & COLD EFFICIENCY (TS% < .550) ===")
cold_usg = [r for r in records if r["gp"] >= 5 and r["act"]["MIN"] >= 26 and r["act"]["USG_p36"] >= 20.0 and r["act"]["TS%"] < 0.555]
cold_usg.sort(key=lambda r: r["act"]["USG_p36"], reverse=True)
for r in cold_usg[:15]:
    print(
        f"  {r['name']:22s} ({r['team_abbrev']:4s}) | GP={r['gp']:2d} MIN={r['act']['MIN']:4.1f} | "
        f"USG/36={r['act']['USG_p36']:4.1f} | TS%={r['act']['TS%']:.3f} FG%={r['act']['FG%']:.3f} | "
        f"ActZ={r['z_act']:+5.2f} Punt3={r['z_punt3']:+5.2f}"
    )

print("\n=== PURE ACTUALS USAGE/ROLE SURGE (L7 MIN & USG/36 UP VS SEASON) ===")
surges = []
for r in records:
    if not r["l7"] or r["gp"] < 5 or r["l7_gp"] < 2:
        continue
    dm = r["l7"]["MIN"] - r["act"]["MIN"]
    du = r["l7"]["USG_p36"] - r["act"]["USG_p36"]
    dz = r["z_l7"] - r["z_act"]
    if dm >= 3.0 or (du >= 2.5 and r["l7"]["MIN"] >= 22):
        mates = [m for m in injured_by_nba.get(r["pro_tid"], []) if not m.startswith(r["name"])]
        surges.append((dz, dm, du, r, mates))
surges.sort(reverse=True, key=lambda x: x[1] + x[2])
for dz, dm, du, r, mates in surges[:15]:
    ctx = f"Teammates OUT: {', '.join(mates[:2])}" if mates else "Organic Role Growth"
    print(
        f"  {r['name']:22s} ({r['team_abbrev']:4s}) | MIN {r['act']['MIN']:4.1f}->{r['l7']['MIN']:4.1f} ({dm:+4.1f}) | "
        f"USG/36 {r['act']['USG_p36']:4.1f}->{r['l7']['USG_p36']:4.1f} ({du:+4.1f}) | Z {r['z_act']:+5.2f}->{r['z_l7']:+5.2f} | {ctx}"
    )

