"""
road_vrp.py

Solves the inland truck routing problem from a port to inland delivery points.

PROBLEM: Capacitated VRP (CVRP) with Time Windows (CVRPTW)
──────────────────────────────────────────────────────────
Given:
  • A depot port (Rotterdam)
  • N inland delivery locations with TEU demand and time windows
  • A fleet of trucks with TEU capacity, speed, and max drive hours

Find:
  • Assignments of deliveries to trucks
  • Optimal visit sequence for each truck
  • Such that total distance (and cost) is minimised

ALGORITHM: Clarke-Wright Savings Heuristic + 2-opt Improvement
──────────────────────────────────────────────────────────────
Clarke-Wright is the industry-standard heuristic for CVRP. It:
1. Initialises with every delivery on its own truck (star solution)
2. Computes "savings" for merging two routes: S(i,j) = d(depot,i) + d(depot,j) - d(i,j)
3. Greedily merges route pairs in descending savings order, subject to:
   (a) capacity constraint
   (b) time window feasibility
4. Applies 2-opt intra-route improvement to shorten each route

Why not OR-Tools here?
  OR-Tools is the production choice, but requires a compiled binary install.
  Clarke-Wright finds solutions within 5-15% of optimal and runs in milliseconds,
  making it ideal for a demonstration solver.
"""

import json
import math
import os
from collections import defaultdict

BASE = os.path.join(os.path.dirname(__file__), "..", "data")

def load(fname):
    with open(os.path.join(BASE, fname)) as f:
        return json.load(f)

# ── distance matrix ──────────────────────────────────────────────────────────

def haversine_km(lat1, lon1, lat2, lon2):
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))

def build_distance_matrix(depot, locations):
    """
    Returns dist_km[i][j] where:
      index 0      = depot
      index 1..N   = delivery location i-1
    """
    nodes = [depot] + locations   # depot is index 0
    n = len(nodes)
    dist = [[0.0]*n for _ in range(n)]
    for i in range(n):
        for j in range(i+1, n):
            d = haversine_km(
                nodes[i]["lat"], nodes[i]["lon"],
                nodes[j]["lat"], nodes[j]["lon"]
            )
            # Road distance factor: ~1.25× straight-line for European roads
            dist[i][j] = dist[j][i] = round(d * 1.25, 1)
    return dist, nodes

# ── time window helpers ───────────────────────────────────────────────────────

def parse_tw(loc):
    """Return (open_minutes, close_minutes) from HH:MM strings."""
    def hhmm(s):
        h, m = map(int, s.split(":"))
        return h*60 + m
    return hhmm(loc["time_window_open"]), hhmm(loc["time_window_close"])

def route_feasible_tw(route_indices, nodes, dist, speed_kmh):
    """
    Check whether a route satisfies all time windows.
    Assumes departure from depot at 06:00.
    Returns (feasible: bool, total_time_minutes: float)
    """
    curr_time = 6 * 60   # 06:00
    prev = 0   # depot index
    for idx in route_indices:
        travel_min = (dist[prev][idx] / speed_kmh) * 60
        curr_time += travel_min
        if idx > 0:  # not depot
            loc = nodes[idx]
            tw_open, tw_close = parse_tw(loc)
            if curr_time < tw_open:
                curr_time = tw_open    # wait at customer
            if curr_time > tw_close:
                return False, curr_time
            curr_time += 30   # 30-min service time per stop
        prev = idx
    # Return to depot
    travel_back = (dist[prev][0] / speed_kmh) * 60
    total = curr_time + travel_back - 6*60
    return True, total

# ── Clarke-Wright savings heuristic ──────────────────────────────────────────

