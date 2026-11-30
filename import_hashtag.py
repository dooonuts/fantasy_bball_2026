import csv
import re
import sys

COLS = [
    "rank", "name", "pos", "nba", "gp", "mpg",
    "fg", "fga", "ft", "fta", "tpm", "pts",
    "reb", "ast", "stl", "blk", "to", "total",
]
PCT_RE = re.compile(r"^([0-9.]+)\(([0-9.]+)/([0-9.]+)\)$")
LINK_RE = re.compile(r"^\[([^\]]+)\]\([^)]+\)$")


def parse_hashtag_text(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    # Skip header tokens
    start = 0
    for i, l in enumerate(lines):
        if l.isdigit():
            start = i
            break
    rows = []
    i = start
    while i + 15 < len(lines):
        if not lines[i].isdigit():
            i += 1
            continue
        blk = lines[i : i + 16]
        rank = int(blk[0])
        m_name = LINK_RE.match(blk[1])
        name = m_name.group(1).strip() if m_name else blk[1].strip()
        pos = blk[2]
        nba = blk[3]
        gp = int(blk[4])
        mpg = float(blk[5])
        m_fg = PCT_RE.match(blk[6])
        m_ft = PCT_RE.match(blk[7])
        if not (m_fg and m_ft):
            i += 1
            continue
        fg, fga = float(m_fg.group(1)), float(m_fg.group(3))
        ft, fta = float(m_ft.group(1)), float(m_ft.group(3))
        tpm, pts, reb, ast, stl, blk_v, to, total = [float(x) for x in blk[8:16]]
        rows.append([
            rank, name, pos, nba, gp, mpg,
            fg, fga, ft, fta, tpm, pts,
            reb, ast, stl, blk_v, to, total,
        ])
        i += 16
    return rows


if __name__ == "__main__":
    raw = sys.stdin.read() if len(sys.argv) < 2 else open(sys.argv[1]).read()
    rows = parse_hashtag_text(raw)
    if not rows:
        print("Error: no Hashtag rows parsed.", file=sys.stderr)
        sys.exit(1)
    out_path = "hashtag_top300.csv"
    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        w.writerows(rows)
    print(f"Wrote {len(rows)} players to {out_path}")
