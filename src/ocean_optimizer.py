"""
ocean_optimizer.py

Solves the ocean-leg cargo assignment problem for a liner shipping network.

PROBLEM STATEMENT
─────────────────
Given:
  • A set of cargo orders  (origin port, destination port, TEU, deadline)
  • A set of liner services (port rotations, weekly sailings, vessel capacity)
  • A fleet of vessels assigned to each service

Find:
  • An assignment of each order to a service (and sailing week)
  • Such that vessel capacity is not exceeded
  • Transit time respects the order deadline
  • Total revenue is maximised (proxy for profitability)

APPROACH
────────
1. Route finding  – for each order, enumerate feasible routings:
     (a) Direct:         single service covers origin → destination
     (b) Transshipment:  two services connected at a common hub port

2. Leg travel times – computed from nautical distance ÷ vessel speed,
   plus port dwell times.

3. Greedy assignment – orders sorted by (priority, deadline).
   Assign each to the cheapest feasible routing that fits within
   remaining vessel capacity for that sailing week.
   Unassigned orders (no viable route or no capacity) are flagged.

4. Utilisation summary – per-service load factor and revenue.
"""

import json
import math
import os
from datetime import datetime, timedelta
from collections import defaultdict

BASE = os.path.join(os.path.dirname(__file__), "..", "data")

# ── helpers ───────────────────────────────────────────────────────────────────

def load(fname):
    with open(os.path.join(BASE, fname)) as f:
        return json.load(f)

def haversine(lat1, lon1, lat2, lon2):
    R = 3440.065  # nautical miles
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))

def port_dist_nm(ports, a, b):
    pa, pb = ports[a], ports[b]
    return haversine(pa["lat"], pa["lon"], pb["lat"], pb["lon"])

def leg_days(ports, from_p, to_p, speed_knots):
    """Sailing time in days between two consecutive ports."""
    dist = port_dist_nm(ports, from_p, to_p)
    return dist / (speed_knots * 24)

# ── travel time along a service rotation ─────────────────────────────────────

def transit_days_on_service(svc, ports, origin, destination, speed_knots):
    """
    Days from origin to destination along a service's port rotation,
    including port dwell times.  Returns None if OD pair not in order.
    """
    rot = svc["port_rotation"]
    try:
        oi = rot.index(origin)
        di = rot.index(destination)
    except ValueError:
        return None
    if di <= oi:
        return None   # destination must come after origin

    total = 0.0
    for k in range(oi, di):
        total += leg_days(ports, rot[k], rot[k+1], speed_knots)
        total += ports[rot[k+1]].get("handling_days", 1.0)
    return round(total, 1)

# ── routing engine ────────────────────────────────────────────────────────────

SPEED_BY_CLASS = {
    "Triple-E": 23, "ULCV": 25, "Large": 23, "Feeder": 20, "SmFeeder": 18
}

def find_routings(order, services, ports):
    """
    Return a list of feasible routings for an order.
    Each routing is a dict:
      type        : "direct" | "transship"
      services    : [svc_id] or [svc_id1, svc_id2]
      hub         : None or port_code
      transit_days: float
      cost_factor : float (lower = preferred)
    """
    origin, dest = order["origin_port"], order["destination_port"]
    routings = []

    # ── (a) direct ───────────────────────────────────────────────────────────
    for svc in services:
        spd = SPEED_BY_CLASS.get(svc["vessel_class"], 22)
        td = transit_days_on_service(svc, ports, origin, dest, spd)
        if td is not None:
            routings.append({
                "type":          "direct",
                "services":      [svc["id"]],
                "hub":           None,
                "transit_days":  td,
                "cost_factor":   1.0,
            })

    # ── (b) transshipment via one hub ────────────────────────────────────────
    hub_ports = [k for k, v in ports.items() if v["type"] in ("mega-hub","hub")]
    # Build adjacency: which services call at each port
    port_to_svcs = defaultdict(list)
    for svc in services:
        for p in svc["port_rotation"]:
            port_to_svcs[p].append(svc)

    for hub in hub_ports:
        if hub == origin or hub == dest:
            continue
        # Find leg1 services that go origin → hub
        for svc1 in port_to_svcs[hub]:
            if svc1["id"] in [r["services"][0] for r in routings if r["type"]=="direct"]:
                pass  # still check for transship
            spd1 = SPEED_BY_CLASS.get(svc1["vessel_class"], 22)
            td1 = transit_days_on_service(svc1, ports, origin, hub, spd1)
            if td1 is None:
                continue
            # Find leg2 services that go hub → dest
            for svc2 in port_to_svcs[dest]:
                if svc2["id"] == svc1["id"]:
                    continue
                spd2 = SPEED_BY_CLASS.get(svc2["vessel_class"], 22)
                td2 = transit_days_on_service(svc2, ports, hub, dest, spd2)
                if td2 is None:
                    continue
                dwell = ports[hub].get("handling_days", 1.0) + 2  # tranship buffer
                total = td1 + dwell + td2
                routings.append({
                    "type":          "transship",
                    "services":      [svc1["id"], svc2["id"]],
                    "hub":           hub,
                    "transit_days":  round(total, 1),
                    "cost_factor":   1.25,   # transship costs more
                })

    # Sort: direct first, then by transit time
    routings.sort(key=lambda r: (0 if r["type"]=="direct" else 1, r["transit_days"]))
    return routings

