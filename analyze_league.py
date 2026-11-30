import json
import math
from collections import defaultdict

with open("league_data.json") as f:
    league = json.load(f)
with open("players_data.json") as f:
    players_raw = json.load(f)

CATS = ["PTS", "REB", "AST", "STL", "BLK", "3PM", "FG%", "FT%", "TO"]
STAT_MAP = {
    "PTS": "0",
    "BLK": "1",
    "STL": "2",
    "AST": "3",
    "REB": "6",
    "TO": "11",
    "FGM": "13",
    "FGA": "14",
    "FTM": "15",
    "FTA": "16",
    "3PM": "17",
    "FG%": "19",
    "FT%": "20",
    "MIN": "40",
    "GP": "42",
}


def extract_stats(player_obj, source_id, split_id=0):
    for s in player_obj.get("stats", []):
        if (
            s.get("seasonId") == 2027
            and s.get("statSourceId") == source_id
            and s.get("statSplitTypeId") == split_id
        ):
            avg = s.get("averageStats", {})
            tot = s.get("stats", {})
            gp = avg.get("42", tot.get("42", 0))
            if not avg and tot and gp > 0:
                avg = {k: v / gp for k, v in tot.items()}
            return avg, tot, gp
    return {}, {}, 0


def build_player_pool():
    # Map player id -> team_id (0 if FA)
    rostered = {}
    player_objs = {}
    for t in league["teams"]:
        tid = t["id"]
        for e in t["roster"]["entries"]:
            p = e["playerPoolEntry"]["player"]
            pid = p["id"]
            rostered[pid] = {
                "team_id": tid,
                "team_abbrev": t.get("abbrev", str(tid)),
                "team_name": t.get("name", str(tid)),
                "slot_id": e["lineupSlotId"],
            }
            player_objs[pid] = p

    for entry in players_raw.get("players", []):
        p = entry.get("player", {})
        pid = p.get("id")
        if pid and pid not in player_objs:
            player_objs[pid] = p

    pool = []
    for pid, p in player_objs.items():
        act_avg, act_tot, act_gp = extract_stats(p, 0, 0)
        proj_avg, proj_tot, proj_gp = extract_stats(p, 1, 0)

        # Blend actuals and projections for ROS per-game expectation
        # Weight actuals by min(act_gp, 15) / 20 so early hot/cold streaks regress toward projections
        w_act = min(act_gp, 15) / 20.0 if act_gp > 0 else 0.0
        if not proj_avg and act_avg:
            w_act = 1.0
        elif not act_avg and proj_avg:
            w_act = 0.0
        elif not act_avg and not proj_avg:
            continue

        w_proj = 1.0 - w_act

        def blend(key):
            return w_act * act_avg.get(key, 0.0) + w_proj * proj_avg.get(key, 0.0)

        fga = blend(STAT_MAP["FGA"])
        fgm = blend(STAT_MAP["FGM"])
        fta = blend(STAT_MAP["FTA"])
        ftm = blend(STAT_MAP["FTM"])
        fg_pct = fgm / fga if fga > 0 else 0.0
        ft_pct = ftm / fta if fta > 0 else 0.0

        r_info = rostered.get(pid, {"team_id": 0, "team_abbrev": "FA", "team_name": "Free Agent", "slot_id": -1})
        pool.append(
            {
                "id": pid,
                "name": p["fullName"],
                "injury": p.get("injuryStatus", "ACTIVE"),
                "team_id": r_info["team_id"],
                "team_abbrev": r_info["team_abbrev"],
                "team_name": r_info["team_name"],
                "slot_id": r_info["slot_id"],
                "act_gp": act_gp,
                "proj_gp": proj_gp,
                "MIN": blend(STAT_MAP["MIN"]),
                "PTS": blend(STAT_MAP["PTS"]),
                "REB": blend(STAT_MAP["REB"]),
                "AST": blend(STAT_MAP["AST"]),
                "STL": blend(STAT_MAP["STL"]),
                "BLK": blend(STAT_MAP["BLK"]),
                "3PM": blend(STAT_MAP["3PM"]),
                "TO": blend(STAT_MAP["TO"]),
                "FGM": fgm,
                "FGA": fga,
                "FG%": fg_pct,
                "FTM": ftm,
                "FTA": fta,
                "FT%": ft_pct,
                "act_PTS": act_avg.get(STAT_MAP["PTS"], 0.0),
                "act_REB": act_avg.get(STAT_MAP["REB"], 0.0),
                "act_AST": act_avg.get(STAT_MAP["AST"], 0.0),
                "act_STL": act_avg.get(STAT_MAP["STL"], 0.0),
                "act_BLK": act_avg.get(STAT_MAP["BLK"], 0.0),
                "act_3PM": act_avg.get(STAT_MAP["3PM"], 0.0),
                "act_TO": act_avg.get(STAT_MAP["TO"], 0.0),
                "act_FG%": act_avg.get(STAT_MAP["FG%"], 0.0),
                "act_FT%": act_avg.get(STAT_MAP["FT%"], 0.0),
            }
        )
    return pool


