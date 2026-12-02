# Fantasy G League — 20-Team 9-CAT Analytics & Dashboard

Interactive, self-contained fantasy basketball analytics dashboard and data pipeline for an ESPN 20-team 9-category H2H league (`PTS, REB, AST, STL, BLK, 3PM, FG%, FT%, TO`).

---

## Agent / Model Quickstart

If you are an agent or developer picking up this repository:

### 1. Rebuild the Dashboard from Cached Data (Offline / Safe)
```bash
python3 refresh_dashboard.py
```
This reads the cached ESPN, Hashtag Basketball, NBA schedule, and NBA team defense files, recomputes all metrics and Monte Carlo simulations, writes `dashboard_data.js`, and injects `DATA` + `tailwind_compiled.css` into `fantasy_dashboard.html`.

### 2. Verify JavaScript Syntax
```bash
python3 -c '
import re, subprocess, tempfile
html = open("fantasy_dashboard.html").read()
scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
    f.write("\n".join(scripts))
    p = f.name
subprocess.run(["node", "--check", p], check=True)
print("node --check PASSED")
'
```

### 3. Serve Locally (Live Refresh + Player Game Log Proxy)
```bash
python3 serve_dashboard.py
```
Opens a local HTTP server serving `fantasy_dashboard.html` and supporting live data refresh / ESPN game log endpoints. (You can also open `fantasy_dashboard.html` directly in a browser since `DATA` and `tailwind_compiled.css` are inlined.)

### 4. Fetch Fresh ESPN League Data (Requires Auth Cookie)
```bash
cp .env.example .env
# Fill in ESPN_LEAGUE_ID, ESPN_S2, and ESPN_SWID inside .env (gitignored)
python3 fetch_league.py
python3 fetch_schedule.py
python3 refresh_dashboard.py
```
> **Security Note:** `.env` is listed in `.gitignore`. Never commit `ESPN_S2`, `ESPN_SWID`, or `.env` to version control.

### 5. Optional: Upload / Import Hashtag Basketball Projections
`hashtag_top300.csv` is gitignored and not included in the repository. Without it, the dashboard still runs using ESPN actuals and ESPN projections (and displays a reminder banner). To add Hashtag Basketball Top-300 projections (`TO=1`):
```bash
# Copy the Top-300 table on Hashtag Basketball, then:
pbpaste | python3 import_hashtag.py
# Or from a saved text file:
python3 import_hashtag.py path/to/hashtag_paste.txt
# Rebuild the dashboard:
python3 refresh_dashboard.py
```

#### Blend 7 / Blend 15 projections
When `hashtag_top300.csv` is present, `refresh_dashboard.py` also builds two blended projection sets (`hashtag_blend.py`): 50% Hashtag rest-of-season projection + 50% the player's ESPN average over the last 7 or 15 days. Totals are scored the way Hashtag scores its own BLEND rankings (against the blended player pool, with turnovers not counted), so the order closely matches Hashtag's BLEND7 / BLEND14. The full datasets go to `dashboard_data_blends.js`, and the header's **Hashtag** picker switches every Hashtag-based view between Rest of Season, Blend 7 and Blend 15.

---

## Core Components

### Pipeline Scripts
- **`refresh_dashboard.py`** — Main ETL and analytics engine. Computes:
  - Team power rankings (`teams_ht`, `teams_act10`, `teams_actual`) and 9-cat All-Play records.
  - 4-round playoff projections (`W19` Top-6 Bye / Play-In, `W20` QF, `W21` SF, `W22` Finals) and **Playoff Schedule Health** (`tot_g`, `usable_g` under 9-starter daily cap, `overflow_g`, `light_slots`).
  - **Remaining Strength of Schedule (`sos_standings` & `sos_standings_ht`)**: 3,000 Monte Carlo simulations over `W7–W18` using exact 9-cat H2H win probabilities (`mprob_r`), outputting generic Opponent All-Play % (`rem_sos`), build-specific Matchup SoS (`rem_sos_matchup`), Expected Final Wins, Top-6 Bye %, and Top-10 Playoff %.
  - **20-Team VORP & Availability-Adjusted Value**: Waiver replacement baseline (avg of top-5 healthy Free Agents) producing `vorp_ht`, `vorp_p3`, `dur` (2-season weighted durability %), and `avail_z`.
  - **NBA Team Defense, Pace & Turnover Pressure (`nba_defense`)**: Pace-adjusted `DRtg`, `ORtg`, `STL/gm`, `BLK/gm`, and `Pace Idx` ranks from `nba_team_defense.json`.
  - Injects `DATA` and `tailwind_compiled.css` into `fantasy_dashboard.html`.