def clarke_wright(depot, locations, trucks, dist, nodes):
    """
    Multi-truck Clarke-Wright savings algorithm.
    Returns list of routes, each route = dict with truck, stops, distance, cost.
    """
    n_locs = len(locations)
    if n_locs == 0:
        return []

    # Average truck parameters
    avg_cap    = max(t["capacity_teu"] for t in trucks)
    avg_speed  = sum(t["speed_kmh"]    for t in trucks) / len(trucks)
    avg_cpm    = sum(t["cost_per_km"]  for t in trucks) / len(trucks)  # cost per km
    max_hours  = trucks[0]["max_drive_hours"]
    max_km     = avg_speed * max_hours

    # Location indices (1-based in dist matrix)
    loc_indices = list(range(1, n_locs + 1))

    # ── Step 1: compute savings S(i,j) = d(0,i) + d(0,j) - d(i,j) ──────────
    savings = []
    for i in loc_indices:
        for j in loc_indices:
            if i >= j:
                continue
            s = dist[0][i] + dist[0][j] - dist[i][j]
            savings.append((s, i, j))
    savings.sort(reverse=True)

    # ── Step 2: initialise one route per customer ────────────────────────────
    # route_of[loc_idx] = route_id
    # routes[route_id]  = [loc_idx, ...]
    route_of = {i: i for i in loc_indices}
    routes   = {i: [i] for i in loc_indices}
    route_teu = {i: locations[i-1]["demand_teu"] for i in loc_indices}

    def route_id_of(i):
        return route_of[i]

    def get_route(i):
        return routes[route_id_of(i)]

    # ── Step 3: merge routes greedily ────────────────────────────────────────
    for s, i, j in savings:
        ri = route_id_of(i)
        rj = route_id_of(j)
        if ri == rj:
            continue   # already same route

        route_i = routes[ri]
        route_j = routes[rj]

        # i must be at the end of its route; j must be at the start of its route
        # (or reverse) — interior nodes can't be merged
        i_at_end   = (route_i[-1] == i)
        j_at_start = (route_j[0]  == j)
        i_at_start = (route_i[0]  == i)
        j_at_end   = (route_j[-1] == j)

        if not ((i_at_end and j_at_start) or (j_at_end and i_at_start)):
            continue

        # Capacity check
        merged_teu = route_teu[ri] + route_teu[rj]
        if merged_teu > avg_cap:
            continue

        # Merge
        if i_at_end and j_at_start:
            new_route = route_i + route_j
        else:
            new_route = route_j + route_i

        # Distance / time check
        route_km = sum(dist[new_route[k]][new_route[k+1]] for k in range(len(new_route)-1))
        route_km += dist[0][new_route[0]] + dist[new_route[-1]][0]
        if route_km > max_km:
            continue

        # Time window check
        feasible, _ = route_feasible_tw(new_route, nodes, dist, avg_speed)
        if not feasible:
            continue

        # Commit merge
        new_id = min(ri, rj)
        old_id = max(ri, rj)
        routes[new_id] = new_route
        route_teu[new_id] = merged_teu
        del routes[old_id]
        del route_teu[old_id]
        for node in new_route:
            route_of[node] = new_id

    # ── Step 4: 2-opt intra-route improvement ─────────────────────────────────
    def route_distance(r):
        d = dist[0][r[0]]
        for k in range(len(r)-1):
            d += dist[r[k]][r[k+1]]
        d += dist[r[-1]][0]
        return d

    def two_opt(route):
        improved = True
        best = route[:]
        while improved:
            improved = False
            for i in range(len(best)-1):
                for j in range(i+2, len(best)):
                    new_r = best[:i+1] + best[i+1:j+1][::-1] + best[j+1:]
                    feas, _ = route_feasible_tw(new_r, nodes, dist, avg_speed)
                    if feas and route_distance(new_r) < route_distance(best):
                        best = new_r
                        improved = True
        return best

    # ── Step 5: build final route records ────────────────────────────────────
    truck_iter = iter(trucks)
    results = []
    unserved = []

    for rid, route in routes.items():
        try:
            truck = next(truck_iter)
        except StopIteration:
            # No truck left — mark deliveries as unserved
            for loc_idx in route:
                unserved.append(locations[loc_idx - 1]["id"])
            continue

        route_2opt = two_opt(route)
        total_km   = route_distance(route_2opt)
        feas, time_min = route_feasible_tw(route_2opt, nodes, dist, avg_speed)

        stop_details = []
        cum_time = 6 * 60
        prev = 0
        for loc_idx in route_2opt:
            loc = locations[loc_idx - 1]
            travel_m = (dist[prev][loc_idx] / avg_speed) * 60
            cum_time += travel_m
            tw_o, tw_c = parse_tw(loc)
            wait = max(0, tw_o - cum_time)
            cum_time = max(cum_time, tw_o)
            stop_details.append({
                "location_id":  loc["id"],
                "city":         loc["city"],
                "lat":          loc["lat"],
                "lon":          loc["lon"],
                "demand_teu":   loc["demand_teu"],
                "arrival_time": f"{int(cum_time//60):02d}:{int(cum_time%60):02d}",
                "wait_min":     round(wait),
                "tw_close":     loc["time_window_close"],
                "dist_from_prev_km": dist[prev][loc_idx],
            })
            cum_time += 30
            prev = loc_idx

        total_cost = round(total_km * truck["cost_per_km"], 2)

        results.append({
            "route_id":   f"RT-{rid:03d}",
            "truck_id":   truck["id"],
            "depot":      depot["name"],
            "stops":      stop_details,
            "n_stops":    len(stop_details),
            "total_teu":  route_teu[rid],
            "total_km":   round(total_km, 1),
            "duration_h": round(time_min / 60, 1),
            "cost_usd":   total_cost,
            "feasible":   feas,
        })

    return results, unserved