def compute_zscores(pool):
    # Use top 220 players by minutes/rostered status as baseline for league mean & std
    rostered_or_top = sorted(
        [p for p in pool if p["team_id"] > 0 or p["MIN"] >= 18],
        key=lambda x: (x["team_id"] > 0, x["MIN"]),
        reverse=True,
    )[:220]

    total_fgm = sum(p["FGM"] for p in rostered_or_top)
    total_fga = sum(p["FGA"] for p in rostered_or_top)
    lg_fg = total_fgm / total_fga if total_fga > 0 else 0.465

    total_ftm = sum(p["FTM"] for p in rostered_or_top)
    total_fta = sum(p["FTA"] for p in rostered_or_top)
    lg_ft = total_ftm / total_fta if total_fta > 0 else 0.785

    for p in pool:
        p["FG_imp"] = (p["FG%"] - lg_fg) * p["FGA"]
        p["FT_imp"] = (p["FT%"] - lg_ft) * p["FTA"]

    stats_keys = {
        "PTS": "PTS",
        "REB": "REB",
        "AST": "AST",
        "STL": "STL",
        "BLK": "BLK",
        "3PM": "3PM",
        "FG%": "FG_imp",
        "FT%": "FT_imp",
        "TO": "TO",
    }

    means = {}
    stds = {}
    for cat, key in stats_keys.items():
        vals = [p[key] for p in rostered_or_top]
        m = sum(vals) / len(vals)
        var = sum((v - m) ** 2 for v in vals) / len(vals)
        means[cat] = m
        stds[cat] = math.sqrt(var) if var > 0 else 1.0

    for p in pool:
        z = {}
        for cat, key in stats_keys.items():
            raw_z = (p[key] - means[cat]) / stds[cat]
            if cat == "TO":
                raw_z = -raw_z
            z[cat] = raw_z
        p["z"] = z
        p["z_total"] = sum(z.values())
        # Value without TO (8-cat)
        p["z_no_to"] = sum(v for k, v in z.items() if k != "TO")

    return pool, lg_fg, lg_ft


