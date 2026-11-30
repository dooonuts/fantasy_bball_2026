import json
import math
from collections import defaultdict

with open("league_data.json") as f:
    league = json.load(f)
with open("players_data.json") as f:
    players_raw = json.load(f)

CATS = ["PTS", "REB", "AST", "STL", "BLK", "3PM", "FG%", "FT%", "TO"]
STAT_MAP = {
    "PTS": "0", "BLK": "1", "STL": "2", "AST": "3", "REB": "6", "TO": "11",
    "FGM": "13", "FGA": "14", "FTM": "15", "FTA": "16", "3PM": "17", "3PA": "18",
    "FG%": "19", "FT%": "20", "MIN": "40", "GP": "42",
}


def extract_stats(player_obj, source_id, split_id):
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
            return avg, gp
    return {}, 0


def parse_line(avg):
    if not avg:
        return None
    mn = avg.get(STAT_MAP["MIN"], 0.0)
    fga = avg.get(STAT_MAP["FGA"], 0.0)
    fgm = avg.get(STAT_MAP["FGM"], 0.0)
    fta = avg.get(STAT_MAP["FTA"], 0.0)
    ftm = avg.get(STAT_MAP["FTM"], 0.0)
    pts = avg.get(STAT_MAP["PTS"], 0.0)
    to = avg.get(STAT_MAP["TO"], 0.0)
    tsa = fga + 0.44 * fta
    usg_p36 = ((tsa + to) / mn * 36.0) if mn > 5 else 0.0
    ts_pct = (pts / (2.0 * tsa)) if tsa > 0.5 else 0.0
    return {
        "MIN": mn,
        "PTS": pts,
        "REB": avg.get(STAT_MAP["REB"], 0.0),
        "AST": avg.get(STAT_MAP["AST"], 0.0),
        "STL": avg.get(STAT_MAP["STL"], 0.0),
        "BLK": avg.get(STAT_MAP["BLK"], 0.0),
        "3PM": avg.get(STAT_MAP["3PM"], 0.0),
        "3PA": avg.get(STAT_MAP["3PA"], 0.0),
        "TO": to,
        "FGM": fgm,
        "FGA": fga,
        "FG%": fgm / fga if fga > 0 else 0.0,
        "FTM": ftm,
        "FTA": fta,
        "FT%": ftm / fta if fta > 0 else 0.0,
        "USG_p36": usg_p36,
        "TS%": ts_pct,
    }


