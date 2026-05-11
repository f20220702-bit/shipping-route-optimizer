"""
state.py
In-memory state store for the API.

Design note
───────────
This is intentionally a thin wrapper around plain dicts/lists.
To swap in PostgreSQL: implement the same interface using SQLAlchemy
async sessions. The routers call only the public methods here and
have no knowledge of the backend.

Thread safety: FastAPI runs a single-process event loop by default;
this store is safe for single-worker use.  For multi-worker deployments
replace with a shared backend (Redis, DB) and remove _state entirely.
"""

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class StateStore:
    """Holds all runtime data for one server lifetime."""

    def __init__(self) -> None:
        self._state: dict[str, Any] = {
            "ports": {},
            "vessels": [],
            "services": [],
            "orders": [],
            "assignments": [],
            "unassigned": [],
            "utilisation": [],
            "truck_routes": [],
            "inland_locations": [],
            "truck_fleet": [],
        }
        self._optimised = False

    # ── Loaders ──────────────────────────────────────────────────────────────

    def load_from_disk(self, data_dir: Path) -> None:
        """Populate store from generated JSON files."""
        files = {
            "ports":             "ports.json",
            "vessels":           "vessels.json",
            "services":          "liner_services.json",
            "orders":            "cargo_orders.json",
            "assignments":       "ocean_assignments.json",
            "unassigned":        "unassigned_orders.json",
            "utilisation":       "service_utilisation.json",
            "truck_routes":      "truck_routes.json",
            "inland_locations":  "inland_locations.json",
            "truck_fleet":       "truck_fleet.json",
        }
        for key, fname in files.items():
            path = data_dir / fname
            if path.exists():
                with open(path) as f:
                    self._state[key] = json.load(f)
                logger.info("Loaded %s (%d records)", fname, _count(self._state[key]))
            else:
                logger.warning("Data file not found: %s — run python -m core.data_generator", path)

        if self._state["assignments"]:
            self._optimised = True

    # ── Getters ───────────────────────────────────────────────────────────────

    def get_ports(self) -> dict:
        return self._state["ports"]

    def get_vessels(self) -> list:
        return self._state["vessels"]

    def get_services(self) -> list:
        return self._state["services"]

    def get_orders(self) -> list:
        return self._state["orders"]

    def get_assignments(self) -> list:
        return self._state["assignments"]

    def get_unassigned(self) -> list:
        return self._state["unassigned"]

    def get_utilisation(self) -> list:
        return self._state["utilisation"]

    def get_truck_routes(self) -> list:
        return self._state["truck_routes"]

    def get_inland_locations(self) -> list:
        return self._state["inland_locations"]

    def get_truck_fleet(self) -> list:
        return self._state["truck_fleet"]

    def is_optimised(self) -> bool:
        return self._optimised

    # ── Setters ───────────────────────────────────────────────────────────────

    def add_order(self, order: dict) -> None:
        self._state["orders"].append(order)

    def save_ocean_results(
        self,
        assignments: list,
        unassigned: list,
        utilisation: list,
    ) -> None:
        self._state["assignments"] = assignments
        self._state["unassigned"] = unassigned
        self._state["utilisation"] = utilisation
        self._optimised = True

    def save_inland_results(self, truck_routes: list) -> None:
        self._state["truck_routes"] = truck_routes

    # ── KPIs ─────────────────────────────────────────────────────────────────

    def compute_kpis(self) -> dict:
        assignments   = self._state["assignments"]
        unassigned    = self._state["unassigned"]
        orders        = self._state["orders"]
        truck_routes  = self._state["truck_routes"]

        total_rev    = sum(a["revenue_usd"] for a in assignments)
        total_cost   = sum(a["cost_usd"]    for a in assignments)
        gross_margin = total_rev - total_cost

        return {
            "total_orders":       len(orders),
            "assigned_orders":    len(assignments),
            "unassigned_orders":  len(unassigned),
            "assignment_rate_pct": round(len(assignments) / max(len(orders), 1) * 100, 1),
            "on_time_pct":        round(
                sum(1 for a in assignments if a.get("on_time")) / max(len(assignments), 1) * 100, 1
            ),
            "direct_routing_pct": round(
                sum(1 for a in assignments if a.get("routing_type") == "direct")
                / max(len(assignments), 1) * 100, 1
            ),
            "total_teu_shipped":  sum(a["teu"] for a in assignments),
            "avg_transit_days":   round(
                sum(a["transit_days"] for a in assignments) / max(len(assignments), 1), 1
            ),
            "total_revenue_usd":  total_rev,
            "total_cost_usd":     total_cost,
            "gross_margin_usd":   gross_margin,
            "margin_pct":         round(gross_margin / max(total_rev, 1) * 100, 1),
            "truck_routes":       len(truck_routes),
            "truck_stops_served": sum(r["n_stops"]  for r in truck_routes),
            "truck_total_km":     round(sum(r["total_km"] for r in truck_routes), 1),
            "truck_total_cost_usd": round(sum(r["cost_usd"] for r in truck_routes), 2),
        }


def _count(v: Any) -> int:
    return len(v) if isinstance(v, (list, dict)) else 0


# Module-level singleton — injected into routers via FastAPI dependency
_store = StateStore()


def get_store() -> StateStore:
    """FastAPI dependency: inject the shared state store."""
    return _store
