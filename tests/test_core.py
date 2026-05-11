"""
test_core.py
Unit tests for core optimisation logic.
Run with: pytest tests/test_core.py -v
"""

import math
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from core.ocean_optimizer import (
    haversine,
    transit_days_on_service,
    find_routings,
    assign_orders,
    build_utilisation,
    week_of,
    meets_deadline,
    arrival_date,
    SPEED_BY_CLASS,
)
from core.road_vrp import (
    haversine_km,
    build_distance_matrix,
    parse_tw,
    route_feasible_tw,
    clarke_wright,
)


# ── Fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture
def minimal_ports():
    return {
        "AAAA1": {"name": "Alpha Port", "lat": 0.0,  "lon": 0.0,   "type": "hub",      "handling_days": 1.0},
        "BBBB2": {"name": "Beta Port",  "lat": 10.0, "lon": 20.0,  "type": "hub",      "handling_days": 1.0},
        "CCCC3": {"name": "Gamma Hub",  "lat": 5.0,  "lon": 10.0,  "type": "mega-hub", "handling_days": 1.0},
    }


@pytest.fixture
def minimal_service():
    return {
        "id": "SVC1",
        "name": "Test Service 1",
        "corridor": "Test",
        "frequency_days": 7,
        "vessel_class": "Large",
        "vessels_deployed": 5,
        "port_rotation": ["AAAA1", "CCCC3", "BBBB2"],
        "round_trip_days": 21,
    }


@pytest.fixture
def minimal_vessel():
    return {
        "id": "TST-01",
        "name": "Test Vessel",
        "class": "Large",
        "capacity_teu": 13_092,
        "speed_knots": 23,
        "fuel_consumption_mt_per_day": 160,
        "fuel_cost_usd_per_mt": 620,
        "port_cost_usd_per_call": 100_000,
        "status": "available",
    }


@pytest.fixture
def sample_order():
    return {
        "id": "ORD-TEST",
        "origin_port": "AAAA1",
        "destination_port": "BBBB2",
        "container_type": "Dry",
        "teu_count": 40,
        "weight_mt": 480.0,
        "commodity": "Electronics",
        "ready_date": "2025-03-01",
        "deadline": "2025-06-01",
        "revenue_usd": 150_000,
        "priority": "high",
        "applicable_services": [],
        "distance_nm": 1000,
    }


# ── haversine ─────────────────────────────────────────────────────────────────

class TestHaversine:
    def test_same_point_is_zero(self):
        assert haversine(51.9, 4.1, 51.9, 4.1) == pytest.approx(0.0, abs=0.01)

    def test_known_distance_rotterdam_singapore(self):
        # Rotterdam → Singapore ≈ 9,600 nautical miles (Suez route is shorter,
        # but great-circle is ~9,600 nm)
        dist = haversine(51.95, 4.14, 1.29, 103.85)
        assert 9_000 < dist < 10_500, f"Unexpected distance: {dist:.0f} nm"

    def test_symmetry(self):
        d1 = haversine(10.0, 20.0, 30.0, 40.0)
        d2 = haversine(30.0, 40.0, 10.0, 20.0)
        assert d1 == pytest.approx(d2, rel=1e-6)

    def test_haversine_km_vs_nm(self):
        nm = haversine(0, 0, 10, 0)
        km = haversine_km(0, 0, 10, 0)
        # 1 nm ≈ 1.852 km
        assert km == pytest.approx(nm * 1.852, rel=0.01)


# ── transit time ──────────────────────────────────────────────────────────────

class TestTransitDays:
    def test_direct_service_positive(self, minimal_service, minimal_ports):
        speed = SPEED_BY_CLASS["Large"]
        td = transit_days_on_service(minimal_service, minimal_ports, "AAAA1", "BBBB2", speed)
        assert td is not None
        assert td > 0

    def test_reverse_direction_returns_none(self, minimal_service, minimal_ports):
        # Destination before origin in rotation → None
        td = transit_days_on_service(minimal_service, minimal_ports, "BBBB2", "AAAA1", SPEED_BY_CLASS["Large"])
        assert td is None

    def test_unknown_port_returns_none(self, minimal_service, minimal_ports):
        td = transit_days_on_service(minimal_service, minimal_ports, "AAAA1", "XXXXX", SPEED_BY_CLASS["Large"])
        assert td is None

    def test_includes_port_dwell(self, minimal_service, minimal_ports):
        # Transit A→B via C includes dwell at C
        speed = SPEED_BY_CLASS["Large"]
        td_ab = transit_days_on_service(minimal_service, minimal_ports, "AAAA1", "BBBB2", speed)
        td_ac = transit_days_on_service(minimal_service, minimal_ports, "AAAA1", "CCCC3", speed)
        # A→B must be greater than A→C (extra leg + dwell at C)
        assert td_ab > td_ac


