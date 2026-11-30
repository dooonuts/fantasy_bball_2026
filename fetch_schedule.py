from collections import Counter
import datetime
import json
import os
import requests

try:
    from zoneinfo import ZoneInfo
    ET_TZ = ZoneInfo("America/New_York")
except Exception:
    ET_TZ = datetime.timezone(datetime.timedelta(hours=-5))

URL = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/2027?view=proTeamSchedules_wl"
ESPN_TO_STD = {"PHX": "PHO", "UTAH": "UTA", "WSH": "WAS"}
ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = os.path.join(ROOT, "nba_schedule.json")


def to_std_abbrev(espn_ab):
    ab = (espn_ab or "").upper().strip()
    return ESPN_TO_STD.get(ab, ab)


def main():
    r = requests.get(URL, timeout=30)
    print("Schedule fetch status:", r.status_code)
    r.raise_for_status()
    data = r.json()

    raw_teams = data.get("settings", {}).get("proTeams", [])
    nba_teams = [t for t in raw_teams if t.get("id", 0) != 0]
    id_to_std = {int(t["id"]): to_std_abbrev(t.get("abbrev", "")) for t in nba_teams}

    pro_teams = {}
    observed_sp_dates = {}
    anchor_votes = Counter()
    max_sp = 0

    for t in nba_teams:
        tid = int(t["id"])
        espn_ab = (t.get("abbrev") or "").upper().strip()
        std_ab = id_to_std[tid]
        full_name = f"{t.get('location', '')} {t.get('name', '')}".strip()
        games_map = {}

        for sp_str, glist in (t.get("proGamesByScoringPeriod") or {}).items():
            if not glist:
                continue
            sp = int(sp_str)
            if sp > max_sp:
                max_sp = sp
            g = glist[0]
            home_tid = int(g["homeProTeamId"])
            away_tid = int(g["awayProTeamId"])
            is_home = (home_tid == tid)
            opp_id = away_tid if is_home else home_tid
            games_map[str(sp)] = {
                "opp_id": opp_id,
                "opp": id_to_std.get(opp_id, "NBA"),
                "home": is_home,
            }
            if g.get("date"):
                dt_et = datetime.datetime.fromtimestamp(g["date"] / 1000.0, tz=ET_TZ).date()
                observed_sp_dates.setdefault(sp, dt_et)
                anchor_votes[dt_et - datetime.timedelta(days=sp)] += 1

        pro_teams[str(tid)] = {
            "abbrev": std_ab,
            "espn_abbrev": espn_ab,
            "name": full_name,
            "games": games_map,
        }

    assert len(pro_teams) == 30, f"Expected 30 NBA teams, got {len(pro_teams)}"

    if not anchor_votes:
        raise RuntimeError("No NBA game dates found in proTeamSchedules_wl response")

    base_date, _ = anchor_votes.most_common(1)[0]
    mismatches = [
        (sp, dt.isoformat(), (base_date + datetime.timedelta(days=sp)).isoformat())
        for sp, dt in sorted(observed_sp_dates.items())
        if dt != base_date + datetime.timedelta(days=sp)
    ]
    if mismatches:
        print(f"Warning: {len(mismatches)} sp->date deviations detected (sample: {mismatches[:3]})")

    end_sp = max(max_sp, 175)
    sp_dates = {
        str(sp): (base_date + datetime.timedelta(days=sp)).isoformat()
        for sp in range(1, end_sp + 1)
    }

    payload = {
        "season_id": 2027,
        "fetched_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "pro_teams": pro_teams,
        "sp_dates": sp_dates,
    }
    with open(OUT_PATH, "w") as f:
        json.dump(payload, f, separators=(",", ":"))

    counts = [len(v["games"]) for v in pro_teams.values()]
    print(
        f"Saved {OUT_PATH}: {len(pro_teams)} teams, "
        f"{min(counts)}-{max(counts)} games/team, "
        f"sp 1..{end_sp} ({sp_dates['1']} to {sp_dates[str(end_sp)]})"
    )


if __name__ == "__main__":
    main()
