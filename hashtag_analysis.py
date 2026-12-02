import csv
import json
import math
import os
from collections import defaultdict

CATS = ["PTS", "REB", "AST", "STL", "BLK", "3PM", "FG%", "FT%", "TO"]
PUNT3 = {"PTS", "AST", "STL", "3PM", "FT%", "TO"}

def norm_name(s):
    rep = {"ü": "u", "é": "e", "á": "a", "ć": "c", "č": "c", "š": "s", "ž": "z", "ö": "o", "í": "i", "ó": "o", "ñ": "n"}
    ALIASES = {
        "nicolas claxton": "nic claxton",
        "alexandre sarr": "alex sarr",
        "ron holland ii": "ronald holland ii",
        "gg jackson ii": "gg jackson",
    }
    s = s.lower().strip()
    for k, v in rep.items():
        s = s.replace(k, v)
    s = s.replace(".", "").replace("'", "")
    return ALIASES.get(s, s)

HT_CSV = os.environ.get("HT_CSV", "hashtag_top300.csv")  # refresh_dashboard.py sets this for BLEND builds
ht_rows = []
if os.path.exists(HT_CSV):
    with open(HT_CSV) as f:
        ht_rows = list(csv.DictReader(f))

ht_by_name = {}
ht_list = []
for r in ht_rows:
    p = {
        "rank": int(r["rank"]),
        "name": r["name"],
        "pos": r["pos"],
        "nba": r["nba"],
        "gp": int(r["gp"]),
        "mpg": float(r["mpg"]),
        "FG%": float(r["fg"]),
        "FGA": float(r["fga"]),
        "FGM": float(r["fg"]) * float(r["fga"]),
        "FT%": float(r["ft"]),
        "FTA": float(r["fta"]),
        "FTM": float(r["ft"]) * float(r["fta"]),
        "3PM": float(r["tpm"]),
        "PTS": float(r["pts"]),
        "REB": float(r["reb"]),
        "AST": float(r["ast"]),
        "STL": float(r["stl"]),
        "BLK": float(r["blk"]),
        "TO": float(r["to"]),
        "ht_total": float(r["total"]),
    }
    ht_list.append(p)
    ht_by_name[norm_name(p["name"])] = p

# Compute Punt-3 Z-scores using full 300-player Hashtag baseline (safe fallback if not uploaded yet)
top200 = ht_list
if top200:
    lg_fg = sum(p["FGM"] for p in top200) / max(1e-9, sum(p["FGA"] for p in top200))
    lg_ft = sum(p["FTM"] for p in top200) / max(1e-9, sum(p["FTA"] for p in top200))
else:
    lg_fg, lg_ft = 0.47, 0.78

def cat_val(p, c):
    if c == "FG%": return (p["FG%"] - lg_fg) * p["FGA"]
    if c == "FT%": return (p["FT%"] - lg_ft) * p["FTA"]
    return p[c]

means, stds = {}, {}
for c in CATS:
    if top200:
        vals = [cat_val(p, c) for p in top200]
        m = sum(vals) / len(vals)
        v = sum((x - m) ** 2 for x in vals) / len(vals)
        means[c] = m
        stds[c] = math.sqrt(v) or 1.0
    else:
        means[c], stds[c] = 0.0, 1.0

for p in ht_list:
    z = {}
    for c in CATS:
        val = (cat_val(p, c) - means[c]) / stds[c]
        z[c] = -val if c == "TO" else val
    p["z"] = z
    p["z_punt3"] = sum(z[c] for c in PUNT3)

# Match to ESPN League Rosters
with open("league_data.json") as f:
    league = json.load(f)
with open("players_data.json") as f:
    players_raw = json.load(f)

rostered = {}
for t in league["teams"]:
    for e in t["roster"]["entries"]:
        pl = e["playerPoolEntry"]["player"]
        n = norm_name(pl["fullName"])
        rostered[n] = {"team_id": t["id"], "abbrev": t["abbrev"], "name": t["name"], "slot": e["lineupSlotId"], "inj": pl.get("injuryStatus", "ACTIVE")}
        if n in ht_by_name:
            ht_by_name[n]["espn_team_id"] = t["id"]
            ht_by_name[n]["espn_abbrev"] = t["abbrev"]
            ht_by_name[n]["slot"] = e["lineupSlotId"]
            ht_by_name[n]["inj"] = pl.get("injuryStatus", "ACTIVE")