# ── routing finder ────────────────────────────────────────────────────────────

class TestFindRoutings:
    def test_direct_routing_found(self, sample_order, minimal_service, minimal_ports):
        routings = find_routings(sample_order, [minimal_service], minimal_ports)
        direct = [r for r in routings if r["type"] == "direct"]
        assert len(direct) >= 1

    def test_no_service_returns_empty(self, sample_order, minimal_ports):
        routings = find_routings(sample_order, [], minimal_ports)
        assert routings == []

    def test_direct_preferred_over_transship(self, sample_order, minimal_service, minimal_ports):
        routings = find_routings(sample_order, [minimal_service], minimal_ports)
        if len(routings) > 1:
            assert routings[0]["type"] == "direct"

    def test_cost_factor_transship_higher(self, sample_order, minimal_service, minimal_ports):
        # Add a second service that creates a transship path
        svc2 = {
            "id": "SVC2", "name": "S2", "corridor": "T", "frequency_days": 7,
            "vessel_class": "Feeder", "vessels_deployed": 3,
            "port_rotation": ["CCCC3", "BBBB2"], "round_trip_days": 14,
        }
        routings = find_routings(sample_order, [minimal_service, svc2], minimal_ports)
        for r in routings:
            if r["type"] == "transship":
                assert r["cost_factor"] > 1.0


# ── deadline helpers ──────────────────────────────────────────────────────────

class TestDeadlineHelpers:
    def test_week_of_base_date(self):
        assert week_of("2025-03-01") == 1

    def test_week_of_week_two(self):
        assert week_of("2025-03-08") == 2

    def test_meets_deadline_true(self):
        # Depart week 1, 10 days transit → arrives ~Mar 11; deadline Mar 31
        assert meets_deadline(1, 10.0, "2025-03-31") is True

    def test_meets_deadline_false(self):
        # Depart week 10, 30 days transit → arrives ~Jun 16; deadline May 01
        assert meets_deadline(10, 30.0, "2025-05-01") is False


# ── full assignment pipeline ──────────────────────────────────────────────────

class TestAssignOrders:
    def test_single_assignable_order(self, sample_order, minimal_service, minimal_ports, minimal_vessel):
        assignments, unassigned, tracker = assign_orders(
            [sample_order], [minimal_service], [minimal_vessel], minimal_ports
        )
        assert len(assignments) + len(unassigned) == 1

    def test_assignment_fields_present(self, sample_order, minimal_service, minimal_ports, minimal_vessel):
        assignments, _, _ = assign_orders(
            [sample_order], [minimal_service], [minimal_vessel], minimal_ports
        )
        if assignments:
            a = assignments[0]
            for field in ["order_id", "origin", "destination", "teu", "routing_type",
                          "departure_date", "arrival_date", "on_time", "revenue_usd", "cost_usd"]:
                assert field in a, f"Missing field: {field}"

    def test_on_time_flag_correct(self, sample_order, minimal_service, minimal_ports, minimal_vessel):
        assignments, _, _ = assign_orders(
            [sample_order], [minimal_service], [minimal_vessel], minimal_ports
        )
        from datetime import datetime
        for a in assignments:
            arr = datetime.strptime(a["arrival_date"], "%Y-%m-%d")
            dl  = datetime.strptime(a["deadline"],      "%Y-%m-%d")
            assert a["on_time"] == (arr <= dl)

    def test_capacity_not_exceeded(self, minimal_service, minimal_ports, minimal_vessel):
        """Fill a service beyond capacity — overflow orders must go to unassigned."""
        cap = minimal_vessel["capacity_teu"]  # 13,092
        big_order = {
            "id": "ORD-BIG", "origin_port": "AAAA1", "destination_port": "BBBB2",
            "container_type": "Dry", "teu_count": cap + 1000,  # exceeds capacity
            "weight_mt": 1000, "commodity": "Steel", "ready_date": "2025-03-01",
            "deadline": "2025-06-01", "revenue_usd": 999999, "priority": "high",
            "applicable_services": [], "distance_nm": 1000,
        }
        _, unassigned, _ = assign_orders(
            [big_order], [minimal_service], [minimal_vessel], minimal_ports
        )
        assert len(unassigned) == 1

    def test_priority_ordering(self, minimal_service, minimal_ports, minimal_vessel):
        """High-priority orders should be assigned before low-priority ones."""
        base = {
            "origin_port": "AAAA1", "destination_port": "BBBB2",
            "container_type": "Dry", "teu_count": 5000,
            "weight_mt": 100, "commodity": "X", "ready_date": "2025-03-01",
            "deadline": "2025-06-01", "revenue_usd": 10000,
            "applicable_services": [], "distance_nm": 500,
        }
        high = {**base, "id": "ORD-HI", "priority": "high"}
        low  = {**base, "id": "ORD-LO", "priority": "low",  "teu_count": 10_000}

        # Both compete; whichever is assigned must include the high one
        assignments, unassigned, _ = assign_orders(
            [low, high], [minimal_service], [minimal_vessel], minimal_ports
        )
        assigned_ids = {a["order_id"] for a in assignments}
        unassigned_ids = {u["order_id"] for u in unassigned}
        # High-priority should be assigned, low may or may not be
        if unassigned_ids:
            assert "ORD-HI" not in unassigned_ids, "High-priority order should not be unassigned"