# ── main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    ports   = load("ports.json")
    locs    = load("inland_locations.json")
    trucks  = load("truck_fleet.json")

    depot_code = "NLRTM"
    depot = {
        "name": ports[depot_code]["name"],
        "lat":  ports[depot_code]["lat"],
        "lon":  ports[depot_code]["lon"],
    }

    print(f"Depot: {depot['name']}")
    print(f"Locations: {len(locs)}  |  Trucks: {len(trucks)}")
    print(f"Total demand: {sum(l['demand_teu'] for l in locs)} TEU")
    print(f"Total truck capacity: {sum(t['capacity_teu'] for t in trucks)} TEU\n")

    dist, nodes = build_distance_matrix(depot, locs)

    routes, unserved = clarke_wright(depot, locs, trucks, dist, nodes)

    # Save
    with open(os.path.join(BASE, "truck_routes.json"), "w") as f:
        json.dump(routes, f, indent=2)
    if unserved:
        with open(os.path.join(BASE, "unserved_inland.json"), "w") as f:
            json.dump(unserved, f, indent=2)

    # Summary
    total_km   = sum(r["total_km"]   for r in routes)
    total_cost = sum(r["cost_usd"]   for r in routes)
    total_teu  = sum(r["total_teu"]  for r in routes)
    n_stops    = sum(r["n_stops"]    for r in routes)
    feas_pct   = sum(1 for r in routes if r["feasible"]) / max(len(routes),1) * 100

    print(f"{'─'*50}")
    print(f"  Routes planned:    {len(routes)}")
    print(f"  Stops served:      {n_stops} / {len(locs)}")
    print(f"  Unserved:          {len(unserved)}")
    print(f"  TEU delivered:     {total_teu}")
    print(f"  Total distance:    {total_km:,.0f} km")
    print(f"  Total road cost:  ${total_cost:,.0f}")
    print(f"  Time-feasible:     {feas_pct:.0f}%")
    print(f"{'─'*50}")

    print("\nRoute breakdown:")
    for r in sorted(routes, key=lambda x: -x["total_km"]):
        cities = " → ".join(s["city"] for s in r["stops"])
        print(f"  {r['route_id']} [{r['truck_id']}]  {r['n_stops']} stops  "
              f"{r['total_km']:.0f}km  ${r['cost_usd']:,.0f}  |  {cities}")
