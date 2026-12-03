import datetime
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
INJ_CACHE_PATH = os.path.join(ROOT, "espn_injuries.json")
ESPN_INJURIES_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
HTML_PATHS = [
    os.path.join(ROOT, "fantasy_dashboard.html"),
    "/Users/danielwu/.gemini/antigravity/brain/fa5c914b-d147-4220-a56a-ef5a5e98c1d9/fantasy_dashboard.html",
]


def fetch_espn_injuries():
    import urllib.request
    req = urllib.request.Request(ESPN_INJURIES_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        raw = json.loads(r.read().decode())
    with open(INJ_CACHE_PATH, "w") as f:
        json.dump(raw, f)
    return raw


def load_espn_injuries(norm_name):
    raw = None
    if os.path.exists(INJ_CACHE_PATH):
        try:
            with open(INJ_CACHE_PATH) as f:
                raw = json.load(f)
        except Exception:
            raw = None
    if raw is None:
        try:
            raw = fetch_espn_injuries()
        except Exception:
            return {}, {}
    by_pid, by_name = {}, {}
    for team in raw.get("injuries", []):
        for inj in team.get("injuries", []):
            ath = inj.get("athlete") or {}
            det = inj.get("details") or {}
            parts = [det.get("side"), det.get("type"), det.get("detail")]
            desc = " ".join(p for p in parts if p and p != "Not Specified").strip()
            info = {
                "ret": det.get("returnDate") or None,
                "desc": desc or None,
                "note": inj.get("shortComment") or inj.get("longComment") or None,
            }
            if not any(info.values()):
                continue
            aid = ath.get("id")
            if aid:
                try:
                    by_pid[int(aid)] = info
                except (TypeError, ValueError):
                    pass
            dname = ath.get("displayName")
            if dname:
                by_name[norm_name(dname)] = info
    return by_pid, by_name


def build_team_actuals(league, act_records, incl_ir, CATS):
    from collections import defaultdict
    by_team = defaultdict(list)
    for r in act_records:
        if r["team_id"] > 0:
            by_team[r["team_id"]].append(r)

    rows = []
    for t in league["teams"]:
        tid = t["id"]
        cands = [
            r for r in by_team[tid]
            if r["gp"] >= (3 if incl_ir else 1) and (incl_ir or r["slot_id"] != 13)
        ]
        cands.sort(key=lambda x: x["z_act"], reverse=True)
        top = cands[:10]
        fga = sum(r["act"]["FGA"] for r in top) or 1.0
        fta = sum(r["act"]["FTA"] for r in top) or 1.0
        st = {
            "PTS": round(sum(r["act"]["PTS"] for r in top), 1),
            "REB": round(sum(r["act"]["REB"] for r in top), 1),
            "AST": round(sum(r["act"]["AST"] for r in top), 1),
            "STL": round(sum(r["act"]["STL"] for r in top), 1),
            "BLK": round(sum(r["act"]["BLK"] for r in top), 1),
            "3PM": round(sum(r["act"]["3PM"] for r in top), 1),
            "TO": round(sum(r["act"]["TO"] for r in top), 1),
            "FG%": round(sum(r["act"]["FGM"] for r in top) / fga, 3),
            "FT%": round(sum(r["act"]["FTM"] for r in top) / fta, 3),
        }
        rec = t.get("record", {}).get("overall", {})
        rec_s = f"{rec.get('wins', 0)}-{rec.get('losses', 0)}-{rec.get('ties', 0)}"
        rows.append({
            "id": tid, "abbrev": t.get("abbrev", str(tid)), "name": t["name"],
            "rec": rec_s, "stats": st, "zsum": round(sum(r["z_act"] for r in top), 2),
            "fga": round(fga, 1), "fta": round(fta, 1),
            "ranks": {},
        })

    for c in CATS:
        sr = sorted(rows, key=lambda x: x["stats"][c], reverse=(c != "TO"))
        for idx, r in enumerate(sr, 1):
            r["ranks"][c] = idx

    for r in rows:
        aw = al = at = 0
        for opp in rows:
            if opp["id"] == r["id"]:
                continue
            w = sum(1 for c in CATS if (r["stats"][c] < opp["stats"][c] if c == "TO" else r["stats"][c] > opp["stats"][c]))
            l = sum(1 for c in CATS if (opp["stats"][c] < r["stats"][c] if c == "TO" else opp["stats"][c] > r["stats"][c]))
            if w > l: aw += 1
            elif l > w: al += 1
            else: at += 1
        r["ap_w"], r["ap_l"], r["ap_t"] = aw, al, at
        r["ap_pct"] = round((aw + 0.5 * at) / 19.0, 3)

    rows.sort(key=lambda x: (x["ap_w"], x["zsum"]), reverse=True)
    return rows


def build_and_inject(write_outputs=True):
    os.chdir(ROOT)
    env_path = os.path.join(ROOT, ".env")
    if os.path.exists(env_path):
        with open(env_path) as ef:
            for line in ef:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

    from collections import Counter, defaultdict
    from hashtag_analysis import ht_list, team_rows, norm_name, CATS, PUNT3, league, means, stds, lg_fg, lg_ft
    from actuals_only import (
        records as act_records, player_objs, calc_z, extract_stats, parse_line,
        means as act_means, stds as act_stds, lg_fg as act_lg_fg, lg_ft as act_lg_ft,
    )
    from playoff_sim import PLAYOFF_SCHED, week_stats

    swid_env = os.environ.get("ESPN_SWID", "").strip()
    my_tid_env = os.environ.get("ESPN_MY_TEAM_ID") or os.environ.get("MY_TEAM_ID")
    my_team_id = None
    if my_tid_env and str(my_tid_env).isdigit():
        my_team_id = int(my_tid_env)
    elif swid_env:
        for lt in league.get("teams", []):
            if swid_env in (lt.get("owners") or []):
                my_team_id = int(lt["id"])
                break
    if my_team_id is None:
        valid_ids = {t["id"] for t in team_rows}
        my_team_id = 20 if 20 in valid_ids else (team_rows[0]["id"] if team_rows else 1)

    ages_map = {}
    ages_path = os.path.join(ROOT, "ages.json")
    if os.path.exists(ages_path):
        with open(ages_path) as f:
            ages_map = json.load(f)

    sched_data = {}
    sched_path = os.path.join(ROOT, "nba_schedule.json")
    if os.path.exists(sched_path):
        with open(sched_path) as f:
            sched_data = json.load(f)
    pro_teams = sched_data.get("pro_teams", {})
    sp_dates = sched_data.get("sp_dates", {})
    std_to_pro_tid = {info["abbrev"]: int(k) for k, info in pro_teams.items()}
    inj_by_pid, inj_by_name = load_espn_injuries(norm_name)

    nba_defense = {}
    def_path = os.path.join(ROOT, "nba_team_defense.json")
    if os.path.exists(def_path):
        try:
            with open(def_path) as f:
                raw_def = json.load(f)
            def_rows = list(raw_def.values())
            for row in def_rows:
                pc = row.get("pace_idx") or 98.0
                row["drtg"] = round((row.get("opp_pts") or 0.0) / pc * 100.0, 1)
                row["ortg"] = round((row.get("pts") or 0.0) / pc * 100.0, 1)
            for rk_i, row in enumerate(sorted(def_rows, key=lambda x: x.get("stl", 0), reverse=True), 1):
                row["stl_rk"] = rk_i
            for rk_i, row in enumerate(sorted(def_rows, key=lambda x: x.get("blk", 0), reverse=True), 1):
                row["blk_rk"] = rk_i
            for rk_i, row in enumerate(sorted(def_rows, key=lambda x: x.get("opp_pts", 0), reverse=True), 1):
                row["pa_rk"] = rk_i
            for rk_i, row in enumerate(sorted(def_rows, key=lambda x: x.get("drtg", 999.0)), 1):
                row["drtg_rk"] = rk_i
            for rk_i, row in enumerate(sorted(def_rows, key=lambda x: x.get("ortg", 0.0), reverse=True), 1):
                row["ortg_rk"] = rk_i
            for rk_i, row in enumerate(sorted(def_rows, key=lambda x: x.get("pace_idx", 0), reverse=True), 1):
                row["pace_rk"] = rk_i
            nba_defense = {row["abbrev"]: row for row in def_rows if row.get("abbrev")}
        except Exception:
            nba_defense = {}

    # Compute exact 4-week playoff schedule (W19 Play-In/Bye, W20 QF, W21 SF, W22 Finals) from nba_schedule.json
    # Account for 2-week All-Star break matchup (e.g. W18 Feb 15-28) shifting W19-W22 by +1 calendar week
    st_info_early = league.get("status", {})
    mp_early = int(st_info_early.get("currentMatchupPeriod", 1) or 1)
    cur_sp_early = int(league.get("scoringPeriodId") or st_info_early.get("latestScoringPeriod") or 1)
    date_to_sp_early = {v: int(k) for k, v in sp_dates.items()}
    def has_games_e(sp_num):
        sp_s = str(sp_num)
        return any(sp_s in tinfo.get("games", {}) for tinfo in pro_teams.values())

    mp_sps_map = {}
    if str(cur_sp_early) in sp_dates:
        cur_dt_e = datetime.date.fromisoformat(sp_dates[str(cur_sp_early)])
        cur_mon_e = cur_dt_e - datetime.timedelta(days=cur_dt_e.weekday())
        # Build weeks backward from mp_early..1 and forward from mp_early..22
        def mon_sps_e(mon_dt):
            return [
                date_to_sp_early[(mon_dt + datetime.timedelta(days=i)).isoformat()]
                for i in range(7)
                if (mon_dt + datetime.timedelta(days=i)).isoformat() in date_to_sp_early
            ]
        # Forward from mp_early
        mon_cursor = cur_mon_e
        for wk_i in range(mp_early, 23):
            sps1 = mon_sps_e(mon_cursor)
            gc1 = sum(1 for sp_n in sps1 if has_games_e(sp_n))
            if wk_i > 10 and gc1 <= 4:
                sps2 = mon_sps_e(mon_cursor + datetime.timedelta(days=7))
                gc2 = sum(1 for sp_n in sps2 if has_games_e(sp_n))
                if gc2 <= 4:
                    mp_sps_map[wk_i] = sorted(set(sps1 + sps2))
                    mon_cursor = mon_cursor + datetime.timedelta(days=14)
                    continue
            mp_sps_map[wk_i] = sps1
            mon_cursor = mon_cursor + datetime.timedelta(days=7)
        # Backward from mp_early - 1 down to 1
        mon_cursor = cur_mon_e - datetime.timedelta(days=7)
        for wk_i in range(mp_early - 1, 0, -1):
            mp_sps_map[wk_i] = mon_sps_e(mon_cursor)
            mon_cursor = mon_cursor - datetime.timedelta(days=7)

    playoff_sched_4 = {}
    if all(pw in mp_sps_map for pw in (19, 20, 21, 22)):
        po_sp_sets = [{str(sp_n) for sp_n in mp_sps_map[pw]} for pw in (19, 20, 21, 22)]
        for tid_s, tinfo in pro_teams.items():
            gmap = tinfo.get("games", {})
            ab = tinfo.get("abbrev", "")
            if ab:
                playoff_sched_4[ab] = tuple(sum(1 for sp_s in sps if sp_s in gmap) for sps in po_sp_sets)

    def get_po4(nba_ab):
        if nba_ab in playoff_sched_4:
            return playoff_sched_4[nba_ab]
        s3 = PLAYOFF_SCHED.get(nba_ab, (0, 0, 0))
        return (s3[0], s3[0], s3[1], s3[2])

    espn_meta_by_name = {}
    for pid, po in player_objs.items():
        nm = norm_name(po["fullName"])
        espn_meta_by_name[nm] = {
            "pid": pid,
            "name": po["fullName"],
            "pro_tid": int(po.get("proTeamId") or 0),
            "inj": po.get("injuryStatus", "ACTIVE"),
            "team_id": 0,
            "team_abbrev": "FA",
            "slot_id": -1,
        }
    for t in league.get("teams", []):
        for e in t.get("roster", {}).get("entries", []):
            pl = e.get("playerPoolEntry", {}).get("player", {})
            if not pl:
                continue
            nm = norm_name(pl["fullName"])
            espn_meta_by_name[nm] = {
                "pid": pl["id"],
                "name": pl["fullName"],
                "pro_tid": int(pl.get("proTeamId") or 0),
                "inj": pl.get("injuryStatus", "ACTIVE"),
                "team_id": t["id"],
                "team_abbrev": t.get("abbrev", str(t["id"])),
                "slot_id": int(e.get("lineupSlotId", -1)),
            }

    prev_by_name = {}
    act26_by_name = {}
    proj27_by_name = {}
    for pid, po in player_objs.items():
        nm = norm_name(po["fullName"])
        avg26, gp26, avg27_proj = None, 0, None
        for s in po.get("stats", []):
            if s.get("seasonId") == 2026 and s.get("statSourceId") == 0 and s.get("statSplitTypeId") == 0:
                avg26 = s.get("averageStats") or {}
                gp26 = int(avg26.get("42", 0) or (s.get("stats") or {}).get("42", 0) or 0)
            elif s.get("seasonId") == 2027 and s.get("statSourceId") == 1 and s.get("statSplitTypeId") == 0:
                avg27_proj = s.get("averageStats") or None
        if avg26:
            line26 = parse_line(avg26)
            if line26:
                act26_by_name[nm] = line26
                if gp26 >= 15:
                    z26, _ = calc_z(line26)
                    prev_by_name[nm] = {
                        "pid": str(pid), "gp": gp26, "z": z26, "ts": line26["TS%"], "usg": round(line26["USG_p36"], 1),
                    }
        if avg27_proj:
            line27 = parse_line(avg27_proj)
            if line27:
                proj27_by_name[nm] = line27

    act_by_name = {norm_name(r["name"]): r for r in act_records}

    REPL_PRIOR = {
        "MIN": 16.0, "FG%": 0.455, "FGA": 6.0, "FT%": 0.770, "FTA": 1.6,
        "3PM": 0.9, "PTS": 7.5, "REB": 3.2, "AST": 1.8, "STL": 0.6, "BLK": 0.4, "TO": 1.1,
    }
    COUNTING = ["PTS", "REB", "AST", "STL", "BLK", "3PM", "TO", "FGA", "FTA"]

    def synth_hashtag_proj(ar, p27_proj, p26_act, ht_row=None):
        if ht_row is not None:
            prior = {
                "MIN": ht_row["mpg"], "FG%": ht_row["FG%"], "FGA": ht_row["FGA"],
                "FT%": ht_row["FT%"], "FTA": ht_row["FTA"], "3PM": ht_row["3PM"],
                "PTS": ht_row["PTS"], "REB": ht_row["REB"], "AST": ht_row["AST"],
                "STL": ht_row["STL"], "BLK": ht_row["BLK"], "TO": ht_row["TO"],
            }
        elif p27_proj and p26_act:
            prior = {k: 0.70 * p27_proj[k] + 0.30 * p26_act[k] for k in REPL_PRIOR}
        elif p27_proj:
            prior = {k: p27_proj[k] for k in REPL_PRIOR}
        elif p26_act:
            prior = {k: p26_act[k] for k in REPL_PRIOR}
        else:
            prior = dict(REPL_PRIOR)

        if ar and ar["gp"] > 0:
            gp = ar["gp"]
            act = ar["act"]
            act_min = (0.65 * act["MIN"] + 0.35 * ar["l15"]["MIN"]) if (ar.get("l15") and ar.get("l15_gp", 0) >= 2) else act["MIN"]
            w_min = gp / (gp + 6.0)
            mpg = w_min * act_min + (1.0 - w_min) * prior["MIN"]
            w_rate = gp / (gp + 10.0)
            proj = {}
            for c in COUNTING:
                prior_scaled = prior[c] * (mpg / max(prior["MIN"], 10.0))
                act_scaled = act[c] * (mpg / max(act["MIN"], 8.0))
                proj[c] = w_rate * act_scaled + (1.0 - w_rate) * prior_scaled
            w_pct = gp / (gp + 14.0)
            w_fg = w_pct if act["FGA"] > 0.1 else 0.0
            w_ft = w_pct if act["FTA"] > 0.1 else 0.0
            fg = w_fg * act["FG%"] + (1.0 - w_fg) * prior["FG%"]
            ft = w_ft * act["FT%"] + (1.0 - w_ft) * prior["FT%"]
            if ht_row is not None:
                ht_gp = max(30, ht_row["gp"] - 8) if (prior["MIN"] - act_min) >= 5.0 else ht_row["gp"]
            else:
                ht_gp = max(25, min(74, int(round(68 * min(1.0, (gp + 4) / 14.0))) - (12 if ar["inj"] in ("OUT", "SUSPENSION") else 0)))
        else:
            mpg = prior["MIN"]
            proj = {c: prior[c] for c in COUNTING}
            fg, ft = prior["FG%"], prior["FT%"]
            ht_gp = ht_row["gp"] if ht_row is not None else 55

        zc = []
        for c in CATS:
            if c == "FG%":
                v = ((fg - lg_fg) * proj["FGA"] - means[c]) / stds[c]
            elif c == "FT%":
                v = ((ft - lg_ft) * proj["FTA"] - means[c]) / stds[c]
            elif c == "TO":
                v = -((proj["TO"] - means[c]) / stds[c])
            else:
                v = (proj[c] - means[c]) / stds[c]
            zc.append(round(v, 2))
        raw_z = sum(zc)
        scale20 = 0.80 + 0.20 * min(1.0, ht_gp / 80.0)
        ht_z = round(raw_z * scale20 if raw_z >= 0 else raw_z * (2.0 - scale20), 2)
        p3_z = round(sum(zc[i] for i, c in enumerate(CATS) if c in PUNT3), 2)
        ht_s = [
            round(mpg, 1), round(fg, 3), round(ft, 3),
            round(proj["3PM"], 1), round(proj["PTS"], 1), round(proj["REB"], 1),
            round(proj["AST"], 1), round(proj["STL"], 1), round(proj["BLK"], 1), round(proj["TO"], 1),
        ]
        return {
            "ht": ht_z, "p3": p3_z, "zc_ht": zc,
            "ht_vol": [round(proj["FGA"], 1), round(proj["FTA"], 1)],
            "ht_s": ht_s, "ht_gp": ht_gp,
        }

    # teams_ht (compute ties explicitly so ap_w + ap_l + ap_t == 19)
    teams_ht = []
    for r in team_rows:
        aw = al = at = 0
        for opp in team_rows:
            if opp["id"] == r["id"]:
                continue
            w = sum(1 for c in CATS if (r["stats"][c] < opp["stats"][c] if c == "TO" else r["stats"][c] > opp["stats"][c]))
            l = sum(1 for c in CATS if (opp["stats"][c] < r["stats"][c] if c == "TO" else opp["stats"][c] > r["stats"][c]))
            if w > l: aw += 1
            elif l > w: al += 1
            else: at += 1
        teams_ht.append({
            "id": r["id"], "abbrev": r["abbrev"], "name": r["name"], "rec": r["rec"],
            "ap_w": aw, "ap_l": al, "ap_t": at, "ap_pct": round((aw + 0.5 * at) / 19.0, 3),
            "zsum": round(r["ht_sum"], 2),
            "fga": round(sum(pl["FGA"] for pl in r["top10"]), 1),
            "fta": round(sum(pl["FTA"] for pl in r["top10"]), 1),
            "stats": {k: round(v, 3 if "%" in k else 1) for k, v in r["stats"].items()},
            "ranks": r["ranks"],
        })

    teams_act10 = build_team_actuals(league, act_records, True, CATS)
    teams_actual = build_team_actuals(league, act_records, False, CATS)

    act_by_tid = defaultdict(list)
    for r in act_records:
        if r["team_id"] > 0 and r["gp"] >= 3:
            act_by_tid[r["team_id"]].append(r)

    def build_week(w_idx, use_act=False):
        rows = []
        if use_act:
            for lt in league["teams"]:
                tid_i = lt["id"]
                top10_a = sorted(act_by_tid[tid_i], key=lambda x: x["z_act"], reverse=True)[:10]
                tot = {c: 0.0 for c in ["PTS", "REB", "AST", "STL", "BLK", "3PM", "TO", "FGM", "FGA", "FTM", "FTA"]}
                g_tot = 0
                for pl in top10_a:
                    nba_ab = pro_teams.get(str(pl.get("pro_tid") or 0), {}).get("abbrev", "")
                    g = get_po4(nba_ab)[w_idx] if nba_ab else 0
                    g_tot += g
                    for k in tot:
                        tot[k] += pl["act"][k] * g
                tot["FG%"] = (tot["FGM"] / tot["FGA"]) if tot["FGA"] > 0 else 0.0
                tot["FT%"] = (tot["FTM"] / tot["FTA"]) if tot["FTA"] > 0 else 0.0
                rows.append({"id": tid_i, "abbrev": lt["abbrev"], "name": lt["name"], "games": g_tot, "stats": tot, "ranks": {}})
        else:
            for t in team_rows:
                tot = {c: 0.0 for c in ["PTS", "REB", "AST", "STL", "BLK", "3PM", "TO", "FGM", "FGA", "FTM", "FTA"]}
                g_tot = 0
                for pl in t["top10"]:
                    g = get_po4(pl["nba"])[w_idx]
                    g_tot += g
                    for k in tot:
                        tot[k] += pl[k] * g
                tot["FG%"] = (tot["FGM"] / tot["FGA"]) if tot["FGA"] > 0 else 0.0
                tot["FT%"] = (tot["FTM"] / tot["FTA"]) if tot["FTA"] > 0 else 0.0
                rows.append({"id": t["id"], "abbrev": t["abbrev"], "name": t["name"], "games": g_tot, "stats": tot, "ranks": {}})
        for c in CATS:
            sr = sorted(rows, key=lambda x: x["stats"][c], reverse=(c != "TO"))
            for idx, r in enumerate(sr, 1):
                r["ranks"][c] = idx
        for r in rows:
            aw = al = at = 0
            for opp in rows:
                if opp["id"] == r["id"]:
                    continue
                w = sum(1 for c in CATS if (r["stats"][c] < opp["stats"][c] if c == "TO" else r["stats"][c] > opp["stats"][c]))
                l = sum(1 for c in CATS if (opp["stats"][c] < r["stats"][c] if c == "TO" else opp["stats"][c] > r["stats"][c]))
                if w > l: aw += 1
                elif l > w: al += 1
                else: at += 1
            r["ap_w"], r["ap_l"], r["ap_t"] = aw, al, at
            r["ap_pct"] = round((aw + 0.5 * at) / 19.0, 3)
            r["stats"] = {k: round(v, 3 if "%" in k else 1) for k, v in r["stats"].items() if k in CATS}
        rows.sort(key=lambda x: (x["ap_w"], x["games"]), reverse=True)
        return rows

    def pack_act(line, gp):
        if not line or gp <= 0:
            return None
        return [
            int(gp), round(line["MIN"], 1), round(line["FG%"], 3), round(line["FT%"], 3),
            round(line["3PM"], 1), round(line["PTS"], 1), round(line["REB"], 1),
            round(line["AST"], 1), round(line["STL"], 1), round(line["BLK"], 1), round(line["TO"], 1),
        ]

    players_out = []
    seen = set()
    ht_to_std = {"PHX": "PHO", "UTAH": "UTA", "WSH": "WAS"}
    for p in ht_list:
        n = norm_name(p["name"])
        if n in seen:
            continue
        seen.add(n)
        ar = act_by_name.get(n)
        pr = prev_by_name.get(n)
        em = espn_meta_by_name.get(n)
        p_nba_norm = ht_to_std.get(p["nba"], p["nba"])
        pro_tid = (
            em["pro_tid"] if (em and em["pro_tid"])
            else (ar["pro_tid"] if (ar and ar.get("pro_tid")) else std_to_pro_tid.get(p_nba_norm, 0))
        )
        if pro_tid > 0 and str(pro_tid) in pro_teams:
            p["nba"] = pro_teams[str(pro_tid)]["abbrev"]
        else:
            p["nba"] = p_nba_norm
        slot_id = em["slot_id"] if em else p.get("slot", -1)
        inj = em["inj"] if em else p.get("inj", "ACTIVE")
        tid = em["team_id"] if em else p.get("espn_team_id", 0)
        team_ab = em["team_abbrev"] if em else p.get("espn_abbrev", "FA")
        age = None
        if ar and str(ar["id"]) in ages_map:
            age = ages_map[str(ar["id"])]
        elif em and str(em["pid"]) in ages_map:
            age = ages_map[str(em["pid"])]
        elif pr and pr["pid"] in ages_map:
            age = ages_map[pr["pid"]]
        elif p["name"].lower().strip() in ages_map:
            age = ages_map[p["name"].lower().strip()]
        sc4 = get_po4(p["nba"])
        sc = sc4[1:]  # W20-W21-W22 (3 rounds played with Top-6 bye)
        has_l7 = ar and ar["l7"] and ar["l7_gp"] >= 1 and ar["l7"]["MIN"] >= 8
        has_l15 = ar and ar["l15"] and ar["l15_gp"] >= 1 and ar["l15"]["MIN"] >= 8
        has_l30 = ar and ar["l30"] and ar["l30_gp"] >= 1 and ar["l30"]["MIN"] >= 8
        prev_z = round(pr["z"], 2) if (pr and pr["z"] is not None) else None
        prev_ts = round(pr["ts"], 3) if pr else None
        prev_usg = pr["usg"] if (pr and pr.get("usg") is not None) else None
        ts_d = round((ar["act"]["TS%"] - pr["ts"]) * 100.0, 1) if (ar and pr and ar["act"]["TS%"] > 0) else None
        z_yoy = round(ar["z_act"] - pr["z"], 2) if (ar and pr and pr["z"] is not None) else None
        usg_yoy = round(ar["act"]["USG_p36"] - prev_usg, 1) if (ar and prev_usg is not None and ar["act"]["MIN"] >= 8) else None
        ht_s_static = [
            round(p["mpg"], 1), round(p["FG%"], 3), round(p["FT%"], 3),
            round(p["3PM"], 1), round(p["PTS"], 1), round(p["REB"], 1),
            round(p["AST"], 1), round(p["STL"], 1), round(p["BLK"], 1), round(p["TO"], 1),
        ]
        zc_static = [round(p["z"][c], 2) for c in CATS]
        if ar:
            adj = synth_hashtag_proj(ar, proj27_by_name.get(n), act26_by_name.get(n), ht_row=p)
            ht_adj, p3_adj, zc_ht_adj, ht_s_adj = adj["ht"], adj["p3"], adj["zc_ht"], adj["ht_s"]
        else:
            ht_adj, p3_adj, zc_ht_adj, ht_s_adj = round(p["ht_total"], 2), round(p["z_punt3"], 2), zc_static, ht_s_static
        pid_val = int(em["pid"]) if em else (int(ar["id"]) if ar else (int(pr["pid"]) if (pr and pr.get("pid")) else None))
        inj_info = (inj_by_pid.get(pid_val) if pid_val else None) or inj_by_name.get(n)
        players_out.append({
            "rk": p["rank"], "name": p["name"], "nba": p["nba"], "pro_tid": pro_tid, "age": age,
            "pid": pid_val,
            "po": f"{sc[0]}-{sc[1]}-{sc[2]}", "pot": sum(sc),
            "team": team_ab, "tid": tid, "slot": slot_id, "inj": inj, "inj_info": inj_info,
            "ht_gp": p["gp"], "ht_est": False,
            "ht": round(p["ht_total"], 2), "p3": round(p["z_punt3"], 2),
            "ht_adj": ht_adj, "p3_adj": p3_adj,
            "zc_ht_adj": zc_ht_adj, "ht_s_adj": ht_s_adj,
            "act_z": round(ar["z_act"], 2) if ar else None,
            "l7_z": round(ar["z_l7"], 2) if (ar and ar["z_l7"] is not None) else None,
            "l15_z": round(ar["z_l15"], 2) if (ar and ar["z_l15"] is not None) else None,
            "l30_z": round(ar["z_l30"], 2) if (ar and ar["z_l30"] is not None) else None,
            "zc_ht": zc_static,
            "zc_act": [round(ar["zc_act"][c], 2) for c in CATS] if ar else None,
            "zc_l7": [round(ar["zc_l7"][c], 2) for c in CATS] if (ar and ar.get("zc_l7")) else None,
            "zc_l15": [round(ar["zc_l15"][c], 2) for c in CATS] if (ar and ar.get("zc_l15")) else None,
            "zc_l30": [round(ar["zc_l30"][c], 2) for c in CATS] if (ar and ar.get("zc_l30")) else None,
            "ht_vol": [round(p["FGA"], 1), round(p["FTA"], 1)],
            "act_vol": [round(ar["act"]["FGA"], 1), round(ar["act"]["FTA"], 1), round(ar["act"]["3PA"], 1)] if ar else None,
            "l7_vol": [round(ar["l7"]["FGA"], 1), round(ar["l7"]["FTA"], 1), round(ar["l7"]["3PA"], 1)] if (ar and ar["l7"] and ar["l7_gp"] >= 1) else None,
            "l15_vol": [round(ar["l15"]["FGA"], 1), round(ar["l15"]["FTA"], 1), round(ar["l15"]["3PA"], 1)] if (ar and ar["l15"] and ar["l15_gp"] >= 1) else None,
            "l30_vol": [round(ar["l30"]["FGA"], 1), round(ar["l30"]["FTA"], 1), round(ar["l30"]["3PA"], 1)] if (ar and ar["l30"] and ar["l30_gp"] >= 1) else None,
            "prev_z": prev_z, "z_yoy": z_yoy,
            "usg": round(ar["act"]["USG_p36"], 1) if ar else None,
            "prev_usg": prev_usg, "usg_yoy": usg_yoy,
            "ts": round(ar["act"]["TS%"], 3) if ar else None,
            "prev_ts": prev_ts, "ts_d": ts_d,
            "ht_s": ht_s_static,
            "act_s": pack_act(ar["act"], ar["gp"]) if ar else None,
            "l7_s": pack_act(ar["l7"], ar["l7_gp"]) if (ar and ar["l7_gp"] >= 1) else None,
            "l15_s": pack_act(ar["l15"], ar["l15_gp"]) if (ar and ar["l15_gp"] >= 1) else None,
            "l30_s": pack_act(ar["l30"], ar["l30_gp"]) if (ar and ar["l30_gp"] >= 1) else None,
            "usg_l7": round(ar["l7"]["USG_p36"], 1) if has_l7 else None,
            "usg_l15": round(ar["l15"]["USG_p36"], 1) if has_l15 else None,
            "usg_l30": round(ar["l30"]["USG_p36"], 1) if has_l30 else None,
            "usg_d": round(ar["l7"]["USG_p36"] - ar["act"]["USG_p36"], 1) if (has_l7 and ar["act"]["MIN"] >= 8) else None,
            "min_d": round(ar["l7"]["MIN"] - ar["act"]["MIN"], 1) if has_l7 else None,
            "perf_d": round(ar["z_l7"] - ar["z_act"], 2) if (has_l7 and ar["z_l7"] is not None and ar["z_act"] is not None) else None,
            "usg_d15": round(ar["l15"]["USG_p36"] - ar["act"]["USG_p36"], 1) if (has_l15 and ar["act"]["MIN"] >= 8) else None,
            "min_d15": round(ar["l15"]["MIN"] - ar["act"]["MIN"], 1) if has_l15 else None,
            "perf_d15": round(ar["z_l15"] - ar["z_act"], 2) if (has_l15 and ar["z_l15"] is not None and ar["z_act"] is not None) else None,
            "usg_d30": round(ar["l30"]["USG_p36"] - ar["act"]["USG_p36"], 1) if (has_l30 and ar["act"]["MIN"] >= 8) else None,
            "min_d30": round(ar["l30"]["MIN"] - ar["act"]["MIN"], 1) if has_l30 else None,
            "perf_d30": round(ar["z_l30"] - ar["z_act"], 2) if (has_l30 and ar["z_l30"] is not None and ar["z_act"] is not None) else None,
        })

    pro_votes = defaultdict(Counter)
    for p in ht_list:
        ar = act_by_name.get(norm_name(p["name"]))
        if ar and ar.get("pro_tid"):
            pro_votes[ar["pro_tid"]][p["nba"]] += 1
    pro_to_nba = {tid: cnt.most_common(1)[0][0] for tid, cnt in pro_votes.items()}

    extras = []
    for ar in act_records:
        n = norm_name(ar["name"])
        if n in seen:
            continue
        seen.add(n)
        em = espn_meta_by_name.get(n)
        pr = prev_by_name.get(n)
        age = ages_map.get(str(ar["id"])) or (ages_map.get(pr["pid"]) if pr else None) or ages_map.get(ar["name"].lower().strip())
        pro_tid = int((em["pro_tid"] if (em and em["pro_tid"]) else ar.get("pro_tid")) or 0)
        nba = pro_teams[str(pro_tid)]["abbrev"] if str(pro_tid) in pro_teams else pro_to_nba.get(pro_tid, "NBA")
        slot_id = em["slot_id"] if em else ar.get("slot_id", -1)
        inj = em["inj"] if em else ar["inj"]
        tid = em["team_id"] if em else ar["team_id"]
        team_ab = em["team_abbrev"] if em else ar["team_abbrev"]
        sc4 = get_po4(nba)
        sc = sc4[1:]  # W20-W21-W22
        has_l7 = ar["l7"] and ar["l7_gp"] >= 1 and ar["l7"]["MIN"] >= 8
        has_l15 = ar["l15"] and ar["l15_gp"] >= 1 and ar["l15"]["MIN"] >= 8
        has_l30 = ar["l30"] and ar["l30_gp"] >= 1 and ar["l30"]["MIN"] >= 8
        prev_z = round(pr["z"], 2) if (pr and pr["z"] is not None) else None
        prev_ts = round(pr["ts"], 3) if pr else None
        prev_usg = pr["usg"] if (pr and pr.get("usg") is not None) else None
        ts_d = round((ar["act"]["TS%"] - pr["ts"]) * 100.0, 1) if (pr and ar["act"]["TS%"] > 0) else None
        z_yoy = round(ar["z_act"] - pr["z"], 2) if (pr and pr["z"] is not None) else None
        usg_yoy = round(ar["act"]["USG_p36"] - prev_usg, 1) if (prev_usg is not None and ar["act"]["MIN"] >= 8) else None
        est = synth_hashtag_proj(ar, proj27_by_name.get(n), act26_by_name.get(n), ht_row=None)
        pid_val = int(ar["id"])
        inj_info = inj_by_pid.get(pid_val) or inj_by_name.get(n)
        extras.append({
            "rk": 0, "name": ar["name"], "nba": nba, "pro_tid": pro_tid, "age": age,
            "pid": pid_val,
            "po": f"{sc[0]}-{sc[1]}-{sc[2]}", "pot": sum(sc),
            "team": team_ab, "tid": tid, "slot": slot_id, "inj": inj, "inj_info": inj_info,
            "ht_gp": est["ht_gp"], "ht_est": True,
            "ht": est["ht"], "p3": est["p3"],
            "ht_adj": est["ht"], "p3_adj": est["p3"],
            "zc_ht_adj": est["zc_ht"], "ht_s_adj": est["ht_s"],
            "act_z": round(ar["z_act"], 2),
            "l7_z": round(ar["z_l7"], 2) if ar["z_l7"] is not None else None,
            "l15_z": round(ar["z_l15"], 2) if ar["z_l15"] is not None else None,
            "l30_z": round(ar["z_l30"], 2) if ar["z_l30"] is not None else None,
            "zc_ht": est["zc_ht"],
            "zc_act": [round(ar["zc_act"][c], 2) for c in CATS],
            "zc_l7": [round(ar["zc_l7"][c], 2) for c in CATS] if ar.get("zc_l7") else None,
            "zc_l15": [round(ar["zc_l15"][c], 2) for c in CATS] if ar.get("zc_l15") else None,
            "zc_l30": [round(ar["zc_l30"][c], 2) for c in CATS] if ar.get("zc_l30") else None,
            "ht_vol": est["ht_vol"],
            "act_vol": [round(ar["act"]["FGA"], 1), round(ar["act"]["FTA"], 1), round(ar["act"]["3PA"], 1)],
            "l7_vol": [round(ar["l7"]["FGA"], 1), round(ar["l7"]["FTA"], 1), round(ar["l7"]["3PA"], 1)] if (ar["l7"] and ar["l7_gp"] >= 1) else None,
            "l15_vol": [round(ar["l15"]["FGA"], 1), round(ar["l15"]["FTA"], 1), round(ar["l15"]["3PA"], 1)] if (ar["l15"] and ar["l15_gp"] >= 1) else None,
            "l30_vol": [round(ar["l30"]["FGA"], 1), round(ar["l30"]["FTA"], 1), round(ar["l30"]["3PA"], 1)] if (ar["l30"] and ar["l30_gp"] >= 1) else None,
            "prev_z": prev_z, "z_yoy": z_yoy,
            "usg": round(ar["act"]["USG_p36"], 1),
            "prev_usg": prev_usg, "usg_yoy": usg_yoy,
            "ts": round(ar["act"]["TS%"], 3),
            "prev_ts": prev_ts, "ts_d": ts_d,
            "ht_s": est["ht_s"],
            "act_s": pack_act(ar["act"], ar["gp"]),
            "l7_s": pack_act(ar["l7"], ar["l7_gp"]) if ar["l7_gp"] >= 1 else None,
            "l15_s": pack_act(ar["l15"], ar["l15_gp"]) if ar["l15_gp"] >= 1 else None,
            "l30_s": pack_act(ar["l30"], ar["l30_gp"]) if ar["l30_gp"] >= 1 else None,
            "usg_l7": round(ar["l7"]["USG_p36"], 1) if has_l7 else None,
            "usg_l15": round(ar["l15"]["USG_p36"], 1) if has_l15 else None,
            "usg_l30": round(ar["l30"]["USG_p36"], 1) if has_l30 else None,
            "usg_d": round(ar["l7"]["USG_p36"] - ar["act"]["USG_p36"], 1) if (has_l7 and ar["act"]["MIN"] >= 8) else None,
            "min_d": round(ar["l7"]["MIN"] - ar["act"]["MIN"], 1) if has_l7 else None,
            "perf_d": round(ar["z_l7"] - ar["z_act"], 2) if (has_l7 and ar["z_l7"] is not None) else None,
            "usg_d15": round(ar["l15"]["USG_p36"] - ar["act"]["USG_p36"], 1) if (has_l15 and ar["act"]["MIN"] >= 8) else None,
            "min_d15": round(ar["l15"]["MIN"] - ar["act"]["MIN"], 1) if has_l15 else None,
            "perf_d15": round(ar["z_l15"] - ar["z_act"], 2) if (has_l15 and ar["z_l15"] is not None) else None,
            "usg_d30": round(ar["l30"]["USG_p36"] - ar["act"]["USG_p36"], 1) if (has_l30 and ar["act"]["MIN"] >= 8) else None,
            "min_d30": round(ar["l30"]["MIN"] - ar["act"]["MIN"], 1) if has_l30 else None,
            "perf_d30": round(ar["z_l30"] - ar["z_act"], 2) if (has_l30 and ar["z_l30"] is not None) else None,
        })

    # Include any 0-GP rostered players not yet in ht_list or act_records
    for t in league.get("teams", []):
        for e in t.get("roster", {}).get("entries", []):
            pl = e.get("playerPoolEntry", {}).get("player", {})
            if not pl:
                continue
            n = norm_name(pl["fullName"])
            if n in seen:
                continue
            seen.add(n)
            pr = prev_by_name.get(n)
            age = ages_map.get(str(pl["id"])) or (ages_map.get(pr["pid"]) if pr else None) or ages_map.get(pl["fullName"].lower().strip())
            pro_tid = int(pl.get("proTeamId") or 0)
            nba = pro_teams[str(pro_tid)]["abbrev"] if str(pro_tid) in pro_teams else pro_to_nba.get(pro_tid, "NBA")
            sc4 = get_po4(nba)
            sc = sc4[1:]  # W20-W21-W22
            est = synth_hashtag_proj(None, proj27_by_name.get(n), act26_by_name.get(n), ht_row=None)
            pid_val = int(pl["id"])
            inj_info = inj_by_pid.get(pid_val) or inj_by_name.get(n)
            extras.append({
                "rk": 0, "name": pl["fullName"], "nba": nba, "pro_tid": pro_tid, "age": age,
                "pid": pid_val,
                "po": f"{sc[0]}-{sc[1]}-{sc[2]}", "pot": sum(sc),
                "team": t.get("abbrev", str(t["id"])), "tid": t["id"],
                "slot": int(e.get("lineupSlotId", -1)), "inj": pl.get("injuryStatus", "ACTIVE"), "inj_info": inj_info,
                "ht_gp": est["ht_gp"], "ht_est": True,
                "ht": est["ht"], "p3": est["p3"],
                "ht_adj": est["ht"], "p3_adj": est["p3"],
                "zc_ht_adj": est["zc_ht"], "ht_s_adj": est["ht_s"],
                "act_z": None, "l7_z": None, "l15_z": None, "l30_z": None,
                "zc_ht": est["zc_ht"], "zc_act": None, "zc_l7": None, "zc_l15": None, "zc_l30": None,
                "ht_vol": est["ht_vol"], "act_vol": None, "l7_vol": None, "l15_vol": None, "l30_vol": None,
                "prev_z": round(pr["z"], 2) if (pr and pr["z"] is not None) else None,
                "z_yoy": None, "usg": None,
                "prev_usg": pr["usg"] if (pr and pr.get("usg") is not None) else None, "usg_yoy": None,
                "ts": None,
                "prev_ts": round(pr["ts"], 3) if pr else None, "ts_d": None,
                "ht_s": est["ht_s"], "act_s": None, "l7_s": None, "l15_s": None, "l30_s": None,
                "usg_l7": None, "usg_l15": None, "usg_l30": None, "usg_d": None, "min_d": None, "perf_d": None,
                "usg_d15": None, "min_d15": None, "perf_d15": None,
                "usg_d30": None, "min_d30": None, "perf_d30": None,
            })

    extras.sort(key=lambda x: x["ht"], reverse=True)
    extra_rk = max((p["rank"] for p in ht_list), default=0) + 1
    for ex in extras:
        ex["rk"] = extra_rk
        players_out.append(ex)
        extra_rk += 1

    act_ranked = sorted(
        [p for p in players_out if p.get("act_z") is not None],
        key=lambda x: x["act_z"],
        reverse=True,
    )
    for idx, p in enumerate(act_ranked, 1):
        p["act_rk"] = idx
    for p in players_out:
        p.setdefault("act_rk", None)

    # Build current-week Live H2H data from league_data.json + cached nba_schedule.json
    st_info = league.get("status", {})
    mp = int(st_info.get("currentMatchupPeriod", 1) or 1)
    cur_sp = int(league.get("scoringPeriodId") or st_info.get("latestScoringPeriod") or 1)
    first_sp = int(st_info.get("firstScoringPeriod", 1) or 1)
    final_sp = int(st_info.get("finalScoringPeriod", 160) or 160)
    starter_slots = int(league.get("settings", {}).get("rosterSettings", {}).get("lineupSlotCounts", {}).get("11", 9) or 9)

    date_to_sp = {v: int(k) for k, v in sp_dates.items()}
    def has_nba_games(sp_num):
        sp_s = str(sp_num)
        return any(sp_s in tinfo.get("games", {}) for tinfo in pro_teams.values())

    def mon_sun_sps(anchor_dt):
        mon_dt = anchor_dt - datetime.timedelta(days=anchor_dt.weekday())
        sps = []
        for i in range(7):
            d_iso = (mon_dt + datetime.timedelta(days=i)).isoformat()
            if d_iso in date_to_sp:
                sp_num = date_to_sp[d_iso]
                if first_sp <= sp_num <= final_sp:
                    sps.append(sp_num)
        return sps

    week_sps = []
    if str(cur_sp) in sp_dates:
        cur_dt = datetime.date.fromisoformat(sp_dates[str(cur_sp)])
        week_sps = mon_sun_sps(cur_dt)
        if sum(1 for sp_num in week_sps if has_nba_games(sp_num)) <= 3:
            mon_dt = cur_dt - datetime.timedelta(days=cur_dt.weekday())
            prev_sps = mon_sun_sps(mon_dt - datetime.timedelta(days=7))
            next_sps = mon_sun_sps(mon_dt + datetime.timedelta(days=7))
            prev_gc = sum(1 for sp_num in prev_sps if has_nba_games(sp_num))
            next_gc = sum(1 for sp_num in next_sps if has_nba_games(sp_num))
            if 1 <= prev_gc <= 4:
                week_sps = sorted(set(prev_sps + week_sps))
            elif 1 <= next_gc <= 4:
                week_sps = sorted(set(week_sps + next_sps))

    days = []
    for sp_num in week_sps:
        dt = datetime.date.fromisoformat(sp_dates[str(sp_num)])
        days.append({
            "sp": sp_num,
            "date": dt.isoformat(),
            "dow": dt.strftime("%a"),
            "label": f"{dt.strftime('%a')} {dt.month}/{dt.day}",
            "past": sp_num < cur_sp,
            "today": sp_num == cur_sp,
        })

    week_sp_strs = {str(sp_num) for sp_num in week_sps}
    team_sched = {}
    for tid_s, tinfo in pro_teams.items():
        gmap = {}
        for sp_s, g in tinfo.get("games", {}).items():
            if sp_s in week_sp_strs:
                gmap[sp_s] = ("vs " if g["home"] else "@") + g["opp"]
        team_sched[tid_s] = gmap

    nba_past_sched = {}
    for tid_s, tinfo in pro_teams.items():
        past_list = []
        for sp_s, g in tinfo.get("games", {}).items():
            sp_i = int(sp_s)
            if 1 <= sp_i < cur_sp and sp_s in sp_dates:
                past_list.append([sp_i, sp_dates[sp_s], ("vs " if g["home"] else "@") + g["opp"]])
        past_list.sort(key=lambda x: x[0], reverse=True)
        nba_past_sched[tid_s] = past_list

    STAT_IDS = {
        "0": "PTS", "6": "REB", "3": "AST", "2": "STL", "1": "BLK",
        "17": "3PM", "11": "TO", "13": "FGM", "14": "FGA", "15": "FTM", "16": "FTA",
    }
    today_played = {}

    def extract_cumulative(side):
        sbs = (side or {}).get("cumulativeScore", {}).get("scoreByStat") or {}
        out = {key: float(sbs.get(sid, {}).get("score", 0.0) or 0.0) for sid, key in STAT_IDS.items()}
        for key in out:
            out[key] = round(out[key], 1)
        fga, fta = out["FGA"], out["FTA"]
        out["FG%"] = round(out["FGM"] / fga, 4) if fga > 0 else 0.0
        out["FT%"] = round(out["FTM"] / fta, 4) if fta > 0 else 0.0
        return out

    def extract_live(side):
        out = extract_cumulative(side)
        rfc = (side or {}).get("rosterForCurrentScoringPeriod") or {}
        for e in rfc.get("entries", []):
            slot_id = int(e.get("lineupSlotId", -1))
            pl = (e.get("playerPoolEntry") or {}).get("player") or {}
            st_cur = next(
                (
                    s for s in pl.get("stats", [])
                    if s.get("scoringPeriodId") == cur_sp and s.get("statSourceId") == 0 and s.get("statSplitTypeId") == 5
                ),
                None,
            )
            if not st_cur:
                continue
            st_map = st_cur.get("stats") or {}
            if st_map.get("40") is not None:
                if pl.get("fullName"):
                    today_played[pl["fullName"]] = True
                if slot_id not in (12, 13):
                    for sid, key in STAT_IDS.items():
                        out[key] += float(st_map.get(sid) or 0.0)
        for key in out:
            out[key] = round(out[key], 1)
        fga, fta = out["FGA"], out["FTA"]
        out["FG%"] = round(out["FGM"] / fga, 4) if fga > 0 else 0.0
        out["FT%"] = round(out["FTM"] / fta, 4) if fta > 0 else 0.0
        return out

    live_matchups = []
    for m in league.get("schedule", []):
        if m.get("matchupPeriodId") != mp:
            continue
        h_side = m.get("home") or {}
        a_side = m.get("away") or {}
        h_id = h_side.get("teamId")
        a_id = a_side.get("teamId")
        if h_id is None or a_id is None:
            continue
        live_matchups.append({
            "home_id": int(h_id),
            "away_id": int(a_id),
            "home_live": extract_live(h_side),
            "away_live": extract_live(a_side),
        })
    live_matchups.sort(key=lambda m: 0 if my_team_id in (m["home_id"], m["away_id"]) else 1)

    live_week = {
        "mp": mp,
        "cur_sp": cur_sp,
        "starter_slots": starter_slots,
        "days": days,
        "team_sched": team_sched,
        "today_played": today_played,
        "matchups": live_matchups,
        "ddt_team_id": my_team_id,
    }

    # Build other regular-season weeks (past actuals W1..mp-1 and future schedules mp+1..18)
    other_weeks = {}
    zero_stats = {k: 0.0 for k in list(STAT_IDS.values()) + ["FG%", "FT%"]}
    cur_mon = (datetime.date.fromisoformat(sp_dates[str(cur_sp)]) - datetime.timedelta(days=datetime.date.fromisoformat(sp_dates[str(cur_sp)]).weekday())) if str(cur_sp) in sp_dates else None
    all_mps = sorted({int(m.get("matchupPeriodId", 0)) for m in league.get("schedule", []) if m.get("matchupPeriodId")})
    for w in all_mps:
        if w == mp:
            continue
        is_past = w < mp
        w_days = []
        w_sp_strs = set()
        if w in mp_sps_map:
            for sp_num in mp_sps_map[w]:
                dt = datetime.date.fromisoformat(sp_dates[str(sp_num)])
                w_sp_strs.add(str(sp_num))
                w_days.append({
                    "sp": sp_num,
                    "date": dt.isoformat(),
                    "dow": dt.strftime("%a"),
                    "label": f"{dt.strftime('%a')} {dt.month}/{dt.day}",
                    "past": is_past,
                    "today": False,
                })
        w_sched = {}
        if not is_past:
            for tid_s, tinfo in pro_teams.items():
                gmap = {sp_s: ("vs " if g["home"] else "@") + g["opp"] for sp_s, g in tinfo.get("games", {}).items() if sp_s in w_sp_strs}
                w_sched[tid_s] = gmap
        w_matchups = []
        for m in league.get("schedule", []):
            if m.get("matchupPeriodId") != w:
                continue
            h_side, a_side = m.get("home") or {}, m.get("away") or {}
            h_id, a_id = h_side.get("teamId"), a_side.get("teamId")
            if h_id is None or a_id is None:
                continue
            w_matchups.append({
                "home_id": int(h_id),
                "away_id": int(a_id),
                "home_live": extract_cumulative(h_side) if is_past else zero_stats,
                "away_live": extract_cumulative(a_side) if is_past else zero_stats,
            })
        w_matchups.sort(key=lambda m: 0 if my_team_id in (m["home_id"], m["away_id"]) else 1)
        if w_days:
            d0 = datetime.date.fromisoformat(w_days[0]["date"])
            d1 = datetime.date.fromisoformat(w_days[-1]["date"])
            lbl = f"W{w} ({d0.strftime('%b %d')}–{d1.strftime('%b %d')})"
        else:
            lbl = f"W{w}"
        other_weeks[str(w)] = {
            "mp": w,
            "label": lbl,
            "status": "past" if is_past else "future",
            "cur_sp": -1,
            "starter_slots": starter_slots,
            "days": w_days,
            "team_sched": w_sched,
            "today_played": {},
            "matchups": w_matchups,
            "ddt_team_id": my_team_id,
        }

    # Compute weekly category consistency (Raw Mean/Std/CV% + Equal-Games Within-Team CV%)
    import math
    def compute_stat_consistency(week_team_rows):
        if not week_team_rows:
            return []
        n_tw = len(week_team_rows)
        by_wk = defaultdict(list)
        for mp_i, tid_i, tw in week_team_rows:
            by_wk[mp_i].append((tid_i, tw))
        wk_pts = {mp_i: sum(tw.get("PTS", 0.0) for _, tw in arr) / len(arr) for mp_i, arr in by_wk.items()}
        med_pts = sorted(wk_pts.values())[len(wk_pts) // 2] or 1.0
        norm_by_team = defaultdict(list)
        for mp_i, arr in by_wk.items():
            fac = (wk_pts[mp_i] / med_pts) or 1.0
            for tid_i, tw in arr:
                norm_by_team[tid_i].append({c: (float(tw.get(c, 0.0) or 0.0) if "%" in c else float(tw.get(c, 0.0) or 0.0) / fac) for c in CATS})

        out_sc = []
        for c in CATS:
            vals = [float(tw.get(c, 0.0) or 0.0) for _, _, tw in week_team_rows]
            mean_v = sum(vals) / n_tw
            std_v = math.sqrt(sum((v - mean_v) ** 2 for v in vals) / n_tw)
            cv_pct = (std_v / mean_v * 100.0) if mean_v > 0 else 0.0

            nvals = [x[c] for arr in norm_by_team.values() for x in arr]
            nmean = sum(nvals) / len(nvals) if nvals else 0.0
            ss_w = 0.0
            df_w = 0
            for arr in norm_by_team.values():
                if len(arr) < 2:
                    continue
                tm = sum(x[c] for x in arr) / len(arr)
                ss_w += sum((x[c] - tm) ** 2 for x in arr)
                df_w += len(arr) - 1
            norm_sd = math.sqrt(ss_w / df_w) if df_w > 0 else std_v
            norm_cv = (norm_sd / nmean * 100.0) if nmean > 0 else cv_pct

            out_sc.append({
                "cat": c,
                "n": n_tw,
                "mean": round(mean_v, 3 if "%" in c else 1),
                "std": round(std_v, 3 if "%" in c else 1),
                "cv": round(cv_pct, 1),
                "norm_cv": round(norm_cv, 1),
            })
        out_sc.sort(key=lambda x: x["norm_cv"])
        return out_sc

    past_team_weeks = []
    for w_obj in other_weeks.values():
        if w_obj.get("status") != "past":
            continue
        mp_i = w_obj.get("mp")
        for mm in w_obj.get("matchups", []):
            past_team_weeks.append((mp_i, mm["home_id"], mm["home_live"]))
            past_team_weeks.append((mp_i, mm["away_id"], mm["away_live"]))
    stat_consistency = compute_stat_consistency(past_team_weeks)

    def compute_player_cat_corr(player_stat_dicts):
        n = len(player_stat_dicts)
        if n < 10:
            return None
        means_c = {c: sum(r[c] for r in player_stat_dicts) / n for c in CATS}
        stds_c = {c: math.sqrt(sum((r[c] - means_c[c]) ** 2 for r in player_stat_dicts) / n) for c in CATS}
        corr_m, cov_m = [], []
        for c1 in CATS:
            cr, cvr = [], []
            for c2 in CATS:
                cov_v = sum((r[c1] - means_c[c1]) * (r[c2] - means_c[c2]) for r in player_stat_dicts) / n
                denom = stds_c[c1] * stds_c[c2]
                r_v = (cov_v / denom) if denom > 0 else 0.0
                cr.append(round(r_v, 2))
                cvr.append(round(cov_v, 4 if ("%" in c1 and "%" in c2) else (3 if ("%" in c1 or "%" in c2) else 2)))
            corr_m.append(cr)
            cov_m.append(cvr)
        return {"n": n, "corr": corr_m, "cov": cov_m}

    p_rows_27 = []
    for p in players_out:
        s = p.get("act_s")
        if s and s[0] >= 5 and s[1] >= 15.0:
            # act_s: [gp, mpg, fg%, ft%, 3pm, pts, reb, ast, stl, blk, to]
            p_rows_27.append({"PTS": s[5], "REB": s[6], "AST": s[7], "STL": s[8], "BLK": s[9], "3PM": s[4], "FG%": s[2], "FT%": s[3], "TO": s[10]})
    p_rows_26 = []
    for nm_k, pr26 in act26_by_name.items():
        if nm_k in prev_by_name and (pr26.get("MIN") or 0) >= 15.0:
            p_rows_26.append({c: float(pr26.get(c, 0.0) or 0.0) for c in CATS})

    cat_corr_27 = compute_player_cat_corr(p_rows_27)
    cat_corr_26 = compute_player_cat_corr(p_rows_26)

    def compute_team_cat_corr(week_team_rows):
        if len(week_team_rows) < 5:
            return None
        by_wk = defaultdict(list)
        for mp_i, tid_i, tw in week_team_rows:
            by_wk[mp_i].append((tid_i, tw))
        wk_pts = {mp_i: sum(tw.get("PTS", 0.0) for _, tw in arr) / len(arr) for mp_i, arr in by_wk.items()}
        med_pts = sorted(wk_pts.values())[len(wk_pts) // 2] or 1.0
        rows_n = []
        for mp_i, arr in by_wk.items():
            fac = (wk_pts[mp_i] / med_pts) or 1.0
            for _, tw in arr:
                rows_n.append({c: (float(tw.get(c, 0.0) or 0.0) if "%" in c else float(tw.get(c, 0.0) or 0.0) / fac) for c in CATS})
        return compute_player_cat_corr(rows_n)

    team_corr_27 = compute_team_cat_corr(past_team_weeks)
    team_corr_26 = None

    stat_consistency_2026 = []
    hist_2026_path = os.path.join(ROOT, "espn_2026_history.json")
    if os.path.exists(hist_2026_path):
        try:
            with open(hist_2026_path) as f:
                hist26 = json.load(f)
            tw26 = []
            for m in hist26.get("schedule", []):
                mp_i = m.get("matchupPeriodId") or 0
                if mp_i > 18:
                    continue
                for side_k in ("home", "away"):
                    sd = m.get(side_k) or {}
                    tid_i = sd.get("teamId")
                    if tid_i and (sd.get("cumulativeScore") or {}).get("scoreByStat"):
                        tw26.append((mp_i, int(tid_i), extract_cumulative(sd)))
            stat_consistency_2026 = compute_stat_consistency(tw26)
            team_corr_26 = compute_team_cat_corr(tw26)
        except Exception:
            stat_consistency_2026 = []
            team_corr_26 = None

    # 20-Team VORP & Availability-Adjusted Value
    healthy_fas = [p for p in players_out if p.get("tid", 0) == 0 and (not p.get("inj") or p["inj"] == "ACTIVE")]
    top5_fa_ht = sorted([p["ht"] for p in healthy_fas if p.get("ht") is not None], reverse=True)[:5]
    top5_fa_p3 = sorted([p["p3"] for p in healthy_fas if p.get("p3") is not None], reverse=True)[:5]
    repl_ht = sum(top5_fa_ht) / len(top5_fa_ht) if top5_fa_ht else -1.5
    repl_p3 = sum(top5_fa_p3) / len(top5_fa_p3) if top5_fa_p3 else 0.0
    max_gp27 = max((p["act_s"][0] for p in players_out if p.get("act_s")), default=20) or 20
    gp26_by_name = {}
    for pid, po in player_objs.items():
        nm = norm_name(po["fullName"])
        for s in po.get("stats", []):
            if s.get("seasonId") == 2026 and s.get("statSourceId") == 0 and s.get("statSplitTypeId") == 0:
                gp26_by_name[nm] = int((s.get("stats") or {}).get("42") or (s.get("stats") or {}).get("40") or 0)
                break
    for p in players_out:
        p["vorp_ht"] = round(p["ht"] - repl_ht, 2) if p.get("ht") is not None else None
        p["vorp_p3"] = round(p["p3"] - repl_p3, 2) if p.get("p3") is not None else None
        gp27 = p["act_s"][0] if p.get("act_s") else 0
        r27 = min(1.0, gp27 / max_gp27)
        gp26 = gp26_by_name.get(norm_name(p["name"]))
        r26 = min(1.0, gp26 / 82.0) if (gp26 and gp26 > 0) else r27
        dur = max(0.45, min(1.0, 0.55 * r27 + 0.45 * r26))
        if p.get("inj") == "OUT":
            dur = min(dur, 0.85)
        p["dur"] = round(dur * 100.0, 0)
        p["avail_z"] = round(p["ht"] * dur, 2) if (p.get("ht") is not None and p["ht"] > 0) else p.get("ht")

    # Playoff Light-Day & Heavy-Day Overflow (W20-W22)
    playoff_sched_health = []
    if all(pw in mp_sps_map for pw in (20, 21, 22)):
        for t in team_rows:
            tid_i = t["id"]
            top10_pls = sorted([p for p in players_out if p.get("tid") == tid_i], key=lambda x: x.get("ht") or -99, reverse=True)[:10]
            tot_g = usable_g = light_slots = 0
            for pw in (20, 21, 22):
                for sp_n in mp_sps_map[pw]:
                    sp_s = str(sp_n)
                    nba_day_cnt = sum(1 for tinfo in pro_teams.values() if sp_s in tinfo.get("games", {}))
                    my_day_cnt = sum(1 for p in top10_pls if sp_s in pro_teams.get(str(p.get("pro_tid") or 0), {}).get("games", {}))
                    tot_g += my_day_cnt
                    usable_g += min(starter_slots, my_day_cnt)
                    if nba_day_cnt <= 7 and my_day_cnt < starter_slots:
                        light_slots += (starter_slots - my_day_cnt)
            playoff_sched_health.append({
                "id": tid_i, "abbrev": t["abbrev"], "name": t["name"],
                "tot_g": tot_g, "usable_g": usable_g, "overflow_g": tot_g - usable_g, "light_slots": light_slots,
            })
        playoff_sched_health.sort(key=lambda x: (x["usable_g"], -x["overflow_g"]), reverse=True)

    # Remaining Strength of Schedule (SoS) & Top-6 Bye / Playoff Odds (All 20 Teams)
    import random
    CV_W = {"PTS": 0.137, "REB": 0.149, "AST": 0.185, "STL": 0.221, "BLK": 0.301, "3PM": 0.197, "TO": 0.175}
    SD_W = {"FG%": 0.028, "FT%": 0.047}
    def norm_cdf_r(z): return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))
    def mprob_r(sA, sB):
        dp = [1.0] + [0.0] * 9
        for c in CATS:
            rev = (c == "TO")
            vA, vB = sA[c], sB[c]
            sdA = SD_W.get(c, abs(vA) * CV_W.get(c, 0))
            sdB = SD_W.get(c, abs(vB) * CV_W.get(c, 0))
            comb = math.sqrt(sdA * sdA + sdB * sdB) or 1e-6
            p = norm_cdf_r(((vB - vA) if rev else (vA - vB)) / comb)
            nxt = [0.0] * 10
            for k in range(10):
                if dp[k] == 0: continue
                nxt[k] += dp[k] * (1 - p)
                if k + 1 < 10: nxt[k + 1] += dp[k] * p
            dp = nxt
        return sum(dp[5:])

    def build_sos(pool_rows):
        tmap_s = {t["id"]: t for t in pool_rows}
        rem_m = []
        for w_i in range(mp, 19):
            w_src = live_week if w_i == mp else other_weeks.get(str(w_i), {})
            for mm in w_src.get("matchups", []):
                h_id, a_id = mm["home_id"], mm["away_id"]
                if h_id in tmap_s and a_id in tmap_s:
                    rem_m.append((h_id, a_id, mprob_r(tmap_s[h_id]["stats"], tmap_s[a_id]["stats"])))
        base_w = {}
        for t in pool_rows:
            parts = [int(x) for x in t["rec"].split("-")]
            base_w[t["id"]] = parts[0] + 0.5 * (parts[2] if len(parts) > 2 else 0)
        rng = random.Random(42)
        N_SIM = 3000
        top6_c = {t["id"]: 0 for t in pool_rows}
        top10_c = {t["id"]: 0 for t in pool_rows}
        for _ in range(N_SIM):
            sim_w = dict(base_w)
            for h_id, a_id, p_h in rem_m:
                if rng.random() < p_h:
                    sim_w[h_id] += 1.0
                else:
                    sim_w[a_id] += 1.0
            ranked = sorted(sim_w.items(), key=lambda kv: (kv[1], tmap_s[kv[0]]["ap_pct"]), reverse=True)
            for idx_r, (tid_r, _) in enumerate(ranked):
                if idx_r < 6: top6_c[tid_r] += 1
                if idx_r < 10: top10_c[tid_r] += 1
        out_s = []
        for t in pool_rows:
            tid_i = t["id"]
            opp_aps, my_probs, exp_rem = [], [], 0.0
            for h_id, a_id, p_h in rem_m:
                if h_id == tid_i:
                    opp_aps.append(tmap_s[a_id]["ap_pct"])
                    my_probs.append(p_h)
                    exp_rem += p_h
                elif a_id == tid_i:
                    opp_aps.append(tmap_s[h_id]["ap_pct"])
                    my_probs.append(1.0 - p_h)
                    exp_rem += (1.0 - p_h)
            avg_win_p = (sum(my_probs) / len(my_probs)) if my_probs else 0.5
            out_s.append({
                "id": tid_i, "abbrev": t["abbrev"], "name": t["name"], "rec": t["rec"],
                "ap_pct": t["ap_pct"],
                "rem_games": len(my_probs),
                "exp_rem": round(exp_rem, 1),
                "rem_sos": round((sum(opp_aps) / len(opp_aps) * 100.0) if opp_aps else 50.0, 1),
                "rem_sos_matchup": round((1.0 - avg_win_p) * 100.0, 1),
                "exp_final": round(base_w[tid_i] + exp_rem, 1),
                "top6_pct": round(top6_c[tid_i] / N_SIM * 100.0, 1),
                "top10_pct": round(top10_c[tid_i] / N_SIM * 100.0, 1),
            })
        out_s.sort(key=lambda x: (x["top6_pct"], x["exp_final"]), reverse=True)
        return out_s

    sos_standings = build_sos(teams_act10)
    sos_standings_ht = build_sos(teams_ht)

    sq_updated = {}
    sq_by_name = {}
    sq_path = os.path.join(ROOT, "shot_quality.json")
    if os.path.exists(sq_path):
        sq_updated["loc"] = datetime.datetime.fromtimestamp(os.path.getmtime(sq_path)).strftime("%Y-%m-%d %H:%M")
        with open(sq_path) as f:
            for sp in json.load(f).get("players", []):
                sq_by_name[norm_name(sp["name"])] = sp
    for p in players_out:
        sp = sq_by_name.get(norm_name(p["name"]))
        if sp:
            p["sq"] = sp["sq"]
            p["efg"] = sp["efg"]
            p["sm"] = sp["sm"]
            p["sq_fga"] = sp["fga"]
            p["rim_pct"] = sp["rim_pct"]
            p["mid_pct"] = sp["mid_pct"]
            p["three_pct"] = sp["three_pct"]
            if "sm_26" in sp:
                p["sq_26"] = sp["sq_26"]
                p["efg_26"] = sp["efg_26"]
                p["sm_26"] = sp["sm_26"]
                p["fga_26"] = sp["fga_26"]

    sc_by_name = {}
    sc_path = os.path.join(ROOT, "shotchart_sq.json")
    if os.path.exists(sc_path):
        sq_updated["sc"] = datetime.datetime.fromtimestamp(os.path.getmtime(sc_path)).strftime("%Y-%m-%d %H:%M")
        with open(sc_path) as f:
            for sp in json.load(f).get("players", []):
                sc_by_name[norm_name(sp["name"])] = sp

    def _logit_prob(val):
        val = max(0.05, min(0.95, float(val)))
        return math.log(val / (1.0 - val))

    def parse_defender_shots(path):
        with open(path) as f:
            raw_def_shots = json.load(f)
        buckets = ["0-2 Feet - Very Tight", "2-4 Feet - Tight", "4-6 Feet - Open", "6+ Feet - Wide Open"]
        lg_2m, lg_3a = {}, {}
        all_2m = all_2a = all_3m = all_3a = 0.0
        by_pname = {}
        for b in buckets:
            rs = (raw_def_shots.get(b) or {}).get("resultSets", [{}])[0]
            hdr = rs.get("headers", [])
            idx = {h: i for i, h in enumerate(hdr)}
            s2m = s2a = s3m = s3a = 0.0
            for r in rs.get("rowSet", []):
                nm = norm_name(r[idx["PLAYER_NAME"]])
                fga = float(r[idx["FGA"]] or 0)
                fgm = float(r[idx["FGM"]] or 0)
                fg2a = float(r[idx["FG2A"]] or 0)
                fg2m = float(r[idx["FG2M"]] or 0)
                fg3a = float(r[idx["FG3A"]] or 0)
                fg3m = float(r[idx["FG3M"]] or 0)
                s2m += fg2m; s2a += fg2a; s3m += fg3m; s3a += fg3a
                all_2m += fg2m; all_2a += fg2a; all_3m += fg3m; all_3a += fg3a
                by_pname.setdefault(nm, {})[b] = (fga, fgm, fg2a, fg2m, fg3a, fg3m)
            lg_2m[b] = (s2m / s2a) if s2a > 0 else 0.50
            lg_3a[b] = (1.5 * s3m / s3a) if s3a > 0 else 0.50
        lg_all_2pt = (all_2m / all_2a) if all_2a > 0 else 0.50
        lg_all_3efg = (1.5 * all_3m / all_3a) if all_3a > 0 else 0.50
        out = {}
        for nm, ent in by_pname.items():
            tot_a = tot_efgm = exp_efgm = open_a = tight_a = tot_2a = tot_3a = 0.0
            b_fga = {b: 0.0 for b in buckets}
            for b, (fga, fgm, fg2a, fg2m, fg3a, fg3m) in ent.items():
                tot_a += fga; tot_2a += fg2a; tot_3a += fg3a
                tot_efgm += fg2m + 1.5 * fg3m
                exp_efgm += fg2a * lg_2m[b] + fg3a * lg_3a[b]
                b_fga[b] = fga
                if b.startswith("4-6") or b.startswith("6+"):
                    open_a += fga
                else:
                    tight_a += fga
            if tot_a > 0:
                def_sq = round(exp_efgm / tot_a, 4)
                def_efg = round(tot_efgm / tot_a, 4)
                base_2p3p = (tot_2a * lg_all_2pt + tot_3a * lg_all_3efg) / tot_a
                out[nm] = {
                    "def_sq": def_sq, "def_efg": def_efg, "def_sm": round(def_efg - def_sq, 4),
                    "def_fga": int(round(tot_a)), "base_2p3p": base_2p3p, "contest_adj": round(def_sq - base_2p3p, 4),
                    "open_pct": round(open_a / tot_a, 3), "tight_pct": round(tight_a / tot_a, 3),
                    "d02_pct": round(b_fga["0-2 Feet - Very Tight"] / tot_a, 3),
                    "d24_pct": round(b_fga["2-4 Feet - Tight"] / tot_a, 3),
                    "d46_pct": round(b_fga["4-6 Feet - Open"] / tot_a, 3),
                    "d6p_pct": round(b_fga["6+ Feet - Wide Open"] / tot_a, 3),
                }
        return out

    def_shots_path = os.path.join(ROOT, "nba_defender_shots.json")
    def_shots_26_path = os.path.join(ROOT, "nba_defender_shots_2526.json")
    def_26 = parse_defender_shots(def_shots_26_path) if os.path.exists(def_shots_26_path) else {}
    if os.path.exists(def_shots_path):
        sq_updated["def"] = datetime.datetime.fromtimestamp(os.path.getmtime(def_shots_path)).strftime("%Y-%m-%d %H:%M")
        def_27 = parse_defender_shots(def_shots_path)
        # First pass: attach raw defender-distance and ShotChart+Action fields
        def_ctx = {}
        for p in players_out:
            key = norm_name(p["name"])
            cur = def_27.get(key)
            if not cur:
                continue
            def_sq, base_2p3p, contest_adj = cur["def_sq"], cur["base_2p3p"], cur["contest_adj"]
            p.update({k: cur[k] for k in ("def_sq", "def_efg", "def_sm", "def_fga", "open_pct", "tight_pct", "d02_pct", "d24_pct", "d46_pct", "d6p_pct", "contest_adj")})
            contest_logit = _logit_prob(def_sq) - _logit_prob(base_2p3p)
            def_ctx[key] = (def_sq, base_2p3p, contest_adj, contest_logit)
            prev_d = def_26.get(key)
            if prev_d and prev_d["def_fga"] >= 50:
                p["open_pct_26"] = prev_d["open_pct"]
                p["tight_pct_26"] = prev_d["tight_pct"]
                p["def_sq_26"] = prev_d["def_sq"]
                p["def_sm_26"] = prev_d["def_sm"]
            scp = sc_by_name.get(key)
            if scp:
                p["sc_sq"] = scp["sq"]
                p["sc_efg"] = scp["efg"]
                p["sc_sm"] = scp["sm"]
                p["sc_fga"] = scp["fga"]
                if "sm_26" in scp:
                    p["sc_sq_26"] = scp["sq_26"]
                    p["sc_sm_26"] = scp["sm_26"]

        # Fit FGA-weighted OLS on (1, rim_pct, mid_pct) to strip positional/shot-profile bias
        # from contest_logit, contest_adj, and open_pct so combined xeFG% reflects relative attention.
        def _fit_ols_3(rows_3, y_vals, weights):
            """Solve 3x3 weighted least squares for [1, rim_pct, mid_pct]."""
            A = [[0.0] * 3 for _ in range(3)]
            b = [0.0] * 3
            for x, y, w in zip(rows_3, y_vals, weights):
                for i in range(3):
                    b[i] += w * x[i] * y
                    for j in range(3):
                        A[i][j] += w * x[i] * x[j]
            # Gaussian elimination with partial pivoting
            M = [A[i][:] + [b[i]] for i in range(3)]
            for col in range(3):
                piv = max(range(col, 3), key=lambda r: abs(M[r][col]))
                M[col], M[piv] = M[piv], M[col]
                if abs(M[col][col]) < 1e-12:
                    return [0.0, 0.0, 0.0]
                for r in range(col + 1, 3):
                    fac = M[r][col] / M[col][col]
                    for c in range(col, 4):
                        M[r][c] -= fac * M[col][c]
            beta = [0.0] * 3
            for i in range(2, -1, -1):
                beta[i] = (M[i][3] - sum(M[i][j] * beta[j] for j in range(i + 1, 3))) / M[i][i]
            return beta

        fit_x, fit_w, fit_cl, fit_ca, fit_op = [], [], [], [], []
        for p in players_out:
            key = norm_name(p["name"])
            if key in def_ctx and p.get("def_fga", 0) >= 50 and p.get("rim_pct") is not None and p.get("mid_pct") is not None:
                _, _, cadj, clogit = def_ctx[key]
                fit_x.append([1.0, float(p["rim_pct"]), float(p["mid_pct"])])
                fit_w.append(float(p["def_fga"]))
                fit_cl.append(clogit)
                fit_ca.append(cadj)
                fit_op.append(float(p["open_pct"]))
        if len(fit_x) >= 20:
            beta_cl = _fit_ols_3(fit_x, fit_cl, fit_w)
            beta_ca = _fit_ols_3(fit_x, fit_ca, fit_w)
            beta_op = _fit_ols_3(fit_x, fit_op, fit_w)
        else:
            beta_cl = beta_ca = beta_op = [0.0, 0.0, 0.0]

        for p in players_out:
            key = norm_name(p["name"])
            if key not in def_ctx:
                continue
            def_sq, base_2p3p, contest_adj, contest_logit = def_ctx[key]
            if len(fit_x) >= 20 and p.get("rim_pct") is not None and p.get("mid_pct") is not None:
                xv = [1.0, float(p["rim_pct"]), float(p["mid_pct"])]
                rel_logit = contest_logit - sum(beta_cl[i] * xv[i] for i in range(3))
                rel_cadj = contest_adj - sum(beta_ca[i] * xv[i] for i in range(3))
                p["rel_contest_adj"] = round(rel_cadj, 4)
                p["rel_open_pct"] = round(float(p["open_pct"]) - sum(beta_op[i] * xv[i] for i in range(3)), 3)
            else:
                rel_logit = contest_logit
                rel_cadj = contest_adj
            if p.get("sq") is not None and p.get("efg") is not None:
                comb_logit = _logit_prob(p["sq"]) + rel_logit
                comb_sq = round(1.0 / (1.0 + math.exp(-comb_logit)), 4)
                comb_sq_lin = round(p["sq"] + rel_cadj, 4)
                p["comb_sq"] = comb_sq
                p["comb_sm"] = round(p["efg"] - comb_sq, 4)
                p["comb_sq_lin"] = comb_sq_lin
                p["comb_sm_lin"] = round(p["efg"] - comb_sq_lin, 4)
                comb_logit_raw = _logit_prob(p["sq"]) + contest_logit
                comb_sq_raw = round(1.0 / (1.0 + math.exp(-comb_logit_raw)), 4)
                p["comb_sq_raw"] = comb_sq_raw
                p["comb_sm_raw"] = round(p["efg"] - comb_sq_raw, 4)
            scp = sc_by_name.get(key)
            if scp:
                sc_comb_logit = _logit_prob(scp["sq"]) + rel_logit
                p["comb_sc_sq"] = round(1.0 / (1.0 + math.exp(-sc_comb_logit)), 4)
                p["comb_sc_sm"] = round(scp["efg"] - p["comb_sc_sq"], 4)
                sc_comb_logit_raw = _logit_prob(scp["sq"]) + contest_logit
                p["comb_sc_sq_raw"] = round(1.0 / (1.0 + math.exp(-sc_comb_logit_raw)), 4)
                p["comb_sc_sm_raw"] = round(scp["efg"] - p["comb_sc_sq_raw"], 4)

    data = {
        "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "my_team_id": my_team_id,
        "has_hashtag": len(ht_list) > 0,
        "teams_ht": teams_ht,
        "teams_act10": teams_act10,
        "teams_actual": teams_actual,
        "playoffs": {"w19": build_week(0), "w20": build_week(1), "w21": build_week(2), "w22": build_week(3)},
        "playoffs_act10": {"w19": build_week(0, True), "w20": build_week(1, True), "w21": build_week(2, True), "w22": build_week(3, True)},
        "live_week": live_week,
        "other_weeks": other_weeks,
        "stat_consistency": stat_consistency,
        "stat_consistency_2026": stat_consistency_2026,
        "cat_corr_27": cat_corr_27,
        "cat_corr_26": cat_corr_26,
        "team_corr_27": team_corr_27,
        "team_corr_26": team_corr_26,
        "nba_defense": nba_defense,
        "playoff_sched_health": playoff_sched_health,
        "sos_standings": sos_standings,
        "sos_standings_ht": sos_standings_ht,
        "vorp_repl": {"ht": round(repl_ht, 2), "p3": round(repl_p3, 2)},
        "nba_past_sched": nba_past_sched,
        "act_baseline": {
            "lg_fg": round(act_lg_fg, 4),
            "lg_ft": round(act_lg_ft, 4),
            "means": {c: round(act_means[c], 4) for c in CATS},
            "stds": {c: round(act_stds[c], 4) for c in CATS},
        },
        "players": players_out,
        "sq_updated": sq_updated,
        "proj_source": os.environ.get("HT_SOURCE", "ros"),
    }
    if not write_outputs:
        return data
    data_json = json.dumps(data)
    new_line = f"let DATA = {data_json};\n"
    with open(os.path.join(ROOT, "dashboard_data.js"), "w") as f:
        f.write(new_line)
    tw_css_path = os.path.join(ROOT, "tailwind_compiled.css")
    tw_css = ""
    if os.path.exists(tw_css_path):
        with open(tw_css_path) as f:
            tw_css = f.read().strip()

    ws_html_path = HTML_PATHS[0]
    with open(ws_html_path) as f:
        ws_html = f.read()
    for path in HTML_PATHS:
        if path != ws_html_path and not os.path.isdir(os.path.dirname(path)):
            continue  # extra copy destination doesn't exist on this machine
        if path != ws_html_path:
            # Keep the artifact copy self-contained (inlined DATA + static Tailwind CSS) for the IDE viewer
            art_html, c2 = re.subn(
                r'<script src="dashboard_data\.js"></script>',
                lambda _: f"<script>\n{new_line}</script>",
                ws_html,
                count=1,
            )
            if tw_css:
                art_html = art_html.replace(
                    '<script src="https://cdn.tailwindcss.com"></script>',
                    f"<style>\n{tw_css}\n</style>",
                    1,
                )
            if c2 == 1:
                with open(path, "w") as f:
                    f.write(art_html)
                continue
        if not os.path.exists(path):
            continue
        with open(path) as f:
            s = f.read()
        s_new, count = re.subn(r"(?:const|let) DATA = \{.*?\};\n", lambda _: new_line, s, count=1)
        if count == 1:
            with open(path, "w") as f:
                f.write(s_new)
    return data


def build_blend_variants():
    """Build a full DATA object per local BLEND (see hashtag_blend.py) into dashboard_data_blends.js.

    hashtag_analysis loads its CSV at import time, so each variant builds in a fresh
    subprocess with HT_CSV pointing at that variant's generated CSV.
    """
    from hashtag_analysis import ht_rows, norm_name
    from actuals_only import records as act_records
    from hashtag_blend import write_blend_csvs

    blends = {}
    with tempfile.TemporaryDirectory() as csv_dir:
        csv_paths = write_blend_csvs(csv_dir, ht_rows, act_records, norm_name)
        for key, csv_path in csv_paths.items():
            variant = build_one_variant(key, csv_path)
            if variant is not None:
                blends[key] = variant

    fd, tmp = tempfile.mkstemp(dir=ROOT, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(f"window.DATA_BLENDS = {json.dumps(blends)};\n")
        os.replace(tmp, os.path.join(ROOT, "dashboard_data_blends.js"))
    except BaseException:
        os.unlink(tmp)
        raise
    return list(blends)


def build_one_variant(key, csv_path):
    """Build DATA for one Hashtag CSV in a subprocess; return it, or None on failure."""
    with tempfile.TemporaryDirectory() as td:
        out_path = os.path.join(td, "data.json")
        r = subprocess.run(
            [sys.executable, os.path.abspath(__file__), "--variant-out", out_path],
            cwd=ROOT,
            env={**os.environ, "HT_CSV": csv_path, "HT_SOURCE": key},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        if r.returncode != 0:
            tail = (r.stderr.strip().splitlines() or ["unknown error"])[-1]
            print(f"Warning: {key} build failed ({tail}); skipping it")
            return None
        with open(out_path) as f:
            return json.load(f)


if __name__ == "__main__":
    if "--variant-out" in sys.argv:
        out_path = sys.argv[sys.argv.index("--variant-out") + 1]
        with open(out_path, "w") as f:
            json.dump(build_and_inject(write_outputs=False), f)
        sys.exit(0)
    if "--fetch" in sys.argv:
        subprocess.run([sys.executable, os.path.join(ROOT, "fetch_league.py")], check=True)
        try:
            subprocess.run([sys.executable, os.path.join(ROOT, "fetch_schedule.py")], check=True)
        except Exception as e:
            print(f"Warning: schedule refresh failed, using cached nba_schedule.json ({e})")
        try:
            fetch_espn_injuries()
        except Exception as e:
            print(f"Warning: injuries refresh failed, using cached espn_injuries.json ({e})")
    d = build_and_inject()
    built = build_blend_variants()
    print(f"Refreshed DATA ({len(d['players'])} players) at {d['updated_at']}; blends: {', '.join(built) or 'none'}")