# ── road VRP ──────────────────────────────────────────────────────────────────

class TestRoadVRP:
    @pytest.fixture
    def depot(self):
        return {"name": "Test Depot", "lat": 51.95, "lon": 4.14}

    @pytest.fixture
    def locations(self):
        return [
            {"id": "ILD-001", "city": "City A", "lat": 52.37, "lon": 4.89,
             "demand_teu": 1, "time_window_open": "06:00", "time_window_close": "18:00"},
            {"id": "ILD-002", "city": "City B", "lat": 52.09, "lon": 5.12,
             "demand_teu": 2, "time_window_open": "06:00", "time_window_close": "18:00"},
            {"id": "ILD-003", "city": "City C", "lat": 53.21, "lon": 6.56,
             "demand_teu": 1, "time_window_open": "06:00", "time_window_close": "18:00"},
        ]

    @pytest.fixture
    def trucks(self):
        return [
            {"id": "TRK-01", "depot": "TEST", "capacity_teu": 4,
             "speed_kmh": 80, "cost_per_km": 2.0, "max_drive_hours": 9},
            {"id": "TRK-02", "depot": "TEST", "capacity_teu": 4,
             "speed_kmh": 80, "cost_per_km": 2.0, "max_drive_hours": 9},
        ]

    def test_distance_matrix_shape(self, depot, locations):
        dist, nodes = build_distance_matrix(depot, locations)
        n = len(locations) + 1  # +1 for depot
        assert len(dist) == n
        assert all(len(row) == n for row in dist)

    def test_depot_to_self_is_zero(self, depot, locations):
        dist, _ = build_distance_matrix(depot, locations)
        assert dist[0][0] == 0.0

    def test_distance_symmetry(self, depot, locations):
        dist, _ = build_distance_matrix(depot, locations)
        n = len(dist)
        for i in range(n):
            for j in range(n):
                assert dist[i][j] == pytest.approx(dist[j][i], rel=1e-6)

    def test_time_window_parse(self):
        loc = {"time_window_open": "08:00", "time_window_close": "17:30"}
        tw_open, tw_close = parse_tw(loc)
        assert tw_open  == 8 * 60
        assert tw_close == 17 * 60 + 30

    def test_clarke_wright_returns_routes(self, depot, locations, trucks):
        dist, nodes = build_distance_matrix(depot, locations)
        routes, unserved = clarke_wright(depot, locations, trucks, dist, nodes)
        total_stops = sum(r["n_stops"] for r in routes)
        assert total_stops + len(unserved) == len(locations)

    def test_route_capacity_respected(self, depot, locations, trucks):
        dist, nodes = build_distance_matrix(depot, locations)
        routes, _ = clarke_wright(depot, locations, trucks, dist, nodes)
        for r in routes:
            # Find the truck capacity for this route
            route_teu = sum(s["demand_teu"] for s in r["stops"])
            assert route_teu <= max(t["capacity_teu"] for t in trucks)

    def test_all_routes_have_positive_cost(self, depot, locations, trucks):
        dist, nodes = build_distance_matrix(depot, locations)
        routes, _ = clarke_wright(depot, locations, trucks, dist, nodes)
        for r in routes:
            assert r["cost_usd"] > 0
            assert r["total_km"] > 0
