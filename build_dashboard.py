"""
build_dashboard.py
Reads all optimizer output JSON and writes a self-contained HTML dashboard.
"""
import json, os, math

BASE = os.path.join(os.path.dirname(__file__), "data")

def load(f):
    with open(os.path.join(BASE, f)) as fp:
        return json.load(fp)

ports       = load("ports.json")
orders      = load("cargo_orders.json")
assignments = load("ocean_assignments.json")
unassigned  = load("unassigned_orders.json")
services    = load("liner_services.json")
util        = load("service_utilisation.json")
truck_routes= load("truck_routes.json")
inland      = load("inland_locations.json")
vessels     = load("vessels.json")

# ── KPI calculations ──────────────────────────────────────────────────────────
total_rev    = sum(a["revenue_usd"] for a in assignments)
total_cost   = sum(a["cost_usd"]    for a in assignments)
gross_margin = total_rev - total_cost
margin_pct   = gross_margin / total_rev * 100 if total_rev else 0
assign_rate  = len(assignments) / len(orders) * 100
on_time_pct  = sum(1 for a in assignments if a["on_time"]) / max(len(assignments),1) * 100
direct_pct   = sum(1 for a in assignments if a["routing_type"]=="direct") / max(len(assignments),1) * 100
total_teu    = sum(a["teu"] for a in assignments)
avg_transit  = sum(a["transit_days"] for a in assignments) / max(len(assignments),1)
truck_km     = sum(r["total_km"]  for r in truck_routes)
truck_cost   = sum(r["cost_usd"]  for r in truck_routes)
truck_stops  = sum(r["n_stops"]   for r in truck_routes)

# ── Port coordinate data ──────────────────────────────────────────────────────
port_js = json.dumps({k: {"name": v["name"], "lat": v["lat"], "lon": v["lon"], "type": v["type"]}
                       for k, v in ports.items()})

# ── Cargo flow arcs (origin → destination, weight = TEU) ─────────────────────
from collections import defaultdict
flow_map = defaultdict(int)
for a in assignments:
    flow_map[(a["origin"], a["destination"])] += a["teu"]
flows_js = json.dumps([{"o": o, "d": d, "teu": t} for (o,d), t in sorted(flow_map.items(), key=lambda x: -x[1])[:30]])

# ── Liner service arcs ────────────────────────────────────────────────────────
svc_arcs = []
for svc in services:
    rot = svc["port_rotation"]
    seen = set()
    for i in range(len(rot)-1):
        pair = (rot[i], rot[i+1])
        if pair not in seen and rot[i] in ports and rot[i+1] in ports:
            svc_arcs.append({"from": rot[i], "to": rot[i+1], "svc": svc["id"], "corridor": svc["corridor"]})
            seen.add(pair)
svc_arcs_js = json.dumps(svc_arcs)

# ── Truck routes ──────────────────────────────────────────────────────────────
depot = ports["NLRTM"]
truck_js = json.dumps([{
    "id": r["route_id"],
    "truck": r["truck_id"],
    "stops": [{"city": s["city"], "lat": s["lat"], "lon": s["lon"],
               "teu": s["demand_teu"], "arr": s["arrival_time"]} for s in r["stops"]],
    "km": r["total_km"],
    "cost": r["cost_usd"],
} for r in truck_routes])

# ── Service utilisation ───────────────────────────────────────────────────────
util_js = json.dumps([{
    "id": u["service_id"],
    "name": u["service_name"],
    "corridor": u["corridor"],
    "util_pct": u["avg_utilisation_pct"],
    "cap_teu": u["capacity_teu"],
} for u in sorted(util, key=lambda x: -x["avg_utilisation_pct"])])

# ── Container type breakdown ──────────────────────────────────────────────────
ctype_counts = defaultdict(int)
ctype_teu    = defaultdict(int)
for a in assignments:
    ctype_counts[a["container_type"]] += 1
    ctype_teu[a["container_type"]]    += a["teu"]
ctype_js = json.dumps([{"type": k, "orders": v, "teu": ctype_teu[k]} for k, v in ctype_counts.items()])

# ── Weekly TEU flow ───────────────────────────────────────────────────────────
weekly = defaultdict(int)
for a in assignments:
    weekly[a["departure_week"]] += a["teu"]
