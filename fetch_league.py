import argparse
import getpass
import json
import os
import requests


def load_dotenv(path=".env"):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()

LEAGUE_ID = int(os.environ.get("ESPN_LEAGUE_ID", "0"))
SEASON_ID = int(os.environ.get("ESPN_SEASON_ID", "2027"))
ESPN_S2 = os.environ.get("ESPN_S2", "")
ESPN_SWID = os.environ.get("ESPN_SWID", "")

BASE_URL = f"https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/{SEASON_ID}/segments/0/leagues/{LEAGUE_ID}"


def build_cookies(s2, swid):
    return {k: v for k, v in (("espn_s2", s2), ("SWID", swid)) if v}


def print_browser_snippet():
    if not LEAGUE_ID:
        raise RuntimeError("ESPN_LEAGUE_ID must be set in .env or environment variables.")
    views = "view=mTeam&view=mRoster&view=mMatchup&view=mMatchupScore&view=mSettings&view=mStandings"
    flt = json.dumps({"players": {"limit": 500, "sortPercOwned": {"sortAsc": False, "sortPriority": 1}}})
    print(f"""// Run in DevTools Console on https://fantasy.espn.com (uses your active browser session, saves nothing to .env):
(async () => {{
  const dl = (name, obj) => {{
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(obj, null, 2)], {{ type: 'application/json' }}));
    a.download = name; a.click();
  }};
  const league = await fetch('{BASE_URL}?{views}', {{ credentials: 'include' }}).then(r => r.json());
  dl('league_data.json', league);
  const players = await fetch('{BASE_URL}?view=kona_player_info', {{
    credentials: 'include',
    headers: {{ 'x-fantasy-filter': {json.dumps(flt)} }}
  }}).then(r => r.json());
  dl('players_data.json', players);
}})();""")


def main():
    parser = argparse.ArgumentParser(description="Fetch ESPN Fantasy Basketball league and player data.")
    parser.add_argument("--browser-snippet", action="store_true", help="Print a DevTools snippet to pull via active browser session without saving cookies.")
    args = parser.parse_args()
    if args.browser_snippet:
        print_browser_snippet()
        return

    if not LEAGUE_ID:
        raise RuntimeError("ESPN_LEAGUE_ID must be set in .env or environment variables.")
    params = [
        ("view", "mTeam"),
        ("view", "mRoster"),
        ("view", "mMatchup"),
        ("view", "mMatchupScore"),
        ("view", "mSettings"),
        ("view", "mStandings"),
    ]
    s2, swid = ESPN_S2, ESPN_SWID
    cookies = build_cookies(s2, swid)
    r = requests.get(BASE_URL, params=params, cookies=cookies, timeout=30)
    if r.status_code in (401, 403) and not s2:
        print("Private league detected — enter cookies in memory (not saved to .env):")
        s2 = getpass.getpass("espn_s2: ").strip()
        swid = input("SWID (optional, press Enter to skip): ").strip()
        cookies = build_cookies(s2, swid)
        r = requests.get(BASE_URL, params=params, cookies=cookies, timeout=30)
    print("League status:", r.status_code)
    r.raise_for_status()
    league_data = r.json()
    with open("league_data.json", "w") as f:
        json.dump(league_data, f, indent=2)
    print(f"Saved league_data.json ({len(league_data.get('teams', []))} teams)")

    # Fetch top 500 players (rostered + free agents) with stats
    filters = {
        "players": {
            "limit": 500,
            "sortPercOwned": {"sortAsc": False, "sortPriority": 1},
        }
    }
    headers = {"x-fantasy-filter": json.dumps(filters)}
    r_players = requests.get(
        BASE_URL,
        params=[("view", "kona_player_info")],
        cookies=cookies,
        headers=headers,
        timeout=30,
    )
    print("Players status:", r_players.status_code)
    r_players.raise_for_status()
    players_data = r_players.json()
    with open("players_data.json", "w") as f:
        json.dump(players_data, f, indent=2)
    print(f"Saved players_data.json ({len(players_data.get('players', []))} players)")


if __name__ == "__main__":
    main()