for p in ht_list:
    p.setdefault("espn_team_id", 0)
    p.setdefault("espn_abbrev", "FA")
    p.setdefault("slot", -1)
    p.setdefault("inj", "ACTIVE")

# 20-Team Rankings (Top 10 Incl. IR using Hashtag Projections)
by_team = defaultdict(list)
for p in ht_list:
    if p["espn_team_id"] > 0:
        by_team[p["espn_team_id"]].append(p)

team_rows = []
for t in league["teams"]:
    tid = t["id"]
    roster = sorted(by_team[tid], key=lambda x: x["ht_total"], reverse=True)
    top10 = roster[:10]
    stats = {
        "PTS": sum(p["PTS"] for p in top10),
        "REB": sum(p["REB"] for p in top10),
        "AST": sum(p["AST"] for p in top10),
        "STL": sum(p["STL"] for p in top10),
        "BLK": sum(p["BLK"] for p in top10),
        "3PM": sum(p["3PM"] for p in top10),
        "TO": sum(p["TO"] for p in top10),
        "FG%": (sum(p["FGM"] for p in top10) / sum(p["FGA"] for p in top10)) if sum(p["FGA"] for p in top10) > 0 else 0.0,
        "FT%": (sum(p["FTM"] for p in top10) / sum(p["FTA"] for p in top10)) if sum(p["FTA"] for p in top10) > 0 else 0.0,
    }
    rec = t.get("record", {}).get("overall", {})
    team_rows.append({
        "id": tid, "abbrev": t["abbrev"], "name": t["name"],
        "rec": f"{rec.get('wins',0)}-{rec.get('losses',0)}-{rec.get('ties',0)}",
        "roster": roster, "top10": top10, "stats": stats,
        "ht_sum": sum(p["ht_total"] for p in top10),
        "ranks": {}
    })

for c in CATS:
    sr = sorted(team_rows, key=lambda x: x["stats"][c], reverse=(c != "TO"))
    for idx, r in enumerate(sr, 1):
        r["ranks"][c] = idx

for r in team_rows:
    aw, al, at = 0, 0, 0
    for opp in team_rows:
        if opp["id"] == r["id"]: continue
        cw = sum(1 for c in CATS if (r["stats"][c] < opp["stats"][c] if c == "TO" else r["stats"][c] > opp["stats"][c]))
        cl = sum(1 for c in CATS if (r["stats"][c] > opp["stats"][c] if c == "TO" else r["stats"][c] < opp["stats"][c]))
        if cw > cl: aw += 1
        elif cl > cw: al += 1
        else: at += 1
    r["ap_w"], r["ap_l"], r["ap_t"] = aw, al, at

team_rows.sort(key=lambda x: (x["ap_w"], x["ht_sum"]), reverse=True)
print("=== HASHTAG TOP-10 (INCL. IR) 20-TEAM POWER RANKINGS ===")
for i, r in enumerate(team_rows, 1):
    rk = " ".join(f"{c}:{r['ranks'][c]:2d}" for c in CATS)
    ap_str = f"{r['ap_w']:2d}-{r['ap_l']:2d}-{r['ap_t']}" if r["ap_t"] else f"{r['ap_w']:2d}-{r['ap_l']:2d}  "
    print(f"{i:2d}. {r['abbrev']:4s} {r['name'][:26]:26s} | Rec {r['rec']} | AllPlay {ap_str} | HTsum={r['ht_sum']:+6.2f} | {rk}")

ddt = [r for r in team_rows if r["id"] == 20][0]
print("\n=== DDT ROSTER (HASHTAG RANK & PUNT-3 VALUE) ===")
for p in ddt["roster"]:
    print(f"  #{p['rank']:3d} {p['name']:22s} | HT={p['ht_total']:+5.2f} | Punt3={p['z_punt3']:+5.2f} | PTS={p['PTS']:4.1f} AST={p['AST']:3.1f} STL={p['STL']:3.1f} 3PM={p['3PM']:3.1f} FT={p['FT%']:.3f} TO={p['TO']:3.1f} | {p['inj']}")

