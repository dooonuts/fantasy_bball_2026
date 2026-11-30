import json
import re
from hashtag_analysis import ht_list, norm_name
from actuals_only import records as act_records

PATHS = [
    "/Users/danielwu/.gemini/antigravity/brain/fa5c914b-d147-4220-a56a-ef5a5e98c1d9/fantasy_dashboard.html",
    "/Users/danielwu/Documents/School/lab/fantasy_bball/fantasy_dashboard.html",
]

ht_by_norm = {norm_name(p["name"]): p for p in ht_list}
act_by_norm = {norm_name(r["name"]): r for r in act_records}
# Handle known ESPN vs Hashtag alias
if "nic claxton" in act_by_norm and "nicolas claxton" in ht_by_norm:
    act_by_norm["nicolas claxton"] = act_by_norm["nic claxton"]

def pack_act(line, gp):
    if not line or gp <= 0:
        return None
    return [
        int(gp),
        round(line["MIN"], 1),
        round(line["FG%"], 3),
        round(line["FT%"], 3),
        round(line["3PM"], 1),
        round(line["PTS"], 1),
        round(line["REB"], 1),
        round(line["AST"], 1),
        round(line["STL"], 1),
        round(line["BLK"], 1),
        round(line["TO"], 1),
    ]

# Read current DATA from workspace HTML
with open(PATHS[1]) as f:
    html = f.read()
m = re.search(r"const DATA = (\{.*?\});\n", html)
assert m, "Could not find const DATA"
data = json.loads(m.group(1))

for p in data["players"]:
    n = norm_name(p["name"])
    hp = ht_by_norm.get(n)
    ar = act_by_norm.get(n)
    p["ht_s"] = [
        round(hp["mpg"], 1),
        round(hp["FG%"], 3),
        round(hp["FT%"], 3),
        round(hp["3PM"], 1),
        round(hp["PTS"], 1),
        round(hp["REB"], 1),
        round(hp["AST"], 1),
        round(hp["STL"], 1),
        round(hp["BLK"], 1),
        round(hp["TO"], 1),
    ] if hp else None
    if ar:
        p["act_s"] = pack_act(ar["act"], ar["gp"])
        p["l7_s"] = pack_act(ar["l7"], ar["l7_gp"]) if ar["l7_gp"] >= 1 else None
        has_l7 = ar["l7"] and ar["l7_gp"] >= 1 and ar["l7"]["MIN"] >= 8
        p["usg_l7"] = round(ar["l7"]["USG_p36"], 1) if has_l7 else None
        p["usg_d"] = round(ar["l7"]["USG_p36"] - ar["act"]["USG_p36"], 1) if (has_l7 and ar["act"]["MIN"] >= 8) else None
        p["min_d"] = round(ar["l7"]["MIN"] - ar["act"]["MIN"], 1) if has_l7 else None
        p["perf_d"] = round(ar["z_l7"] - ar["z_act"], 2) if (has_l7 and ar["z_l7"] is not None and ar["z_act"] is not None) else None
    else:
        p["act_s"] = None
        p["l7_s"] = None
        p["usg_l7"] = None
        p["usg_d"] = None
        p["min_d"] = None
        p["perf_d"] = None

new_data_str = "const DATA = " + json.dumps(data) + ";\n"
print("Updated players count:", len(data["players"]), "DATA bytes:", len(new_data_str))

for path in PATHS:
    with open(path) as f:
        s = f.read()
    s_new, count = re.subn(r"const DATA = \{.*?\};\n", lambda _: new_data_str, s, count=1)
    assert count == 1, f"Failed to replace DATA in {path}"
    with open(path, "w") as f:
        f.write(s_new)
print("Successfully enriched DATA.players in both HTML files!")

