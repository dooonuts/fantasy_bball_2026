from hashtag_analysis import team_rows, CATS

PLAYOFF_SCHED = {
    "DAL": (4, 4, 4), "MEM": (4, 4, 4), "PHO": (4, 4, 4),
    "ATL": (4, 4, 3), "BOS": (4, 3, 4), "CHA": (4, 3, 4), "DEN": (4, 4, 3),
    "DET": (4, 3, 4), "GS": (4, 3, 4), "LAC": (4, 3, 4), "NO": (4, 4, 3),
    "OKC": (4, 3, 4), "ORL": (3, 4, 4), "PHI": (3, 4, 4), "SAC": (4, 4, 3), "TOR": (3, 4, 4),
    "BKN": (3, 4, 3), "CHI": (3, 3, 4), "HOU": (3, 3, 4), "IND": (3, 4, 3),
    "LAL": (3, 4, 3), "MIA": (4, 3, 3), "MIL": (3, 3, 4), "MIN": (4, 2, 4),
    "NY": (3, 3, 4), "POR": (3, 4, 3), "SA": (3, 4, 3), "UTA": (3, 3, 4), "WAS": (3, 3, 4),
    "CLE": (4, 3, 2),
}

def week_stats(top10, w_idx):
    # w_idx: 0=W19, 1=W20, 2=W21
    tot = {c: 0.0 for c in ["PTS", "REB", "AST", "STL", "BLK", "3PM", "TO", "FGM", "FGA", "FTM", "FTA"]}
    games = 0
    for p in top10:
        g = PLAYOFF_SCHED[p["nba"]][w_idx]
        games += g
        for k in tot:
            tot[k] += p[k] * g
    tot["FG%"] = (tot["FGM"] / tot["FGA"]) if tot["FGA"] > 0 else 0.0
    tot["FT%"] = (tot["FTM"] / tot["FTA"]) if tot["FTA"] > 0 else 0.0
    return tot, games

for w_idx, w_name in [(0, "W19 (QF)"), (1, "W20 (SF)"), (2, "W21 (Finals)")]:
    print(f"\n=== PLAYOFF {w_name} PROJECTED ALL-PLAY (TOP 6 + DDT) ===")
    w_rows = []
    for t in team_rows:
        st, g = week_stats(t["top10"], w_idx)
        w_rows.append({"id": t["id"], "abbrev": t["abbrev"], "name": t["name"], "stats": st, "games": g})
    for r in w_rows:
        aw = sum(1 for opp in w_rows if opp["id"] != r["id"] and sum(1 for c in CATS if (r["stats"][c] < opp["stats"][c] if c == "TO" else r["stats"][c] > opp["stats"][c])) >= 5)
        r["ap_w"] = aw
    w_rows.sort(key=lambda x: (x["ap_w"], x["games"]), reverse=True)
    for i, r in enumerate(w_rows, 1):
        if i <= 6 or r["id"] == 20:
            print(f"  {i:2d}. {r['abbrev']:4s} {r['name'][:25]:25s} | Games={r['games']:2d} | AllPlay {r['ap_w']:2d}-{19-r['ap_w']:2d}")
    ddt_w = [r for r in w_rows if r["id"] == 20][0]
    for opp in w_rows[:4]:
        if opp["id"] == 20: continue
        wc = [c for c in CATS if (ddt_w["stats"][c] < opp["stats"][c] if c == "TO" else ddt_w["stats"][c] > opp["stats"][c])]
        if len(wc) < 5:
            print(f"    -> {w_name} loss to {opp['abbrev']}: {len(wc)}-{9-len(wc)} (Win: {wc})")

# Total 3-week playoff games for DDT Top 10
ddt = [r for r in team_rows if r["id"] == 20][0]
print("\n=== DDT TOP-10 PLAYOFF GAMES ===")
tot_g = 0
for p in ddt["top10"]:
    sc = PLAYOFF_SCHED[p["nba"]]
    tot_g += sum(sc)
    print(f"  {p['name']:22s} ({p['nba']:3s}): {sc[0]}-{sc[1]}-{sc[2]} = {sum(sc)} games")
print(f"  Total Top-10 Playoff Games: {tot_g} (Avg {tot_g/10:.1f} per player)")

