import json
from collections import defaultdict
from hashtag_analysis import ht_list, team_rows
from actuals_only import records as act_records

with open("league_data.json") as f:
    league = json.load(f)

def stats_5num(vals):
    s = sorted(vals)
    n = len(s)
    def q(p):
        idx = p * (n - 1)
        lo = int(idx)
        hi = min(lo + 1, n - 1)
        frac = idx - lo
        return round(s[lo] * (1 - frac) + s[hi] * frac, 2)
    return {"min": round(s[0], 2), "q1": q(0.25), "med": q(0.5), "q3": q(0.75), "max": round(s[-1], 2)}

# 1. Hashtag Top 10 (Incl. IR)
box_ht = []
for r in team_rows:
    vals = [p["ht_total"] for p in r["top10"]]
    pts = [{"n": p["name"], "z": round(p["ht_total"], 2)} for p in r["top10"]]
    box_ht.append({"id": r["id"], "abbrev": r["abbrev"], "name": r["name"], **stats_5num(vals), "pts": pts})

# 2. Actual Top 10 (Incl. IR) & 3. Actual Active
by_team = defaultdict(list)
for r in act_records:
    if r["team_id"] > 0:
        by_team[r["team_id"]].append(r)

def build_act_box(incl_ir):
    out = []
    for t in league["teams"]:
        tid = t["id"]
        cands = [r for r in by_team[tid] if r["gp"] >= (3 if incl_ir else 1) and (incl_ir or r["slot_id"] != 13)]
        cands.sort(key=lambda x: x["z_act"], reverse=True)
        top = cands[:10]
        vals = [r["z_act"] for r in top]
        pts = [{"n": r["name"], "z": round(r["z_act"], 2)} for r in top]
        out.append({"id": tid, "abbrev": t["abbrev"], "name": t["name"], **stats_5num(vals), "pts": pts})
    out.sort(key=lambda x: x["med"], reverse=True)
    return out

box_data = {"ht": box_ht, "act10": build_act_box(True), "actual": build_act_box(False)}
box_json = json.dumps(box_data)
print("box_data bytes:", len(box_json))

# Inject into both dashboard HTML files
box_ui = '''
        <div class="flex items-center gap-1.5 text-xs bg-[var(--card)] border border-[var(--border)] rounded-lg p-1">
          <button onclick="setTeamView('table')" id="tv-table" class="px-2.5 py-1 rounded font-medium">Heatmap Table</button>
          <button onclick="setTeamView('box')" id="tv-box" class="px-2.5 py-1 rounded font-medium">Box &amp; Whisker</button>
        </div>'''

box_panel = '''
      <div id="teams-box-panel" class="hidden bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-2">
        <div class="flex items-center justify-between">
          <h2 class="text-sm font-semibold">Team Roster Z-Score Distribution (Top 10 Players — Min / Q1 / Median / Q3 / Max)</h2>
          <span class="text-xs text-[var(--muted-foreground)]">Hover any team or dot</span>
        </div>
        <canvas id="box-canvas" class="w-full" style="height:430px"></canvas>
        <div id="box-tip" class="text-xs min-h-[20px] text-[var(--muted-foreground)] font-mono"></div>
      </div>'''