weekly_js = json.dumps([{"week": w, "teu": weekly[w]} for w in range(1, 17)])

# ── Corridor revenue breakdown ─────────────────────────────────────────────────
corridor_rev = defaultdict(int)
corridor_teu = defaultdict(int)
svc_id_to_corridor = {s["id"]: s["corridor"] for s in services}
for a in assignments:
    c = svc_id_to_corridor.get(a["services_used"][0], "Other")
    corridor_rev[c] += a["revenue_usd"]
    corridor_teu[c] += a["teu"]
corridor_js = json.dumps([{"corridor": c, "revenue": corridor_rev[c], "teu": corridor_teu[c]}
                            for c in sorted(corridor_rev, key=lambda x: -corridor_rev[x])])

# ── Unassigned reasons ────────────────────────────────────────────────────────
reasons = defaultdict(int)
for u in unassigned:
    reasons[u["reason"]] += 1
unassigned_js = json.dumps(unassigned[:20])  # first 20 for table

HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ShipRoute — Freight Optimisation Dashboard</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
  :root {{
    --bg: #0a0e1a;
    --panel: #111827;
    --border: #1f2937;
    --accent: #3b82f6;
    --accent2: #10b981;
    --accent3: #f59e0b;
    --accent4: #ef4444;
    --text: #e5e7eb;
    --muted: #6b7280;
    --card-bg: #151d2e;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: var(--bg); color: var(--text); font-family: 'Segoe UI', system-ui, sans-serif; min-height: 100vh; }}

  /* ── Header ── */
  header {{
    display: flex; align-items: center; justify-content: space-between;
    padding: 14px 24px; border-bottom: 1px solid var(--border);
    background: var(--panel);
  }}
  .logo {{ display: flex; align-items: center; gap: 10px; }}
  .logo-icon {{ width: 32px; height: 32px; background: var(--accent); border-radius: 6px;
    display: flex; align-items: center; justify-content: center; font-size: 18px; }}
  .logo-text {{ font-size: 18px; font-weight: 700; letter-spacing: -0.3px; }}
  .logo-sub {{ font-size: 11px; color: var(--muted); }}
  .header-meta {{ font-size: 12px; color: var(--muted); text-align: right; }}
  .badge {{ display: inline-block; background: #1e3a5f; color: var(--accent);
    border: 1px solid var(--accent); border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}

  /* ── Tabs ── */
  .tabs {{ display: flex; gap: 2px; padding: 12px 24px 0; background: var(--panel);
    border-bottom: 1px solid var(--border); }}
  .tab {{ padding: 8px 18px; border-radius: 6px 6px 0 0; cursor: pointer; font-size: 13px;
    font-weight: 500; color: var(--muted); border: 1px solid transparent; border-bottom: none;
    transition: all 0.15s; user-select: none; }}
  .tab:hover {{ color: var(--text); background: var(--border); }}
  .tab.active {{ color: var(--accent); background: var(--bg); border-color: var(--border); }}

  /* ── Layout ── */
  .page {{ display: none; padding: 20px 24px; }}
  .page.active {{ display: block; }}

  /* ── KPI Cards ── */
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 12px; margin-bottom: 20px; }}
  .kpi-card {{
    background: var(--card-bg); border: 1px solid var(--border); border-radius: 10px;
    padding: 16px 18px;
  }}
  .kpi-label {{ font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.6px; margin-bottom: 6px; }}
  .kpi-val {{ font-size: 24px; font-weight: 700; line-height: 1; }}
  .kpi-sub {{ font-size: 11px; color: var(--muted); margin-top: 4px; }}
  .kpi-green {{ color: var(--accent2); }}
  .kpi-blue  {{ color: var(--accent); }}
  .kpi-amber {{ color: var(--accent3); }}
  .kpi-red   {{ color: var(--accent4); }}

  /* ── Chart grid ── */
  .chart-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
  .chart-grid-3 {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 16px; }}
  .chart-card {{
    background: var(--card-bg); border: 1px solid var(--border); border-radius: 10px;
    padding: 18px; position: relative;
  }}
  .chart-card.wide {{ grid-column: 1 / -1; }}
  .chart-title {{ font-size: 13px; font-weight: 600; color: var(--text); margin-bottom: 14px; }}
  .chart-wrap {{ position: relative; height: 220px; }}
  .chart-wrap.tall {{ height: 280px; }}

  /* ── Map ── */
  #map {{ height: 520px; border-radius: 10px; border: 1px solid var(--border); }}
  .map-controls {{
    display: flex; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; align-items: center;
  }}
  .map-btn {{
    padding: 6px 14px; border-radius: 6px; border: 1px solid var(--border);
    background: var(--card-bg); color: var(--text); font-size: 12px; cursor: pointer;
    transition: all 0.15s;
  }}
  .map-btn:hover {{ border-color: var(--accent); color: var(--accent); }}
  .map-btn.active {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
  .legend {{
    display: flex; gap: 16px; flex-wrap: wrap; margin-top: 10px; font-size: 11px; color: var(--muted);
  }}
  .legend-item {{ display: flex; align-items: center; gap: 5px; }}
  .legend-dot {{ width: 10px; height: 10px; border-radius: 50%; }}
  .legend-line {{ width: 20px; height: 3px; border-radius: 2px; }}

  /* ── Table ── */
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
  th {{ text-align: left; color: var(--muted); font-weight: 500; padding: 8px 10px;
    border-bottom: 1px solid var(--border); text-transform: uppercase; font-size: 10px; letter-spacing: 0.5px; }}
  td {{ padding: 7px 10px; border-bottom: 1px solid #1a2332; }}
  tr:last-child td {{ border-bottom: none; }}
  tr:hover td {{ background: #1a2332; }}
  .pill {{
    display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 10px; font-weight: 600;
  }}
  .pill-green  {{ background: #052e1c; color: #10b981; }}
  .pill-amber  {{ background: #2d1f02; color: #f59e0b; }}
  .pill-red    {{ background: #2d0a0a; color: #ef4444; }}
  .pill-blue   {{ background: #0c1f3d; color: #60a5fa; }}
  .pill-purple {{ background: #1e1040; color: #a78bfa; }}

  /* ── Misc ── */
  .section-label {{ font-size: 11px; color: var(--muted); text-transform: uppercase;
    letter-spacing: 0.6px; margin: 16px 0 10px; font-weight: 600; }}
  .info-note {{ font-size: 11px; color: var(--muted); margin-top: 8px; line-height: 1.5; }}
</style>
</head>
<body>

<header>
  <div class="logo">
    <div class="logo-icon">⚓</div>
    <div>
      <div class="logo-text">ShipRoute</div>
      <div class="logo-sub">Freight Route Optimisation Platform</div>
    </div>
  </div>
  <div class="header-meta">
    <span class="badge">DEMO — Maersk-scale synthetic data</span><br>
    <span style="margin-top:4px;display:block">Q1 2025 · 24 global ports · 60 vessels · 8 liner services</span>
  </div>
</header>

<div class="tabs">
  <div class="tab active" onclick="switchTab('overview')">Overview</div>
  <div class="tab" onclick="switchTab('network')">Vessel Network</div>
  <div class="tab" onclick="switchTab('orders')">Cargo Orders</div>
  <div class="tab" onclick="switchTab('inland')">Inland Distribution</div>
</div>

<!-- ══════════════════════════════ OVERVIEW ════════════════════════════════ -->
<div class="page active" id="page-overview">

  <div class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-label">Gross Revenue</div>
      <div class="kpi-val kpi-blue">${total_rev/1e6:.1f}M</div>
      <div class="kpi-sub">78 assigned orders</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Gross Margin</div>
      <div class="kpi-val kpi-green">${gross_margin/1e6:.1f}M</div>
      <div class="kpi-sub">{margin_pct:.1f}% margin</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Order Fill Rate</div>
      <div class="kpi-val kpi-blue">{assign_rate:.0f}%</div>
      <div class="kpi-sub">{len(assignments)} of {len(orders)} orders</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">On-Time Delivery</div>
      <div class="kpi-val kpi-green">{on_time_pct:.0f}%</div>
      <div class="kpi-sub">All assigned shipments</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">TEU Shipped</div>
      <div class="kpi-val kpi-blue">{total_teu:,}</div>
      <div class="kpi-sub">Avg {avg_transit:.1f} days transit</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Direct Routings</div>
      <div class="kpi-val kpi-amber">{direct_pct:.0f}%</div>
      <div class="kpi-sub">{100-direct_pct:.0f}% via transshipment</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Inland Road Cost</div>
      <div class="kpi-val kpi-amber">${truck_cost:,.0f}</div>
      <div class="kpi-sub">{truck_km:,.0f} km · {truck_stops} stops</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Network Gaps</div>
      <div class="kpi-val kpi-red">{len(unassigned)}</div>
      <div class="kpi-sub">Orders without a viable route</div>
    </div>
  </div>

  <div class="chart-grid">
    <div class="chart-card">
      <div class="chart-title">Revenue by Trade Corridor</div>
      <div class="chart-wrap"><canvas id="corridorChart"></canvas></div>
    </div>
    <div class="chart-card">
      <div class="chart-title">Container Type Mix (by Orders)</div>
      <div class="chart-wrap"><canvas id="ctypeChart"></canvas></div>
    </div>
    <div class="chart-card wide">
      <div class="chart-title">Weekly TEU Flow (Departures)</div>
      <div class="chart-wrap"><canvas id="weeklyChart"></canvas></div>
      <div class="info-note">Each bar represents TEU booked for departure in that week of Q1 2025. Low utilisation reflects the constraint that 8 liner services cover only a subset of possible OD pairs in this demo dataset.</div>
    </div>
  </div>

  <div class="section-label" style="margin-top:20px">Service Utilisation (avg across 16 weeks)</div>
  <div class="chart-card">
    <div class="chart-wrap"><canvas id="utilChart"></canvas></div>
  </div>

</div>

<!-- ══════════════════════════════ NETWORK ═════════════════════════════════ -->
<div class="page" id="page-network">

  <div class="map-controls">
    <button class="map-btn active" onclick="setLayer('services')">Liner Services</button>
    <button class="map-btn" onclick="setLayer('flows')">Cargo Flows</button>
    <button class="map-btn" onclick="setLayer('both')">Both</button>
    <span style="font-size:12px;color:var(--muted);margin-left:8px">Click a port marker for details</span>
  </div>

  <div id="map"></div>

  <div class="legend">
    <div class="legend-item"><div class="legend-line" style="background:#3b82f6"></div> Asia-Europe</div>
    <div class="legend-item"><div class="legend-line" style="background:#10b981"></div> Trans-Pacific</div>
    <div class="legend-item"><div class="legend-line" style="background:#f59e0b"></div> Trans-Atlantic</div>
    <div class="legend-item"><div class="legend-line" style="background:#a78bfa"></div> Middle East</div>
    <div class="legend-item"><div class="legend-line" style="background:#ef4444"></div> Latin America</div>
    <div class="legend-item"><div class="legend-line" style="background:#06b6d4"></div> Oceania</div>
    <div class="legend-item"><div class="legend-dot" style="background:#f59e0b"></div> Cargo flow arc</div>
    <div class="legend-item"><div class="legend-dot" style="background:#60a5fa"></div> Mega-hub port</div>
    <div class="legend-item"><div class="legend-dot" style="background:#9ca3af"></div> Hub port</div>
  </div>
</div>

<!-- ══════════════════════════════ ORDERS ══════════════════════════════════ -->
<div class="page" id="page-orders">

  <div class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-label">Total Orders</div>
      <div class="kpi-val kpi-blue">{len(orders)}</div>
      <div class="kpi-sub">Q1 2025</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Assigned</div>
      <div class="kpi-val kpi-green">{len(assignments)}</div>
      <div class="kpi-sub">{assign_rate:.0f}% fill rate</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Unassigned</div>
      <div class="kpi-val kpi-red">{len(unassigned)}</div>
      <div class="kpi-sub">No viable route in network</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Avg Transit</div>
      <div class="kpi-val kpi-amber">{avg_transit:.1f}d</div>
      <div class="kpi-sub">All assigned orders</div>
    </div>
  </div>

  <div class="section-label">Assigned Orders (first 30)</div>
  <div class="chart-card">
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Order</th><th>Origin → Dest</th><th>TEU</th><th>Type</th>
            <th>Service(s)</th><th>Routing</th><th>Departure</th><th>Transit</th>
            <th>Revenue</th><th>Margin</th><th>Priority</th>
          </tr>
        </thead>
        <tbody id="assignedTableBody"></tbody>
      </table>
    </div>
  </div>

  <div class="section-label" style="margin-top:20px">Unassigned Orders (network gaps)</div>
  <div class="chart-card">
    <div class="table-wrap">
      <table>
        <thead>
          <tr><th>Order</th><th>Origin</th><th>Destination</th><th>TEU</th><th>Priority</th><th>Reason</th></tr>
        </thead>
        <tbody id="unassignedTableBody"></tbody>
      </table>
    </div>
    <div class="info-note" style="margin-top:12px">
      ⚠ Network gaps arise where no liner service (direct or transshipment) connects the OD pair within the deadline.
      In practice, Maersk resolves these via charter agreements, slot-swaps with alliance partners, or schedule changes.
    </div>
  </div>
</div>

<!-- ══════════════════════════════ INLAND ══════════════════════════════════ -->
<div class="page" id="page-inland">

  <div class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-label">Truck Routes</div>
      <div class="kpi-val kpi-blue">{len(truck_routes)}</div>
      <div class="kpi-sub">From Rotterdam port</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Stops Served</div>
      <div class="kpi-val kpi-green">{truck_stops}</div>
      <div class="kpi-sub">of 25 inland locations</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Total Distance</div>
      <div class="kpi-val kpi-amber">{truck_km:,.0f} km</div>
      <div class="kpi-sub">Clarke-Wright optimised</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Road Cost</div>
      <div class="kpi-val kpi-amber">${truck_cost:,.0f}</div>
      <div class="kpi-sub">~${truck_cost/max(truck_km,1):.2f}/km avg</div>
    </div>
  </div>

  <div id="inland-map" style="height:450px;border-radius:10px;border:1px solid var(--border);margin-bottom:16px"></div>

  <div class="section-label">Route Breakdown</div>
  <div class="chart-card">
    <div class="table-wrap">
      <table>
        <thead>
          <tr><th>Route</th><th>Truck</th><th>Stops</th><th>Cities</th><th>TEU</th><th>Distance</th><th>Cost</th></tr>
        </thead>
        <tbody id="truckTableBody"></tbody>
      </table>
    </div>
  </div>

  <div class="info-note" style="margin-top:12px">
    Algorithm: Clarke-Wright Savings Heuristic with 2-opt improvement. Constraints: truck TEU capacity,
    max drive hours (9h EU regulation), and customer time windows. Production systems would use Google OR-Tools
    or a commercial VRP solver (e.g. VROOM, OptaPlanner) for tighter solutions.
  </div>
</div>

<!-- ══ DATA ════════════════════════════════════════════════════════════════ -->
<script>
const PORTS    = {port_js};
const FLOWS    = {flows_js};
const SVC_ARCS = {svc_arcs_js};
const UTIL     = {util_js};
const CTYPE    = {ctype_js};
const WEEKLY   = {weekly_js};
const CORRIDOR = {corridor_js};
const TRUCK_ROUTES = {truck_js};
const INLAND_LOC   = {json.dumps(inland)};
const DEPOT = {{lat: {depot['lat']}, lon: {depot['lon']}, name: "Rotterdam"}};
const UNASSIGNED = {unassigned_js};
const ASSIGNMENTS = {json.dumps(assignments[:30])};

// ── Tab switching ────────────────────────────────────────────────────────────
function switchTab(name) {{
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  event.target.classList.add('active');
  document.getElementById('page-' + name).classList.add('active');
  if (name === 'network' && !window._mapInited)   initMap();
  if (name === 'inland'  && !window._inlandInited) initInlandMap();
}}

// ── Chart defaults ────────────────────────────────────────────────────────────
Chart.defaults.color = '#6b7280';
Chart.defaults.borderColor = '#1f2937';

// ── Corridor chart ────────────────────────────────────────────────────────────
new Chart(document.getElementById('corridorChart'), {{
  type: 'bar',
  data: {{
    labels: CORRIDOR.map(c => c.corridor.replace('Asia-Europe','A-E').replace('Trans-Pacific','T-P').replace('Trans-Atlantic','T-A').replace('Asia-Middle East','A-ME').replace('Europe-LatAm','EU-LA').replace('Asia-Oceania','A-OC')),
    datasets: [{{
      label: 'Revenue USD',
      data: CORRIDOR.map(c => c.revenue),
      backgroundColor: ['#3b82f6','#10b981','#f59e0b','#a78bfa','#ef4444','#06b6d4'],
      borderRadius: 5,
    }}]
  }},
  options: {{
    responsive: true, maintainAspectRatio: false,
    plugins: {{ legend: {{ display: false }} }},
    scales: {{
      y: {{ ticks: {{ callback: v => '$'+Math.round(v/1e6*10)/10+'M' }} }},
      x: {{ grid: {{ display: false }} }}
    }}
  }}
}});

// ── Container type doughnut ────────────────────────────────────────────────────
new Chart(document.getElementById('ctypeChart'), {{
  type: 'doughnut',
  data: {{
    labels: CTYPE.map(c => c.type),
    datasets: [{{
      data: CTYPE.map(c => c.orders),
      backgroundColor: ['#3b82f6','#10b981','#f59e0b','#ef4444'],
      borderWidth: 0,
    }}]
  }},
  options: {{
    responsive: true, maintainAspectRatio: false,
    cutout: '60%',
    plugins: {{ legend: {{ position: 'right' }} }}
  }}
}});

// ── Weekly TEU line chart ─────────────────────────────────────────────────────
new Chart(document.getElementById('weeklyChart'), {{
  type: 'bar',
  data: {{
    labels: WEEKLY.map(w => 'W'+w.week),
    datasets: [{{
      label: 'TEU',
      data: WEEKLY.map(w => w.teu),
      backgroundColor: 'rgba(59,130,246,0.5)',
      borderColor: '#3b82f6',
      borderWidth: 1,
      borderRadius: 3,
    }}]
  }},
  options: {{
    responsive: true, maintainAspectRatio: false,
    plugins: {{ legend: {{ display: false }} }},
    scales: {{ x: {{ grid: {{ display: false }} }} }}
  }}
}});

// ── Service utilisation bar ───────────────────────────────────────────────────
new Chart(document.getElementById('utilChart'), {{
  type: 'bar',
  data: {{
    labels: UTIL.map(u => u.id + ' – ' + u.name.split(' (')[0]),
    datasets: [{{
      label: 'Utilisation %',
      data: UTIL.map(u => u.util_pct),
      backgroundColor: UTIL.map(u => u.util_pct > 70 ? '#10b981' : u.util_pct > 40 ? '#f59e0b' : '#3b82f6'),
      borderRadius: 4,
    }}]
  }},
  options: {{
    indexAxis: 'y',
    responsive: true, maintainAspectRatio: false,
    plugins: {{ legend: {{ display: false }} }},
    scales: {{
      x: {{ max: 100, ticks: {{ callback: v => v+'%' }} }},
      y: {{ grid: {{ display: false }} }}
    }}
  }}
}});

// ── Assigned orders table ─────────────────────────────────────────────────────
const assignedTbody = document.getElementById('assignedTableBody');
ASSIGNMENTS.forEach(a => {{
  const marginPct = Math.round(a.margin_usd / a.revenue_usd * 100);
  const routingPill = a.routing_type === 'direct'
    ? '<span class="pill pill-green">Direct</span>'
    : '<span class="pill pill-amber">Transship</span>';
  const prioMap = {{ high: 'pill-red', medium: 'pill-amber', low: 'pill-blue' }};
  const typeMap = {{ Dry: 'pill-blue', Reefer: 'pill-green', Dangerous: 'pill-red', OOG: 'pill-amber' }};
  assignedTbody.innerHTML += `<tr>
    <td style="font-family:monospace">${{a.order_id}}</td>
    <td>${{a.origin}} → ${{a.destination}}</td>
    <td>${{a.teu}}</td>
    <td><span class="pill ${{typeMap[a.container_type]}}">${{a.container_type}}</span></td>
    <td style="font-size:11px">${{a.services_used.join(', ')}}</td>
    <td>${{routingPill}}</td>
    <td style="font-size:11px">${{a.departure_date}}</td>
    <td>${{a.transit_days}}d</td>
    <td>${{(a.revenue_usd/1000).toFixed(0)}}k</td>
    <td style="color:${{marginPct>=0?'#10b981':'#ef4444'}}">${{marginPct}}%</td>
    <td><span class="pill ${{prioMap[a.priority]}}">${{a.priority}}</span></td>
  </tr>`;
}});

// ── Unassigned table ──────────────────────────────────────────────────────────
const unassignedTbody = document.getElementById('unassignedTableBody');
UNASSIGNED.forEach(u => {{
  const reasonPill = u.reason === 'no_feasible_route'
    ? '<span class="pill pill-red">No route</span>'
    : '<span class="pill pill-amber">Capacity/deadline</span>';
  const prioMap = {{ high: 'pill-red', medium: 'pill-amber', low: 'pill-blue' }};
  unassignedTbody.innerHTML += `<tr>
    <td style="font-family:monospace">${{u.order_id}}</td>
    <td>${{u.origin}}</td>
    <td>${{u.destination}}</td>
    <td>${{u.teu}}</td>
    <td><span class="pill ${{prioMap[u.priority]}}">${{u.priority}}</span></td>
    <td>${{reasonPill}}</td>
  </tr>`;
}});

// ── Truck routes table ────────────────────────────────────────────────────────
const truckTbody = document.getElementById('truckTableBody');
TRUCK_ROUTES.forEach((r, i) => {{
  const colors = ['#3b82f6','#10b981','#f59e0b','#a78bfa','#ef4444','#06b6d4',
                  '#fb923c','#34d399','#818cf8','#f472b6','#facc15','#2dd4bf'];
  const col = colors[i % colors.length];
  const cities = r.stops.map(s => s.city).join(' → ');
  const totalTeu = r.stops.reduce((s,x)=>s+x.teu,0);
  truckTbody.innerHTML += `<tr>
    <td><span style="display:inline-block;width:12px;height:12px;background:${{col}};border-radius:3px;margin-right:6px;vertical-align:middle"></span>${{r.id}}</td>
    <td style="font-size:11px">${{r.truck}}</td>
    <td>${{r.stops.length}}</td>
    <td style="font-size:11px">${{cities}}</td>
    <td>${{totalTeu}} TEU</td>
    <td>${{r.km.toFixed(0)}} km</td>
    <td>$${{r.cost.toFixed(0)}}</td>
  </tr>`;
}});

// ── Vessel network map ────────────────────────────────────────────────────────
let _map, _flowLayer, _svcLayer;
window._mapInited = false;

const CORRIDOR_COLORS = {{
  'Asia-Europe': '#3b82f6', 'Trans-Pacific': '#10b981',
  'Trans-Atlantic': '#f59e0b', 'Asia-Middle East': '#a78bfa',
  'Europe-LatAm': '#ef4444', 'Asia-Oceania': '#06b6d4',
}};

function initMap() {{
  window._mapInited = true;
  _map = L.map('map', {{ center: [20, 20], zoom: 2, zoomControl: true }});
  L.tileLayer('https://{{s}}.basemaps.cartocdn.com/dark_all/{{z}}/{{x}}/{{y}}{{r}}.png', {{
    attribution: '© CARTO', maxZoom: 18
  }}).addTo(_map);

  // Port markers
  Object.entries(PORTS).forEach(([code, p]) => {{
    const isHub = p.type === 'mega-hub';
    const col   = isHub ? '#60a5fa' : '#9ca3af';
    const r     = isHub ? 7 : 5;
    const circle = L.circleMarker([p.lat, p.lon], {{
      radius: r, color: col, fillColor: col, fillOpacity: 0.9, weight: 2
    }}).addTo(_map);
    circle.bindTooltip(`<b>${{code}}</b><br>${{p.name}}<br><span style="color:#9ca3af">${{p.type}}</span>`, {{
      className: 'leaflet-tooltip-dark'
    }});
  }});

  // Service arcs
  _svcLayer = L.layerGroup();
  SVC_ARCS.forEach(arc => {{
    if (!PORTS[arc.from] || !PORTS[arc.to]) return;
    const col = CORRIDOR_COLORS[arc.corridor] || '#6b7280';
    const from = PORTS[arc.from], to = PORTS[arc.to];
    // Geodesic-ish: just straight line for demo
    L.polyline([[from.lat, from.lon],[to.lat, to.lon]], {{
      color: col, weight: 2, opacity: 0.7, dashArray: '6 4'
    }}).bindTooltip(`${{arc.svc}}: ${{arc.from}} → ${{arc.to}}`).addTo(_svcLayer);
  }});
  _svcLayer.addTo(_map);

  // Cargo flow arcs
  _flowLayer = L.layerGroup();
  const maxTeu = Math.max(...FLOWS.map(f => f.teu));
  FLOWS.forEach(f => {{
    if (!PORTS[f.o] || !PORTS[f.d]) return;
    const from = PORTS[f.o], to = PORTS[f.d];
    const weight = 1 + (f.teu / maxTeu) * 6;
    L.polyline([[from.lat, from.lon],[to.lat, to.lon]], {{
      color: '#f59e0b', weight: weight, opacity: 0.5
    }}).bindTooltip(`${{f.o}} → ${{f.d}}: ${{f.teu}} TEU`).addTo(_flowLayer);
  }});
}}

function setLayer(mode) {{
  document.querySelectorAll('.map-btn').forEach(b => b.classList.remove('active'));
  event.target.classList.add('active');
  if (!_map) return;
  if (mode === 'services') {{
    _map.addLayer(_svcLayer); _map.removeLayer(_flowLayer);
  }} else if (mode === 'flows') {{
    _map.addLayer(_flowLayer); _map.removeLayer(_svcLayer);
  }} else {{
    _map.addLayer(_svcLayer); _map.addLayer(_flowLayer);
  }}
}}

// ── Inland map ────────────────────────────────────────────────────────────────
window._inlandInited = false;

function initInlandMap() {{
  window._inlandInited = true;
  const imap = L.map('inland-map', {{ center: [51.0, 8.0], zoom: 5 }});
  L.tileLayer('https://{{s}}.basemaps.cartocdn.com/dark_all/{{z}}/{{x}}/{{y}}{{r}}.png', {{
    attribution: '© CARTO', maxZoom: 18
  }}).addTo(imap);

  // Depot
  L.circleMarker([DEPOT.lat, DEPOT.lon], {{
    radius: 10, color: '#3b82f6', fillColor: '#3b82f6', fillOpacity: 1, weight: 3
  }}).bindTooltip(`<b>DEPOT: ${{DEPOT.name}}</b>`, {{permanent: false}}).addTo(imap);

  const ROUTE_COLORS = ['#3b82f6','#10b981','#f59e0b','#a78bfa','#ef4444','#06b6d4',
                        '#fb923c','#34d399','#818cf8','#f472b6','#facc15','#2dd4bf'];

  TRUCK_ROUTES.forEach((route, ri) => {{
    const col = ROUTE_COLORS[ri % ROUTE_COLORS.length];
    // Draw route line: depot → stops → depot
    const coords = [[DEPOT.lat, DEPOT.lon]];
    route.stops.forEach(s => coords.push([s.lat, s.lon]));
    coords.push([DEPOT.lat, DEPOT.lon]);

    L.polyline(coords, {{ color: col, weight: 2.5, opacity: 0.85 }}).addTo(imap);

    route.stops.forEach((s, si) => {{
      L.circleMarker([s.lat, s.lon], {{
        radius: 6, color: col, fillColor: col, fillOpacity: 0.9, weight: 2
      }}).bindTooltip(`<b>${{s.city}}</b><br>${{s.teu}} TEU · Arr ${{s.arr}}<br>Route ${{route.id}}`).addTo(imap);
    }});
  }});

  // Unserved locations
  INLAND_LOC.forEach(loc => {{
    const served = TRUCK_ROUTES.some(r => r.stops.some(s => s.city === loc.city));
    if (!served) {{
      L.circleMarker([loc.lat, loc.lon], {{
        radius: 5, color: '#ef4444', fillColor: '#1a0a0a', fillOpacity: 0.8, weight: 2,
        dashArray: '4 2'
      }}).bindTooltip(`<b>${{loc.city}}</b> (unserved) — ${{loc.demand_teu}} TEU`).addTo(imap);
    }}
  }});
}}
</script>
</body>
</html>
"""

out_path = os.path.join(os.path.dirname(__file__), "ShipRoute_Dashboard.html")
with open(out_path, "w") as f:
    f.write(HTML)
print(f"Dashboard written → {out_path}  ({len(HTML)//1024} KB)")