def analyze_teams(pool):
    by_team = defaultdict(list)
    for p in pool:
        if p["team_id"] > 0:
            by_team[p["team_id"]].append(p)

    teams_meta = {t["id"]: t for t in league["teams"]}
    team_profiles = []

    for tid, t in teams_meta.items():
        roster = sorted(by_team[tid], key=lambda x: x["z_total"], reverse=True)
        # Active 10 (non-IR if possible, or top 10 by ROS value)
        non_ir = [p for p in roster if p["slot_id"] != 13]
        active = non_ir[:10] if len(non_ir) >= 9 else roster[:10]
        if not active:
            continue

        n = len(active)
        pts = sum(p["PTS"] for p in active)
        reb = sum(p["REB"] for p in active)
        ast = sum(p["AST"] for p in active)
        stl = sum(p["STL"] for p in active)
        blk = sum(p["BLK"] for p in active)
        tpm = sum(p["3PM"] for p in active)
        to = sum(p["TO"] for p in active)
        fgm = sum(p["FGM"] for p in active)
        fga = sum(p["FGA"] for p in active)
        ftm = sum(p["FTM"] for p in active)
        fta = sum(p["FTA"] for p in active)

        rec = t.get("record", {}).get("overall", {})
        team_profiles.append(
            {
                "id": tid,
                "abbrev": t.get("abbrev", ""),
                "name": t.get("name", ""),
                "wins": rec.get("wins", 0),
                "losses": rec.get("losses", 0),
                "ties": rec.get("ties", 0),
                "roster": roster,
                "active": active,
                "ir": [p for p in roster if p["slot_id"] == 13],
                "stats": {
                    "PTS": pts,
                    "REB": reb,
                    "AST": ast,
                    "STL": stl,
                    "BLK": blk,
                    "3PM": tpm,
                    "FG%": fgm / fga if fga > 0 else 0,
                    "FT%": ftm / fta if fta > 0 else 0,
                    "TO": to,
                },
                "z_sum": sum(p["z_total"] for p in active),
            }
        )

    # Rank each category 1 (best) to 20 (worst)
    for cat in CATS:
        reverse = cat != "TO"
        sorted_t = sorted(team_profiles, key=lambda x: x["stats"][cat], reverse=reverse)
        for idx, tp in enumerate(sorted_t, 1):
            tp.setdefault("cat_ranks", {})[cat] = idx

    # All-play H2H Most Categories win rate
    for tp in team_profiles:
        h2h_wins = 0
        h2h_losses = 0
        h2h_ties = 0
        total_cat_wins = 0
        for opp in team_profiles:
            if opp["id"] == tp["id"]:
                continue
            cw = 0
            cl = 0
            for cat in CATS:
                v1 = tp["stats"][cat]
                v2 = opp["stats"][cat]
                if cat == "TO":
                    if v1 < v2:
                        cw += 1
                    elif v1 > v2:
                        cl += 1
                else:
                    if v1 > v2:
                        cw += 1
                    elif v1 < v2:
                        cl += 1
            total_cat_wins += cw
            if cw > cl:
                h2h_wins += 1
            elif cl > cw:
                h2h_losses += 1
            else:
                h2h_ties += 1
        tp["all_play_w"] = h2h_wins
        tp["all_play_l"] = h2h_losses
        tp["all_play_t"] = h2h_ties
        tp["all_play_pct"] = (h2h_wins + 0.5 * h2h_ties) / 19.0
        tp["avg_cat_wins"] = total_cat_wins / 19.0

    team_profiles.sort(key=lambda x: (x["all_play_pct"], x["z_sum"]), reverse=True)
    return team_profiles


def find_trades(team_profiles, my_tid=20):
    my_team = [t for t in team_profiles if t["id"] == my_tid][0]
    # Identify DDT's top 6 categories (lowest rank number = strongest) and bottom 3 (punt candidates)
    sorted_cats = sorted(CATS, key=lambda c: my_team["cat_ranks"][c])
    core_cats = sorted_cats[:6]
    punt_cats = sorted_cats[6:]

    print("\n=== DDT CATEGORY PROFILE ===")
    for c in sorted_cats:
        print(f"  {c:4s}: Rank {my_team['cat_ranks'][c]:2d}/20  (val={my_team['stats'][c]:.3f})")
    print(f"  -> Core 6: {core_cats}")
    print(f"  -> Weak/Punt 3: {punt_cats}")

    # Evaluate 1-for-1 trades where:
    # - Overall Z-score difference is within [-0.8, +0.8] (fair trade!)
    # - My Core-5/6 Z-score INCREASES significantly
    # - Opponent's Core-5/6 Z-score (their top 6 cats) INCREASES or stays positive!
    candidates = []
    for opp in team_profiles:
        if opp["id"] == my_tid:
            continue
        opp_sorted = sorted(CATS, key=lambda c: opp["cat_ranks"][c])
        opp_core = opp_sorted[:6]

        for p_out in my_team["roster"]:
            for p_in in opp["roster"]:
                z_diff = p_in["z_total"] - p_out["z_total"]
                if abs(z_diff) > 0.85:
                    continue
                if p_in["z_total"] < -1.0 or p_out["z_total"] < -1.0:
                    continue

                my_core_gain = sum(p_in["z"][c] - p_out["z"][c] for c in core_cats[:5])
                opp_core_gain = sum(p_out["z"][c] - p_in["z"][c] for c in opp_core[:5])

                if my_core_gain > 0.6 and opp_core_gain > 0.3:
                    candidates.append(
                        {
                            "opp_abbrev": opp["abbrev"],
                            "opp_name": opp["name"],
                            "opp_rank": opp["all_play_pct"],
                            "give": p_out,
                            "get": p_in,
                            "z_diff": z_diff,
                            "my_core_gain": my_core_gain,
                            "opp_core_gain": opp_core_gain,
                            "synergy": my_core_gain + opp_core_gain,
                            "opp_core": opp_core[:5],
                        }
                    )

    candidates.sort(key=lambda x: x["synergy"], reverse=True)
    return candidates[:25], core_cats, punt_cats