box_js = '''
let teamView = "table";
let boxHits = [];
function setTeamView(v) {
  teamView = v;
  ["table", "box"].forEach(k => {
    const b = document.getElementById("tv-" + k);
    b.className = k === v
      ? "px-2.5 py-1 rounded font-semibold bg-[var(--primary)] text-[var(--primary-foreground)]"
      : "px-2.5 py-1 rounded font-medium text-[var(--muted-foreground)]";
  });
  document.getElementById("teams-table-wrap").classList.toggle("hidden", v !== "table");
  document.getElementById("teams-box-panel").classList.toggle("hidden", v !== "box");
  if (v === "box") drawBoxPlot();
}
function drawBoxPlot() {
  const canvas = document.getElementById("box-canvas");
  if (!canvas) return;
  const dpr = window.devicePixelRatio || 1, rect = canvas.getBoundingClientRect();
  canvas.width = rect.width * dpr; canvas.height = rect.height * dpr;
  const ctx = canvas.getContext("2d"); ctx.scale(dpr, dpr);
  const w = rect.width, h = rect.height, pad = { l: 44, r: 16, t: 16, b: 42 };
  const cs = getComputedStyle(document.documentElement);
  const fg = cs.getPropertyValue("--foreground").trim() || "#ccc";
  const muted = cs.getPropertyValue("--muted-foreground").trim() || "#888";
  const border = cs.getPropertyValue("--border").trim() || "#444";
  const c1 = cs.getPropertyValue("--chart-1").trim() || "#3b82f6";
  const c2 = cs.getPropertyValue("--chart-2").trim() || "#10b981";

  const order = (teamMode === "ht" ? DATA.teams_ht : (teamMode === "act10" ? DATA.teams_act10 : DATA.teams_actual)).map(t => t.id);
  const byId = Object.fromEntries(DATA.box[teamMode].map(b => [b.id, b]));
  const items = order.map(id => byId[id]).filter(Boolean);

  ctx.clearRect(0, 0, w, h);
  const minZ = -6, maxZ = 16;
  const yMap = z => h - pad.b - ((Math.max(minZ, Math.min(maxZ, z)) - minZ) / (maxZ - minZ)) * (h - pad.t - pad.b);
  ctx.strokeStyle = border; ctx.lineWidth = 1;
  [-4, 0, 4, 8, 12, 16].forEach(v => {
    const y = yMap(v);
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(w - pad.r, y); ctx.stroke();
    ctx.fillStyle = muted; ctx.font = "11px sans-serif";
    ctx.fillText((v >= 0 ? "+" : "") + v, 6, y + 4);
  });

  const colW = (w - pad.l - pad.r) / items.length;
  const bw = Math.min(22, colW * 0.56);
  boxHits = [];
  items.forEach((b, i) => {
    const cx = pad.l + (i + 0.5) * colW;
    const isDDT = b.id === 20;
    const col = isDDT ? c2 : c1;
    // Whisker
    ctx.strokeStyle = col; ctx.lineWidth = isDDT ? 2 : 1.5;
    ctx.beginPath(); ctx.moveTo(cx, yMap(b.min)); ctx.lineTo(cx, yMap(b.max)); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(cx - bw/3, yMap(b.min)); ctx.lineTo(cx + bw/3, yMap(b.min)); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(cx - bw/3, yMap(b.max)); ctx.lineTo(cx + bw/3, yMap(b.max)); ctx.stroke();
    // Box
    const yQ3 = yMap(b.q3), yQ1 = yMap(b.q1), yMed = yMap(b.med);
    ctx.fillStyle = col; ctx.globalAlpha = isDDT ? 0.38 : 0.22;
    ctx.fillRect(cx - bw/2, yQ3, bw, Math.max(2, yQ1 - yQ3));
    ctx.globalAlpha = 1;
    ctx.strokeRect(cx - bw/2, yQ3, bw, Math.max(2, yQ1 - yQ3));
    // Median
    ctx.strokeStyle = isDDT ? "#fff" : fg; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(cx - bw/2, yMed); ctx.lineTo(cx + bw/2, yMed); ctx.stroke();
    // Label
    ctx.fillStyle = isDDT ? c2 : muted;
    ctx.font = (isDDT ? "bold " : "") + "10px sans-serif";
    ctx.save(); ctx.translate(cx, h - pad.b + 10); ctx.rotate(-0.55);
    ctx.textAlign = "right"; ctx.fillText(b.abbrev, 0, 4); ctx.restore();
    boxHits.push({ cx, b });
  });
}
document.getElementById("box-canvas").addEventListener("mousemove", e => {
  const rect = e.target.getBoundingClientRect(), mx = e.clientX - rect.left;
  let best = null, bd = 1e9;
  for (const h of boxHits) { const d = Math.abs(h.cx - mx); if (d < bd) { bd = d; best = h.b; } }
  document.getElementById("box-tip").textContent = best
    ? `${best.abbrev} (${best.name}) | Min=${fmtZ(best.min)} | Q1=${fmtZ(best.q1)} | Median=${fmtZ(best.med)} | Q3=${fmtZ(best.q3)} | Max=${fmtZ(best.max)}`
    : "";
});
'''

for path in [
    '/Users/danielwu/.gemini/antigravity/brain/fa5c914b-d147-4220-a56a-ef5a5e98c1d9/fantasy_dashboard.html',
    '/Users/danielwu/Documents/School/lab/fantasy_bball/fantasy_dashboard.html',
]:
    with open(path) as f:
        html = f.read()
    html = html.replace(
        '<div class="flex items-center gap-3 text-xs text-[var(--muted-foreground)]">',
        box_ui + '\n        <div class="flex items-center gap-3 text-xs text-[var(--muted-foreground)]">',
        1
    )
    html = html.replace(
        '<div class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-x-auto">',
        '<div id="teams-table-wrap" class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-x-auto">',
        1
    )
    html = html.replace(
        '<!-- TAB 2: PLAYOFFS -->',
        box_panel + '\n    <!-- TAB 2: PLAYOFFS -->',
        1
    )
    html = html.replace('"teams_ht":', '"box": ' + box_json + ', "teams_ht":', 1)
    html = html.replace('renderTeams();\n}', 'renderTeams();\n  if (teamView === "box") drawBoxPlot();\n}')
    html = html.replace('setTab("teams");', box_js + '\nsetTab("teams"); setTeamView("table");')
    html = html.replace('window.addEventListener("resize", () => { if (currentTab === "players") drawScatter(); });',
                        'window.addEventListener("resize", () => { if (currentTab === "players") drawScatter(); if (currentTab === "teams" && teamView === "box") drawBoxPlot(); });')
    with open(path, 'w') as f:
        f.write(html)
print("Successfully added Box & Whisker visualization to both HTML files!")

