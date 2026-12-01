"""Build Hashtag-style BLEND projections locally from Hashtag ROS + ESPN recent averages.

A BLEND line is 50% Hashtag rest-of-season projection + 50% the player's ESPN average over
the recent window (last 7 or 15 days). Players with no games in the window keep their ROS line.

The blended total reproduces how Hashtag scores its own BLEND7 / BLEND14 tables, which was
reverse-engineered from their published numbers:
  * every category is scored against the blended player pool (mean / spread of all lines), and
  * turnovers are scored as 0 for every player (Hashtag's blends ignore turnovers; with the
    x1 turnover weight this adds the same flat bonus to everyone and removes TO from rankings).
Each player's small games-played adjustment is carried over from Hashtag's ROS total.
Against Hashtag's BLEND7 this matches the top 50 exactly and is within ~0.4 per player.
"""
import csv
import math
import os

from import_hashtag import COLS

WINDOWS = {
    # key: (ESPN split in actuals_only.records, games-played field)
    "blend7": ("l7", "l7_gp"),
    "blend15": ("l15", "l15_gp"),
}
CATS = ["pts", "reb", "ast", "stl", "blk", "tpm", "to", "fg", "ft"]
ESPN_FIELDS = {
    "pts": "PTS", "reb": "REB", "ast": "AST", "tpm": "3PM", "stl": "STL",
    "blk": "BLK", "to": "TO", "mpg": "MIN", "fga": "FGA", "fta": "FTA",
}


def _scorer(pool):
    """Z-score sum over CATS against `pool` (same method as hashtag_analysis / actuals_only)."""
    lg_fg = sum(r["fg"] * r["fga"] for r in pool) / max(1e-9, sum(r["fga"] for r in pool))
    lg_ft = sum(r["ft"] * r["fta"] for r in pool) / max(1e-9, sum(r["fta"] for r in pool))

    def val(r, c):
        if c == "fg":
            return (r["fg"] - lg_fg) * r["fga"]
        if c == "ft":
            return (r["ft"] - lg_ft) * r["fta"]
        return r[c]

    stats = {}
    for c in CATS:
        vals = [val(r, c) for r in pool]
        m = sum(vals) / len(vals)
        stats[c] = (m, math.sqrt(sum((x - m) ** 2 for x in vals) / len(vals)) or 1.0)

    def zsum(r):
        return sum((-1 if c == "to" else 1) * (val(r, c) - stats[c][0]) / stats[c][1] for c in CATS)

    return zsum


def _blend_line(ros, recent):
    line = dict(ros)
    if not recent:
        return line
    for c, e in ESPN_FIELDS.items():
        line[c] = 0.5 * ros[c] + 0.5 * recent[e]
    fgm = 0.5 * ros["fg"] * ros["fga"] + 0.5 * recent["FGM"]
    ftm = 0.5 * ros["ft"] * ros["fta"] + 0.5 * recent["FTM"]
    line["fg"] = fgm / line["fga"] if line["fga"] else 0.0
    line["ft"] = ftm / line["fta"] if line["fta"] else 0.0
    return line


def build_blend_rows(ros_rows, act_records, norm_name, key):
    """Return CSV rows (COLS order, ranked by total) for one blend window."""
    split, gp_field = WINDOWS[key]
    recent_by_name = {
        norm_name(r["name"]): r[split]
        for r in act_records
        if r.get(split) and (r.get(gp_field) or 0) >= 1
    }
    ros = [{k: (v if k in ("name", "pos", "nba") else float(v)) for k, v in r.items()} for r in ros_rows]
    lines = [_blend_line(r, recent_by_name.get(norm_name(r["name"]))) for r in ros]

    z_ros = _scorer(ros)
    z_blend = _scorer(lines)
    for r, line in zip(ros, lines):
        line["total"] = r["total"] - z_ros(r) + z_blend(dict(line, to=0.0))

    lines.sort(key=lambda x: x["total"], reverse=True)
    out = []
    for i, ln in enumerate(lines, 1):
        out.append([
            i, ln["name"], ln["pos"], ln["nba"], int(ln["gp"]), round(ln["mpg"], 1),
            round(ln["fg"], 3), round(ln["fga"], 2), round(ln["ft"], 3), round(ln["fta"], 2),
            round(ln["tpm"], 2), round(ln["pts"], 2), round(ln["reb"], 2), round(ln["ast"], 2),
            round(ln["stl"], 2), round(ln["blk"], 2), round(ln["to"], 2), round(ln["total"], 2),
        ])
    return out


def write_blend_csvs(out_dir, ros_rows, act_records, norm_name):
    """Write one CSV per blend window into out_dir; return {key: path}."""
    paths = {}
    if not ros_rows:
        return paths
    for key in WINDOWS:
        path = os.path.join(out_dir, f"hashtag_{key}.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(COLS)
            w.writerows(build_blend_rows(ros_rows, act_records, norm_name, key))
        paths[key] = path
    return paths