- **`fetch_league.py`** — Pulls `mTeam`, `mRoster`, `mMatchup`, `mMatchupScore`, `mSettings`, `mStandings`, and `kona_player_info` from ESPN Fantasy API into `league_data.json` and `players_data.json` (reads `ESPN_S2` from environment).
- **`fetch_schedule.py`** — Fetches the NBA regular-season pro schedule into `nba_schedule.json`.
- **`hashtag_blend.py`** — Builds Blend 7 / Blend 15 projections from `hashtag_top300.csv` + ESPN last-7 / last-15 averages (used by `refresh_dashboard.py`).
- **`import_hashtag.py`** — Optional: generates `hashtag_top300.csv` locally only when you upload/paste Hashtag Basketball projections (not stored in Git).
- **`serve_dashboard.py`** — Local HTTP server for interactive dashboard use and refresh triggers.

### Dashboard (`fantasy_dashboard.html`)
- **Team Rankings**: 20-team heatmap table & Box-and-Whisker distribution plots across Hashtag Top-N, Actual Top-N, and Full Active Roster, with a dynamic **`Top: − 10 +`** (`8–13`) stepper.
- **Playoffs (W19–W22)**: Weekly playoff All-Play & game-count projections.
- **Live Week**: Live cumulative H2H scoreboard + remaining daily schedule grid, per-day 9-starter cap tracking, Free Agent stream simulator, and opponent defense tags (`TO↑`, `BLK↑`, `Leak`, `Lock`).
- **H2H Matchup**: Direct 9-cat matchup simulator and category win-probability breakdown.
- **Player Rankings**: Searchable/filterable player database with Hashtag & Actual Z-scores, Punt-3 values, and usage/role surge indicators.
- **Team Intel & Luck**:
  - *Stat Reliability*: Category CV / SD stability across completed weeks.
  - *Waiver Opportunities*: Streaming & role-surge targets.
  - *Luck & Upsets*: Expected vs. actual W-L across completed weeks.
  - *Past Matchup Matrix*: Week-by-week H2H probabilities & opponent isolation.
  - *All-Play Standings*: Cumulative actual H2H record vs. all 19 opponents each week.
  - *Advanced Metrics*: Remaining SoS & Playoff/Bye Odds (Actuals/Hashtag toggle), Playoff Schedule Health (`W20–W22`), 20-Team VORP & Availability Value, and NBA Team Defense (`DRtg`/`ORtg`/`STL`/`BLK`/`Pace`).
- **Player Modal**: ESPN game logs (`L7`, `L14`, `26–27`, `25–26`) with DNP tracking, per-game Z-scores, Consistency / Boom-Bust metrics (`Floor %`, `Boom %`, `Dud %`, `Game SD`), and opponent defense badges.

### Cached Data & Styling
- `league_data.json`, `players_data.json`, `espn_2026_history.json`, `espn_injuries.json` — Cached ESPN league, player, and injury data.
- `nba_schedule.json`, `nba_team_defense.json` — NBA pro schedule and team defense/pace stats.
- `hashtag_top300.csv`, `ages.json` — Hashtag projections and player ages.
- `tailwind_compiled.css` — Precompiled Tailwind CSS inlined into `fantasy_dashboard.html` so it renders offline with zero external dependencies.