# ── capacity tracking ─────────────────────────────────────────────────────────

class CapacityTracker:
    """
    Tracks available TEU per service per sailing week.
    Maersk runs weekly sailings, so we model Week 1-16 (4 months).
    Capacity per week = one vessel capacity (others fill same slot later).
    """
    def __init__(self, services, vessels):
        # Map service → vessel capacity (average of assigned class)
        cls_to_cap = {}
        for v in vessels:
            cls_to_cap[v["class"]] = v["capacity_teu"]

        self.cap = {}    # svc_id → {week: remaining_teu}
        for svc in services:
            cap = cls_to_cap.get(svc["vessel_class"], 10_000)
            self.cap[svc["id"]] = {w: cap for w in range(1, 17)}

    def can_fit(self, svc_id, week, teu):
        return self.cap[svc_id].get(week, 0) >= teu

    def allocate(self, svc_id, week, teu):
        if week in self.cap[svc_id]:
            self.cap[svc_id][week] -= teu

    def utilisation(self, svc_id):
        """Average utilisation across all weeks (0–1)."""
        weeks = self.cap[svc_id]
        # We need original cap to compute utilisation
        return weeks  # caller will compute

# ── deadline checker ──────────────────────────────────────────────────────────

BASE_DATE = datetime(2025, 3, 1)   # Week 1 departure

def week_of(date_str):
    d = datetime.strptime(date_str, "%Y-%m-%d")
    return max(1, math.ceil((d - BASE_DATE).days / 7))

def arrival_date(departure_week, transit_days):
    dep = BASE_DATE + timedelta(weeks=departure_week - 1)
    return dep + timedelta(days=transit_days)

def meets_deadline(departure_week, transit_days, deadline_str):
    arr = arrival_date(departure_week, transit_days)
    dl  = datetime.strptime(deadline_str, "%Y-%m-%d")
    return arr <= dl

# ── greedy assignment ─────────────────────────────────────────────────────────

PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}

def assign_orders(orders, services, vessels, ports):
    tracker = CapacityTracker(services, vessels)
    svc_map  = {s["id"]: s for s in services}
    cls_cap  = {}
    for v in vessels:
        cls_cap[v["class"]] = v["capacity_teu"]

    # Sort orders: high priority first, then earliest deadline
    sorted_orders = sorted(
        orders,
        key=lambda o: (PRIORITY_RANK[o["priority"]], o["deadline"])
    )

    assignments = []
    unassigned  = []

    for order in sorted_orders:
        routings = find_routings(order, services, ports)
        earliest_week = week_of(order["ready_date"])
        teu = order["teu_count"]
        assigned = False

        for routing in routings:
            svc1_id = routing["services"][0]
            svc1    = svc_map[svc1_id]
            td      = routing["transit_days"]

            # Try weeks from earliest ready until deadline allows
            for w in range(earliest_week, 17):
                if not meets_deadline(w, td, order["deadline"]):
                    break
                if not tracker.can_fit(svc1_id, w, teu):
                    continue

                # For transshipment, check second leg capacity too
                if routing["type"] == "transship":
                    svc2_id = routing["services"][1]
                    svc2    = svc_map[svc2_id]
                    td1     = transit_days_on_service(
                        svc1, ports,
                        order["origin_port"], routing["hub"],
                        SPEED_BY_CLASS.get(svc1["vessel_class"], 22)
                    )
                    leg2_week = w + max(1, math.ceil(td1 / 7))
                    if leg2_week > 16:
                        continue
                    if not tracker.can_fit(svc2_id, leg2_week, teu):
                        continue
                    tracker.allocate(svc2_id, leg2_week, teu)

                tracker.allocate(svc1_id, w, teu)

                arr = arrival_date(w, td)
                cost_usd = estimate_cost(routing, order, svc_map, cls_cap)

                assignments.append({
                    "order_id":        order["id"],
                    "origin":          order["origin_port"],
                    "destination":     order["destination_port"],
                    "teu":             teu,
                    "container_type":  order["container_type"],
                    "commodity":       order["commodity"],
                    "priority":        order["priority"],
                    "routing_type":    routing["type"],
                    "services_used":   routing["services"],
                    "hub":             routing["hub"],
                    "departure_week":  w,
                    "departure_date":  (BASE_DATE + timedelta(weeks=w-1)).strftime("%Y-%m-%d"),
                    "transit_days":    td,
                    "arrival_date":    arr.strftime("%Y-%m-%d"),
                    "deadline":        order["deadline"],
                    "on_time":         arr <= datetime.strptime(order["deadline"],"%Y-%m-%d"),
                    "revenue_usd":     order["revenue_usd"],
                    "cost_usd":        cost_usd,
                    "margin_usd":      order["revenue_usd"] - cost_usd,
                })
                assigned = True
                break
            if assigned:
                break

        if not assigned:
            unassigned.append({
                "order_id":   order["id"],
                "origin":     order["origin_port"],
                "destination":order["destination_port"],
                "teu":        teu,
                "priority":   order["priority"],
                "reason":     "no_feasible_route" if not routings else "capacity_or_deadline",
            })

    return assignments, unassigned, tracker

