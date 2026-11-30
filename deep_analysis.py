import json
from analyze_league import build_player_pool, compute_zscores, analyze_teams, CATS

pool = build_player_pool()
pool, lg_fg, lg_ft = compute_zscores(pool)
team_profiles = analyze_teams(pool)

PUNT_3 = {"REB", "BLK", "FG%"}
CORE_6 = [c for c in CATS if c not in PUNT_3]  # PTS, AST, STL, 3PM, FT%, TO

for p in pool:
    p["z_punt3"] = sum(p["z"][c] for c in CORE_6)

print("=== TOP 10 FREE AGENTS (ACTUAL GP & PUNT-3 FIT) ===")
fas = sorted([p for p in pool if p["team_id"] == 0], key=lambda x: max(x["z_total"], x["z_punt3"]), reverse=True)[:15]
for p in fas:
    print(
        f"  {p['name']:22s} | 9CAT Z={p['z_total']:+5.2f} | Punt3 Z={p['z_punt3']:+5.2f} | "
        f"actGP={p['act_gp']:2.0f} projGP={p['proj_gp']:2.0f} | "
        f"PTS={p['PTS']:4.1f} AST={p['AST']:3.1f} STL={p['STL']:3.1f} 3PM={p['3PM']:3.1f} FT={p['FT%']:.3f} | {p['injury']}"
    )

print("\n=== DDT HEALTHY PROJECTION (TOP 10 INCL. IR STASHES) ===")
ddt = [t for t in team_profiles if t["id"] == 20][0]
healthy_top10 = sorted(ddt["roster"], key=lambda x: x["z_punt3"], reverse=True)[:10]
for p in healthy_top10:
    print(f"  {p['name']:22s} | 9CAT Z={p['z_total']:+5.2f} | Punt3 Z={p['z_punt3']:+5.2f} | {p['injury']}")

# Recalculate DDT's category ranks if healthy_top10 are active
healthy_stats = {
    "PTS": sum(p["PTS"] for p in healthy_top10),
    "REB": sum(p["REB"] for p in healthy_top10),
    "AST": sum(p["AST"] for p in healthy_top10),
    "STL": sum(p["STL"] for p in healthy_top10),
    "BLK": sum(p["BLK"] for p in healthy_top10),
    "3PM": sum(p["3PM"] for p in healthy_top10),
    "TO": sum(p["TO"] for p in healthy_top10),
    "FG%": sum(p["FGM"] for p in healthy_top10) / sum(p["FGA"] for p in healthy_top10),
    "FT%": sum(p["FTM"] for p in healthy_top10) / sum(p["FTA"] for p in healthy_top10),
}
print("\nDDT Healthy Top-10 Category Ranks vs Current League:")
for c in CATS:
    better = 1
    for opp in team_profiles:
        if opp["id"] == 20:
            continue
        if c == "TO":
            if opp["stats"][c] < healthy_stats[c]:
                better += 1
        else:
            if opp["stats"][c] > healthy_stats[c]:
                better += 1
    print(f"  {c:4s}: {healthy_stats[c]:7.3f} -> Rank {better:2d}/20 (was {ddt['cat_ranks'][c]:2d}/20)")

# Top Trade Targets for DDT (players on other teams with highest Punt3 Z-score minus 9CAT Z-score, or high Punt3 Z)
print("\n=== BEST PUNT-3 (REB/BLK/FG%) TARGETS ON OTHER TEAMS ===")
targets = [p for p in pool if p["team_id"] not in (0, 20) and p["z_punt3"] > 2.5]
targets.sort(key=lambda x: x["z_punt3"], reverse=True)
for p in targets[:25]:
    print(
        f"  {p['name']:22s} ({p['team_abbrev']:4s}) | Punt3 Z={p['z_punt3']:+5.2f} | 9CAT Z={p['z_total']:+5.2f} | "
        f"PTS={p['PTS']:4.1f} AST={p['AST']:3.1f} STL={p['STL']:3.1f} 3PM={p['3PM']:3.1f} FT={p['FT%']:.3f} TO={p['TO']:3.1f}"
    )

