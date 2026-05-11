"""
run_tests.py
Pure-stdlib test runner — no pytest required.
Used to validate core logic in environments where pytest isn't installed.
On CI, pytest is used instead (see .github/workflows/ci.yml).

Usage:  python tests/run_tests.py
"""

import sys
import os
import math
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.ocean_optimizer import (
    haversine, transit_days_on_service, find_routings,
    assign_orders, build_utilisation, week_of, meets_deadline,
    SPEED_BY_CLASS,
)
from core.road_vrp import (
    haversine_km, build_distance_matrix, parse_tw,
    route_feasible_tw, clarke_wright,
)

PASS = 0
FAIL = 0

def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        print(f"  ✓  {name}")
        PASS += 1
    else:
        print(f"  ✗  {name}" + (f"  [{detail}]" if detail else ""))
        FAIL += 1

def section(title: str) -> None:
    print(f"\n── {title} {'─'*(50-len(title))}")

# ── Fixtures ──────────────────────────────────────────────────────────────────

PORTS = {
    "AAAA1": {"name": "Alpha", "lat": 0.0,  "lon": 0.0,  "type": "hub",      "handling_days": 1.0},
    "BBBB2": {"name": "Beta",  "lat": 10.0, "lon": 20.0, "type": "hub",      "handling_days": 1.0},
    "CCCC3": {"name": "Gamma", "lat": 5.0,  "lon": 10.0, "type": "mega-hub", "handling_days": 1.0},
}

SERVICE = {
    "id": "SVC1", "name": "Test Service", "corridor": "Test",
    "frequency_days": 7, "vessel_class": "Large", "vessels_deployed": 5,
    "port_rotation": ["AAAA1", "CCCC3", "BBBB2"], "round_trip_days": 21,
}

VESSEL = {
    "id": "TST-01", "name": "Test Vessel", "class": "Large",
    "capacity_teu": 13_092, "speed_knots": 23,
    "fuel_consumption_mt_per_day": 160, "fuel_cost_usd_per_mt": 620,
    "port_cost_usd_per_call": 100_000, "status": "available",
}

ORDER = {
    "id": "ORD-TEST", "origin_port": "AAAA1", "destination_port": "BBBB2",
    "container_type": "Dry", "teu_count": 40, "weight_mt": 480.0,
    "commodity": "Electronics", "ready_date": "2025-03-01",
    "deadline": "2025-06-01", "revenue_usd": 150_000,
    "priority": "high", "applicable_services": [], "distance_nm": 1000,
}

DEPOT = {"name": "Test Depot", "lat": 51.95, "lon": 4.14}

LOCATIONS = [
    {"id": "ILD-001", "city": "A", "lat": 52.37, "lon": 4.89,
     "demand_teu": 1, "time_window_open": "06:00", "time_window_close": "18:00"},
    {"id": "ILD-002", "city": "B", "lat": 52.09, "lon": 5.12,
     "demand_teu": 2, "time_window_open": "06:00", "time_window_close": "18:00"},
    {"id": "ILD-003", "city": "C", "lat": 53.21, "lon": 6.56,
     "demand_teu": 1, "time_window_open": "06:00", "time_window_close": "18:00"},
]

TRUCKS = [
    {"id": "TRK-01", "depot": "TEST", "capacity_teu": 4,
     "speed_kmh": 80, "cost_per_km": 2.0, "max_drive_hours": 9},
    {"id": "TRK-02", "depot": "TEST", "capacity_teu": 4,
     "speed_kmh": 80, "cost_per_km": 2.0, "max_drive_hours": 9},
]

# ── Tests ─────────────────────────────────────────────────────────────────────

section("haversine")
check("same-point = 0",    haversine(51.9, 4.1, 51.9, 4.1) < 0.01)
dist_rtm_sin = haversine(51.95, 4.14, 1.29, 103.85)
# Great-circle distance ≈ 5,700 nm (sailing via Suez is ~9,600 nm but that's navigated, not GC)
check("Rotterdam→Singapore GC ~5.7k nm", 5_000 < dist_rtm_sin < 6_500, f"{dist_rtm_sin:.0f}")
check("symmetry", abs(haversine(10,20,30,40) - haversine(30,40,10,20)) < 0.001)
nm = haversine(0, 0, 10, 0); km = haversine_km(0, 0, 10, 0)
check("nm * 1.852 ≈ km", abs(km - nm * 1.852) < nm * 0.01, f"{nm:.1f} nm, {km:.1f} km")

section("transit_days_on_service")
spd = SPEED_BY_CLASS["Large"]
td_ab = transit_days_on_service(SERVICE, PORTS, "AAAA1", "BBBB2", spd)
td_ac = transit_days_on_service(SERVICE, PORTS, "AAAA1", "CCCC3", spd)
check("direct A→B positive",         td_ab is not None and td_ab > 0, str(td_ab))
check("reverse B→A is None",         transit_days_on_service(SERVICE, PORTS, "BBBB2", "AAAA1", spd) is None)
check("unknown port is None",        transit_days_on_service(SERVICE, PORTS, "AAAA1", "XXXXX", spd) is None)
check("A→B > A→C (extra leg+dwell)", td_ab > td_ac, f"{td_ab:.1f} > {td_ac:.1f}")