def estimate_cost(routing, order, svc_map, cls_cap):
    """
    Cost model per order:
      Fuel cost  = (distance_nm / speed) * fuel_rate_per_day * TEU_share
      Port cost  = fixed per port call * TEU_share
      Terminal   = $350 per TEU at each end (THC)
      Transship  = +$200 per TEU at hub
    Industry benchmarks: ~$800–1,400 per TEU on long-haul routes.
    """
    teu = order["teu_count"]
    total = 0.0

    # Terminal handling charges at origin and destination
    total += 350 * teu * 2

    for svc_id in routing["services"]:
        svc = svc_map[svc_id]
        cap = cls_cap.get(svc["vessel_class"], 10_000)
        share = teu / cap

        # Fuel: proportional to round-trip distance and fuel consumption
        rt_days = svc["round_trip_days"]
        # Fuel MT per day varies by class; use rough midpoint
        fuel_mt_day = {"Triple-E": 260, "ULCV": 210, "Large": 160, "Feeder": 80, "SmFeeder": 40}
        fmd = fuel_mt_day.get(svc["vessel_class"], 160)
        fuel_usd = rt_days * fmd * 620 * share
        total += fuel_usd

        # Port costs: ~$100k per call, split across vessel TEU
        n_ports = len(set(svc["port_rotation"]))
        total += n_ports * 100_000 * share

    if routing["type"] == "transship":
        total += 200 * teu   # transshipment handling fee

    return int(total * routing["cost_factor"])

# ── utilisation report ────────────────────────────────────────────────────────

def build_utilisation(tracker, services, vessels):
    cls_cap = {}
    for v in vessels:
        cls_cap[v["class"]] = v["capacity_teu"]

    report = []
    for svc in services:
        orig_cap = cls_cap.get(svc["vessel_class"], 10_000)
        remaining = tracker.cap[svc["id"]]
        used = {w: orig_cap - r for w, r in remaining.items()}
        avg_used = sum(used.values()) / len(used)
        avg_util = avg_used / orig_cap
        report.append({
            "service_id":   svc["id"],
            "service_name": svc["name"],
            "corridor":     svc["corridor"],
            "vessel_class": svc["vessel_class"],
            "capacity_teu": orig_cap,
            "avg_utilisation_pct": round(avg_util * 100, 1),
            "weekly_used_teu": used,
        })
    return report

# ── main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    ports    = load("ports.json")
    vessels  = load("vessels.json")
    services = load("liner_services.json")
    orders   = load("cargo_orders.json")

    print(f"Orders: {len(orders)}  |  Total TEU: {sum(o['teu_count'] for o in orders):,}")
    print("Running ocean assignment...\n")

    assignments, unassigned, tracker = assign_orders(orders, services, vessels, ports)

    util = build_utilisation(tracker, services, vessels)

    # Save results
    out = os.path.join(BASE, "..", "data")
    with open(os.path.join(BASE, "ocean_assignments.json"), "w") as f:
        json.dump(assignments, f, indent=2)
    with open(os.path.join(BASE, "unassigned_orders.json"), "w") as f:
        json.dump(unassigned, f, indent=2)
    with open(os.path.join(BASE, "service_utilisation.json"), "w") as f:
        json.dump(util, f, indent=2)

    # Summary
    total_rev   = sum(a["revenue_usd"] for a in assignments)
    total_cost  = sum(a["cost_usd"]    for a in assignments)
    total_margin= sum(a["margin_usd"]  for a in assignments)
    on_time_pct = sum(1 for a in assignments if a["on_time"]) / max(len(assignments),1) * 100
    direct_pct  = sum(1 for a in assignments if a["routing_type"]=="direct") / max(len(assignments),1) * 100

    print(f"{'─'*55}")
    print(f"  Assigned:         {len(assignments):>5}  orders")
    print(f"  Unassigned:       {len(unassigned):>5}  orders")
    print(f"  Assignment rate:  {len(assignments)/len(orders)*100:>5.1f}%")
    print(f"  On-time delivery: {on_time_pct:>5.1f}%")
    print(f"  Direct routings:  {direct_pct:>5.1f}%")
    print(f"  Total revenue:   ${total_rev:>12,.0f}")
    print(f"  Total cost:      ${total_cost:>12,.0f}")
    print(f"  Gross margin:    ${total_margin:>12,.0f}")
    print(f"{'─'*55}")
    print("\nService utilisation:")
    for u in sorted(util, key=lambda x: -x["avg_utilisation_pct"]):
        bar = "█" * int(u["avg_utilisation_pct"] / 5)
        print(f"  {u['service_id']:5}  {u['avg_utilisation_pct']:5.1f}%  {bar}")

    if unassigned:
        reasons = defaultdict(int)
        for u in unassigned:
            reasons[u["reason"]] += 1
        print("\nUnassigned breakdown:", dict(reasons))