# Expanded 1-for-1 Trade Finder
print("\n=== EXPANDED 1-FOR-1 TRADES (FAIR 9CAT VALUE, MUTUAL BUILD FIT) ===")
trades_1v1 = []
for opp in team_profiles:
    if opp["id"] == 20:
        continue
    opp_core = sorted(CATS, key=lambda c: opp["cat_ranks"][c])[:5]
    for p_out in ddt["roster"]:
        if p_out["z_total"] < -1.5:
            continue
        for p_in in opp["roster"]:
            if p_in["z_total"] < -1.5:
                continue
            z_diff = p_in["z_total"] - p_out["z_total"]
            if abs(z_diff) > 1.1:
                continue
            my_gain = p_in["z_punt3"] - p_out["z_punt3"]
            opp_gain = sum(p_out["z"][c] - p_in["z"][c] for c in opp_core)
            if my_gain > 0.35 and opp_gain > 0.25:
                trades_1v1.append((my_gain + opp_gain, opp["abbrev"], opp["name"], opp_core, p_out, p_in, my_gain, opp_gain, z_diff))

trades_1v1.sort(reverse=True, key=lambda x: x[0])
seen = set()
cnt = 0
for syn, abbrev, oname, ocore, pout, pin, mg, og, zd in trades_1v1:
    key = (pout["name"], pin["name"])
    if key in seen:
        continue
    seen.add(key)
    print(
        f"  Give {pout['name']:20s} (Z={pout['z_total']:+5.2f}, P3={pout['z_punt3']:+5.2f}) <-> "
        f"Get {pin['name']:20s} (Z={pin['z_total']:+5.2f}, P3={pin['z_punt3']:+5.2f}) [{abbrev}] | "
        f"DDT Punt3 {mg:+4.2f}, Opp Core5 {og:+4.2f} {ocore}"
    )
    cnt += 1
    if cnt >= 15:
        break

# 2-for-1 Consolidation Trades (DDT gives 2 players for 1 upgrade, assuming DDT picks up Kevin Porter Jr. Z=+1.29 / P3=+1.27)
print("\n=== 2-FOR-1 CONSOLIDATION TRADES (DDT GIVES 2, GETS 1 STAR + OPENS ROSTER SPOT) ===")
kpj = [p for p in pool if p["name"] == "Kevin Porter Jr."][0]
trades_2v1 = []
ddt_tradeable = [p for p in ddt["roster"] if p["z_total"] > -1.0]
for opp in team_profiles:
    if opp["id"] == 20:
        continue
    opp_core = sorted(CATS, key=lambda c: opp["cat_ranks"][c])[:5]
    opp_worst = min(opp["active"], key=lambda x: x["z_total"])
    for i in range(len(ddt_tradeable)):
        for j in range(i + 1, len(ddt_tradeable)):
            p1, p2 = ddt_tradeable[i], ddt_tradeable[j]
            for pin in opp["roster"]:
                if pin["z_total"] < 2.5:
                    continue
                # Compare (p1 + p2) vs (pin + opp_worst) for opp, and (pin + kpj) vs (p1 + p2) for DDT
                opp_z_gain = (p1["z_total"] + p2["z_total"]) - (pin["z_total"] + opp_worst["z_total"])
                if not (-0.8 <= opp_z_gain <= 1.8):
                    continue
                my_p3_gain = (pin["z_punt3"] + kpj["z_punt3"]) - (p1["z_punt3"] + p2["z_punt3"])
                opp_core_gain = sum((p1["z"][c] + p2["z"][c]) - (pin["z"][c] + opp_worst["z"][c]) for c in opp_core)
                if my_p3_gain > 0.8 and opp_core_gain > 0.5:
                    trades_2v1.append((my_p3_gain + opp_core_gain, opp["abbrev"], p1, p2, pin, my_p3_gain, opp_core_gain, opp_z_gain))

trades_2v1.sort(reverse=True, key=lambda x: x[0])
seen2 = set()
cnt2 = 0
for syn, abbrev, p1, p2, pin, mg, og, ozg in trades_2v1:
    key = (p1["name"], p2["name"], pin["name"])
    if key in seen2:
        continue
    seen2.add(key)
    print(
        f"  Give {p1['name']} + {p2['name']} (Z={p1['z_total']:+.2f},{p2['z_total']:+.2f}) -> "
        f"Get {pin['name']} (Z={pin['z_total']:+.2f}, P3={pin['z_punt3']:+.2f}) [{abbrev}] | "
        f"DDT Punt3(+KPJ) {mg:+4.2f}, Opp NetZ {ozg:+4.2f}"
    )
    cnt2 += 1
    if cnt2 >= 12:
        break