section("find_routings")
routings = find_routings(ORDER, [SERVICE], PORTS)
direct = [r for r in routings if r["type"] == "direct"]
check("direct routing found",          len(direct) >= 1)
check("no services → empty",          find_routings(ORDER, [], PORTS) == [])
if len(routings) > 1:
    check("direct before transship",  routings[0]["type"] == "direct")

section("deadline helpers")
check("week_of 2025-03-01 = 1",  week_of("2025-03-01") == 1)
# Day 7 → 7/7=1.0 → ceil=1 → still week 1; week 2 starts on day 8
check("week_of 2025-03-08 = 1",  week_of("2025-03-08") == 1)
check("week_of 2025-03-09 = 2",  week_of("2025-03-09") == 2)
check("meets_deadline true",     meets_deadline(1, 10.0, "2025-03-31"))
check("meets_deadline false",    not meets_deadline(10, 30.0, "2025-05-01"))

section("assign_orders")
a, u, tracker = assign_orders([ORDER], [SERVICE], [VESSEL], PORTS)
check("total = assigned + unassigned", len(a) + len(u) == 1)
if a:
    fields = ["order_id","origin","destination","teu","routing_type",
              "departure_date","arrival_date","on_time","revenue_usd","cost_usd"]
    check("assignment has all fields", all(f in a[0] for f in fields))
    from datetime import datetime
    arr = datetime.strptime(a[0]["arrival_date"], "%Y-%m-%d")
    dl  = datetime.strptime(a[0]["deadline"],      "%Y-%m-%d")
    check("on_time flag correct",   a[0]["on_time"] == (arr <= dl))

# Capacity overflow
cap = VESSEL["capacity_teu"]
big_order = {**ORDER, "id": "ORD-BIG", "teu_count": cap + 1000}
_, u_big, _ = assign_orders([big_order], [SERVICE], [VESSEL], PORTS)
check("oversized order is unassigned", len(u_big) == 1)

section("road VRP — distance matrix")
dist, nodes = build_distance_matrix(DEPOT, LOCATIONS)
n = len(LOCATIONS) + 1
check("matrix shape correct",   len(dist) == n and all(len(r)==n for r in dist))
check("depot-to-self = 0",      dist[0][0] == 0.0)
check("matrix is symmetric",    all(abs(dist[i][j]-dist[j][i]) < 1e-6
                                    for i in range(n) for j in range(n)))

section("road VRP — time window parsing")
loc = {"time_window_open": "08:00", "time_window_close": "17:30"}
tw_o, tw_c = parse_tw(loc)
check("open = 480 min",  tw_o == 480)
check("close = 1050 min", tw_c == 1050)

section("road VRP — Clarke-Wright")
routes, unserved = clarke_wright(DEPOT, LOCATIONS, TRUCKS, dist, nodes)
total_stops = sum(r["n_stops"] for r in routes)
check("all locations accounted for",     total_stops + len(unserved) == len(LOCATIONS))
check("routes have positive cost",       all(r["cost_usd"] > 0 for r in routes))
check("routes have positive distance",   all(r["total_km"] > 0 for r in routes))
cap_ok = all(sum(s["demand_teu"] for s in r["stops"]) <= max(t["capacity_teu"] for t in TRUCKS)
             for r in routes)
check("capacity not exceeded",           cap_ok)

section("full pipeline (real data)")
try:
    from core.ocean_optimizer import load
    ports    = load("ports.json")
    vessels  = load("vessels.json")
    services = load("liner_services.json")
    orders   = load("cargo_orders.json")
    inland   = load("inland_locations.json")
    trucks   = load("truck_fleet.json")

    a2, u2, t2 = assign_orders(orders, services, vessels, ports)
    check("ocean: some assigned",       len(a2) > 0)
    check("ocean: all on-time",         all(x["on_time"] for x in a2))
    check("ocean: positive margins",    sum(x["margin_usd"] for x in a2) > 0)

    depot_real = {"name": ports["NLRTM"]["name"], "lat": ports["NLRTM"]["lat"], "lon": ports["NLRTM"]["lon"]}
    dist2, nodes2 = build_distance_matrix(depot_real, inland)
    routes2, _ = clarke_wright(depot_real, inland, trucks, dist2, nodes2)
    check("inland: routes generated",  len(routes2) > 0)
    check("inland: stops ≤ locations", sum(r["n_stops"] for r in routes2) <= len(inland))
except Exception as e:
    FAIL += 1
    print(f"  ✗  full pipeline: {e}")
    traceback.print_exc()

# ── Summary ───────────────────────────────────────────────────────────────────
total = PASS + FAIL
print(f"\n{'═'*55}")
print(f"  {PASS}/{total} tests passed  {'✓ ALL PASS' if FAIL==0 else f'✗ {FAIL} FAILED'}")
print(f"{'═'*55}")
sys.exit(0 if FAIL == 0 else 1)