def main():
    pool = build_player_pool()
    pool, lg_fg, lg_ft = compute_zscores(pool)
    print(f"League Avg FG%: {lg_fg:.3f}, FT%: {lg_ft:.3f}, Total Players Evaluated: {len(pool)}")

    # Top 40 Players Overall
    top_players = sorted(pool, key=lambda x: x["z_total"], reverse=True)[:40]
    print("\n=== TOP 40 PLAYERS (9CAT ROS Z-SCORE) ===")
    for i, p in enumerate(top_players, 1):
        print(
            f"{i:2d}. {p['name']:24s} ({p['team_abbrev']:4s}) | Z={p['z_total']:+5.2f} | "
            f"PTS={p['PTS']:4.1f} REB={p['REB']:4.1f} AST={p['AST']:4.1f} "
            f"STL={p['STL']:3.1f} BLK={p['BLK']:3.1f} 3PM={p['3PM']:3.1f} "
            f"FG={p['FG%']:.3f} FT={p['FT%']:.3f} TO={p['TO']:3.1f} | {p['injury']}"
        )

    # Top 20 Free Agents
    fas = sorted([p for p in pool if p["team_id"] == 0], key=lambda x: x["z_total"], reverse=True)[:20]
    print("\n=== TOP 20 FREE AGENTS (9CAT ROS Z-SCORE) ===")
    for i, p in enumerate(fas, 1):
        print(
            f"{i:2d}. {p['name']:24s} | Z={p['z_total']:+5.2f} | "
            f"PTS={p['PTS']:4.1f} REB={p['REB']:4.1f} AST={p['AST']:4.1f} "
            f"STL={p['STL']:3.1f} BLK={p['BLK']:3.1f} 3PM={p['3PM']:3.1f} "
            f"FG={p['FG%']:.3f} FT={p['FT%']:.3f} TO={p['TO']:3.1f} | {p['injury']}"
        )

    # Team Rankings
    team_profiles = analyze_teams(pool)
    print("\n=== 20-TEAM POWER RANKINGS (H2H MOST CATEGORIES ALL-PLAY) ===")
    for i, tp in enumerate(team_profiles, 1):
        ranks_str = " ".join(f"{c}:{tp['cat_ranks'][c]:2d}" for c in CATS)
        print(
            f"{i:2d}. {tp['abbrev']:4s} {tp['name'][:26]:26s} | Rec {tp['wins']}-{tp['losses']}-{tp['ties']} | "
            f"AllPlay {tp['all_play_w']:2d}-{tp['all_play_l']:2d}-{tp['all_play_t']} ({tp['all_play_pct']:.3f}) | "
            f"Zsum={tp['z_sum']:+5.2f} | {ranks_str}"
        )

    # DDT Roster Breakdown
    ddt = [t for t in team_profiles if t["id"] == 20][0]
    print("\n=== DDT ROSTER BREAKDOWN ===")
    for p in ddt["roster"]:
        slot = "IR" if p["slot_id"] == 13 else ("BE" if p["slot_id"] == 12 else "UT")
        print(
            f"  [{slot}] {p['name']:22s} | Z={p['z_total']:+5.2f} (noTO={p['z_no_to']:+5.2f}) | "
            f"PTS={p['PTS']:4.1f} REB={p['REB']:4.1f} AST={p['AST']:4.1f} STL={p['STL']:3.1f} "
            f"BLK={p['BLK']:3.1f} 3PM={p['3PM']:3.1f} FG={p['FG%']:.3f} FT={p['FT%']:.3f} TO={p['TO']:3.1f} | {p['injury']}"
        )

    # Trade Finder
    trades, core, punt = find_trades(team_profiles, my_tid=20)
    print("\n=== TOP MUTUALLY BENEFICIAL 1-FOR-1 TRADES FOR DDT ===")
    seen_pairs = set()
    shown = 0
    for tr in trades:
        pair = (tr["give"]["name"], tr["get"]["name"])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        print(
            f"  Give: {tr['give']['name']:20s} (Z={tr['give']['z_total']:+5.2f}) <-> "
            f"Get: {tr['get']['name']:20s} (Z={tr['get']['z_total']:+5.2f}) [{tr['opp_abbrev']}] | "
            f"DDT Core5 Gain: {tr['my_core_gain']:+4.2f}, Opp Core5 Gain: {tr['opp_core_gain']:+4.2f} (Opp builds {tr['opp_core']})"
        )
        shown += 1
        if shown >= 15:
            break


if __name__ == "__main__":
    main()