print("\n=== TOP 10 FREE AGENTS ON HASHTAG ===")
fas = [p for p in ht_list if p["espn_team_id"] == 0]
for p in sorted(fas, key=lambda x: x["ht_total"], reverse=True)[:10]:
    print(f"  #{p['rank']:3d} {p['name']:22s} | HT={p['ht_total']:+5.2f} | Punt3={p['z_punt3']:+5.2f} | PTS={p['PTS']:4.1f} REB={p['REB']:4.1f} AST={p['AST']:3.1f} STL={p['STL']:3.1f} BLK={p['BLK']:3.1f} 3PM={p['3PM']:3.1f}")

# Hashtag 1-for-1 and 2-for-1 Trade Finder
print("\n=== HASHTAG-BASED 1-FOR-1 TRADES FOR DDT ===")
t1 = []
for opp in team_rows:
    if opp["id"] == 20: continue
    opp_core = sorted(CATS, key=lambda c: opp["ranks"][c])[:5]
    for pout in ddt["roster"]:
        for pin in opp["roster"]:
            if abs(pin["ht_total"] - pout["ht_total"]) > 1.2: continue
            mg = pin["z_punt3"] - pout["z_punt3"]
            og = sum(pout["z"][c] - pin["z"][c] for c in opp_core)
            if mg > 0.5 and og > 0.3:
                t1.append((mg + og, opp["abbrev"], pout, pin, mg, og, opp_core))
t1.sort(reverse=True, key=lambda x: x[0])
seen = set()
for _, ab, pout, pin, mg, og, oc in t1:
    if (pout["name"], pin["name"]) in seen: continue
    seen.add((pout["name"], pin["name"]))
    print(f"  Give #{pout['rank']:3d} {pout['name']:20s} (HT={pout['ht_total']:+5.2f}, P3={pout['z_punt3']:+5.2f}) <-> Get #{pin['rank']:3d} {pin['name']:20s} (HT={pin['ht_total']:+5.2f}, P3={pin['z_punt3']:+5.2f}) [{ab}] | DDT P3 {mg:+.2f}, Opp {og:+.2f} {oc}")
    if len(seen) >= 12: break

print("\n=== HASHTAG-BASED 2-FOR-1 CONSOLIDATION TRADES ===")
# Best active FA on Hashtag for Punt3
best_fa = max([p for p in fas if p["rank"] <= 250], key=lambda x: x["z_punt3"], default=None)
t2 = []
for opp in (team_rows if best_fa else []):
    if opp["id"] == 20: continue
    opp_core = sorted(CATS, key=lambda c: opp["ranks"][c])[:5]
    opp_worst = opp["top10"][-1]
    for i in range(len(ddt["roster"])):
        for j in range(i + 1, len(ddt["roster"])):
            p1, p2 = ddt["roster"][i], ddt["roster"][j]
            if p1["ht_total"] < -1.5 or p2["ht_total"] < -1.5: continue
            for pin in opp["roster"]:
                if pin["ht_total"] < 2.2: continue
                opp_net = (p1["ht_total"] + p2["ht_total"]) - (pin["ht_total"] + opp_worst["ht_total"])
                if not (-0.6 <= opp_net <= 1.8): continue
                mg = (pin["z_punt3"] + best_fa["z_punt3"]) - (p1["z_punt3"] + p2["z_punt3"])
                og = sum((p1["z"][c] + p2["z"][c]) - (pin["z"][c] + opp_worst["z"][c]) for c in opp_core)
                if mg > 0.8 and og > 0.4:
                    t2.append((mg + og, opp["abbrev"], p1, p2, pin, mg, opp_net))
t2.sort(reverse=True, key=lambda x: x[0])
seen2 = set()
for _, ab, p1, p2, pin, mg, onet in t2:
    if (p1["name"], p2["name"], pin["name"]) in seen2: continue
    seen2.add((p1["name"], p2["name"], pin["name"]))
    print(f"  Give {p1['name']} (#{p1['rank']}) + {p2['name']} (#{p2['rank']}) -> Get #{pin['rank']} {pin['name']} (HT={pin['ht_total']:+5.2f}, P3={pin['z_punt3']:+5.2f}) [{ab}] | DDT P3(+{best_fa['name']}) {mg:+.2f}, Opp NetHT {onet:+.2f}")
    if len(seen2) >= 12: break