def main():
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

    # Build injured players by NBA proTeamId (high-minute/high-usage players who are OUT or DTD)
    injured_by_nba_team = defaultdict(list)
    records = []
    for pid, p in player_objs.items():
        act_avg, act_gp = extract_stats(p, 0, 0)
        l7_avg, l7_gp = extract_stats(p, 0, 1)
        l15_avg, l15_gp = extract_stats(p, 0, 2)
        proj_avg, proj_gp = extract_stats(p, 1, 0)

        act = parse_line(act_avg)
        l7 = parse_line(l7_avg)
        l15 = parse_line(l15_avg)
        proj = parse_line(proj_avg)

        if not act and not proj:
            continue

        r_info = rostered.get(pid, {"team_id": 0, "team_abbrev": "FA", "slot_id": -1})
        inj = p.get("injuryStatus", "ACTIVE")
        pro_tid = p.get("proTeamId", 0)

        # Check if significant NBA player is OUT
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
            "act_gp": act_gp,
            "l7_gp": l7_gp,
            "l15_gp": l15_gp,
            "proj_gp": proj_gp,
            "act": act,
            "l7": l7,
            "l15": l15,
            "proj": proj,
        })

    # Hashtag-style N=200 baseline (top 200 active/non-IR rostered players, or filled to 200 by proj MIN)
    non_ir_rostered = [r for r in records if r["team_id"] > 0 and r["slot_id"] != 13 and (r["act"] or r["proj"])]
    baseline_pool = sorted(
        non_ir_rostered,
        key=lambda r: (r["act"]["MIN"] if r["act"] else r["proj"]["MIN"]),
        reverse=True,
    )[:200]

    # Compute Hashtag N=200 mean/std using Season Actuals (fallback to proj if 0 GP)
    def get_line(r, which):
        if which == "act" and r["act"] and r["act_gp"] >= 1:
            return r["act"]
        if which == "l7" and r["l7"] and r["l7_gp"] >= 1:
            return r["l7"]
        if which == "l15" and r["l15"] and r["l15_gp"] >= 1:
            return r["l15"]
        if which == "proj" and r["proj"]:
            return r["proj"]
        return None

    base_lines = [get_line(r, "act") or get_line(r, "proj") for r in baseline_pool]
    lg_fg = sum(l["FGM"] for l in base_lines) / sum(l["FGA"] for l in base_lines)
    lg_ft = sum(l["FTM"] for l in base_lines) / sum(l["FTA"] for l in base_lines)

    def line_cat_val(line, cat):
        if cat == "FG%":
            return (line["FG%"] - lg_fg) * line["FGA"]
        if cat == "FT%":
            return (line["FT%"] - lg_ft) * line["FTA"]
        return line[cat]

    means = {}
    stds = {}
    for cat in CATS:
        vals = [line_cat_val(l, cat) for l in base_lines]
        m = sum(vals) / len(vals)
        v = sum((x - m) ** 2 for x in vals) / len(vals)
        means[cat] = m
        stds[cat] = math.sqrt(v) if v > 0 else 1.0

    def calc_z(line):
        if not line:
            return None, {}
        z = {}
        for cat in CATS:
            val = (line_cat_val(line, cat) - means[cat]) / stds[cat]
            z[cat] = -val if cat == "TO" else val
        return sum(z.values()), z

    for r in records:
        r["z_act"], r["zc_act"] = calc_z(get_line(r, "act"))
        r["z_l7"], _ = calc_z(get_line(r, "l7"))
        r["z_l15"], _ = calc_z(get_line(r, "l15"))
        r["z_proj"], r["zc_proj"] = calc_z(get_line(r, "proj"))

    # 1. ACTUAL 2026-27 ROSTER PERFORMANCE (Non-IR active players, using actual stats only)
    by_team = defaultdict(list)
    for r in records:
        if r["team_id"] > 0:
            by_team[r["team_id"]].append(r)

    team_actuals = []
    for t in league["teams"]:
        tid = t["id"]
        roster = by_team[tid]
        # Active players who have actually played (slot != 13 and act_gp > 0)
        played = [r for r in roster if r["slot_id"] != 13 and r["act"] and r["act_gp"] > 0]
        if not played:
            continue
        # Top 10 active by actual Z
        played_top = sorted(played, key=lambda x: x["z_act"], reverse=True)[:10]
        stats = {
            "PTS": sum(r["act"]["PTS"] for r in played_top),
            "REB": sum(r["act"]["REB"] for r in played_top),
            "AST": sum(r["act"]["AST"] for r in played_top),
            "STL": sum(r["act"]["STL"] for r in played_top),
            "BLK": sum(r["act"]["BLK"] for r in played_top),
            "3PM": sum(r["act"]["3PM"] for r in played_top),
            "TO": sum(r["act"]["TO"] for r in played_top),
            "FG%": sum(r["act"]["FGM"] for r in played_top) / sum(r["act"]["FGA"] for r in played_top),
            "FT%": sum(r["act"]["FTM"] for r in played_top) / sum(r["act"]["FTA"] for r in played_top),
        }
        z_sum = sum(r["z_act"] for r in played_top)
        rec = t.get("record", {}).get("overall", {})
        team_actuals.append({
            "id": tid, "abbrev": t["abbrev"], "name": t["name"],
            "w": rec.get("wins", 0), "l": rec.get("losses", 0), "t": rec.get("ties", 0),
            "stats": stats, "z_sum": z_sum, "n_played": len(played_top),
        })

    for ta in team_actuals:
        aw, al, at = 0, 0, 0
        for opp in team_actuals:
            if opp["id"] == ta["id"]:
                continue
            cw = sum(1 for c in CATS if (ta["stats"][c] < opp["stats"][c] if c == "TO" else ta["stats"][c] > opp["stats"][c]))
            cl = sum(1 for c in CATS if (ta["stats"][c] > opp["stats"][c] if c == "TO" else ta["stats"][c] < opp["stats"][c]))
            if cw > cl:
                aw += 1
            elif cl > cw:
                al += 1
            else:
                at += 1
        ta["ap_w"], ta["ap_l"], ta["ap_t"] = aw, al, at
        ta["ap_pct"] = (aw + 0.5 * at) / 19.0

    team_actuals.sort(key=lambda x: (x["ap_pct"], x["z_sum"]), reverse=True)
    print(f"Hashtag N=200 Baseline: LgFG={lg_fg:.3f}, LgFT={lg_ft:.3f}")
    print("\n=== ACTUAL 2026-27 ON-COURT ROSTER PERFORMANCE (NO PROJECTIONS) ===")
    for i, ta in enumerate(team_actuals, 1):
        print(
            f"{i:2d}. {ta['abbrev']:4s} {ta['name'][:26]:26s} | Rec {ta['w']}-{ta['l']}-{ta['t']} | "
            f"Actual AllPlay {ta['ap_w']:2d}-{ta['ap_l']:2d}-{ta['ap_t']} ({ta['ap_pct']:.3f}) | ActZ={ta['z_sum']:+5.2f}"
        )

    # 2. BREAKOUT / BUY-LOW CANDIDATES (High Usage & Minutes, Slumping Efficiency / Underperforming Proj)
    print("\n=== BUY-LOW / UNDERPERFORMING HIGH-USAGE PLAYERS (ACT Z << PROJ Z) ===")
    buy_lows = []
    for r in records:
        if not r["act"] or not r["proj"] or r["act_gp"] < 4:
            continue
        if r["act"]["MIN"] < 24:
            continue
        diff = r["z_act"] - r["z_proj"]
        ts_diff = r["act"]["TS%"] - r["proj"]["TS%"]
        if diff <= -1.3 and (r["act"]["USG_p36"] >= 18.0 or r["proj"]["USG_p36"] >= 20.0):
            buy_lows.append((diff, r, ts_diff))
    buy_lows.sort(key=lambda x: x[0])
    for diff, r, tsd in buy_lows[:18]:
        print(
            f"  {r['name']:22s} ({r['team_abbrev']:4s}) | GP={r['act_gp']:2.0f} MIN={r['act']['MIN']:4.1f} | "
            f"ActZ={r['z_act']:+5.2f} vs ProjZ={r['z_proj']:+5.2f} ({diff:+5.2f}) | "
            f"USG/36={r['act']['USG_p36']:4.1f} | TS%={r['act']['TS%']:.3f} (Proj {r['proj']['TS%']:.3f}, {tsd:+.3f})"
        )

    # 3. RISING PLAYERS (Last 7 & Last 15 surge vs Season, with Teammate Injury Context)
    print("\n=== RISING PLAYERS (LAST 7 / LAST 15 SURGE VS SEASON, WITH INJURY CONTEXT) ===")
    risers = []
    for r in records:
        if not r["act"] or not r["l7"] or r["act_gp"] < 4 or r["l7_gp"] < 2:
            continue
        z_jump = r["z_l7"] - r["z_act"]
        min_jump = r["l7"]["MIN"] - r["act"]["MIN"]
        usg_jump = r["l7"]["USG_p36"] - r["act"]["USG_p36"]
        if z_jump >= 1.8 and r["l7"]["MIN"] >= 22:
            inj_mates = [m for m in injured_by_nba_team.get(r["pro_tid"], []) if not m.startswith(r["name"])]
            risers.append((z_jump, r, min_jump, usg_jump, inj_mates))
    risers.sort(reverse=True, key=lambda x: x[0])
    for zj, r, mj, uj, mates in risers[:20]:
        ctx = f"INJURY-BOOSTED (Teammates OUT: {', '.join(mates[:2])})" if mates else "ORGANIC ROLE / HOT STREAK"
        print(
            f"  {r['name']:22s} ({r['team_abbrev']:4s}) | ActZ={r['z_act']:+5.2f} -> L7 Z={r['z_l7']:+5.2f} ({zj:+5.2f}) | "
            f"MIN {r['act']['MIN']:4.1f}->{r['l7']['MIN']:4.1f} ({mj:+4.1f}) USG/36 {uj:+4.1f} | {ctx}"
        )

    # 4. FALLING / SELL-HIGH PLAYERS (L7 drop OR massively overperforming ProjZ)
    print("\n=== FALLING / SELL-HIGH PLAYERS (HOT START VS PROJ OR RECENT FADE) ===")
    sell_highs = []
    for r in records:
        if not r["act"] or not r["proj"] or r["act_gp"] < 5:
            continue
        proj_gap = r["z_act"] - r["z_proj"]
        l7_drop = (r["z_l7"] - r["z_act"]) if (r["l7"] and r["l7_gp"] >= 2) else 0.0
        if proj_gap >= 1.8 or (r["z_act"] > 0 and l7_drop <= -2.2):
            inj_mates = [m for m in injured_by_nba_team.get(r["pro_tid"], []) if not m.startswith(r["name"])]
            sell_highs.append((proj_gap, l7_drop, r, inj_mates))
    sell_highs.sort(reverse=True, key=lambda x: x[0] - x[1])
    for pg, ld, r, mates in sell_highs[:18]:
        note = []
        if pg >= 1.8:
            note.append(f"Overperforming Proj ({pg:+.2f})")
        if ld <= -2.2:
            note.append(f"L7 Fade ({ld:+.2f})")
        if mates:
            note.append(f"Benefiting from OUT: {', '.join(mates[:2])}")
        print(
            f"  {r['name']:22s} ({r['team_abbrev']:4s}) | ActZ={r['z_act']:+5.2f} ProjZ={r['z_proj']:+5.2f} "
            f"L7Z={r['z_l7'] if r['z_l7'] is not None else 0:+5.2f} | {' | '.join(note)}"
        )


if __name__ == "__main__":
    main()

