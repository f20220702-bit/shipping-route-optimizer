"""
optimize.py
Optimisation trigger endpoints.

POST /optimize/ocean  — run ocean cargo assignment
POST /optimize/inland — run inland truck VRP from Rotterdam
POST /optimize/full   — run both in sequence

These are synchronous for simplicity. In production, long-running
jobs should be dispatched to a Celery worker and polled via job ID.
The response shape already includes a `job_id` stub to make that
migration non-breaking.
"""

import time
import logging

from fastapi import APIRouter, Depends, HTTPException

from api.models.requests import OceanOptimizeRequest, InlandOptimizeRequest
from api.models.responses import (
    OptimizeOceanResponse,
    OptimizeInlandResponse,
    OptimizeFullResponse,
)
from api.state import StateStore, get_store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/optimize", tags=["optimize"])


@router.post("/ocean", response_model=OptimizeOceanResponse, summary="Run ocean cargo optimiser")
def optimize_ocean(
    body: OceanOptimizeRequest = OceanOptimizeRequest(),
    store: StateStore = Depends(get_store),
) -> OptimizeOceanResponse:
    """
    Assigns cargo orders to liner services, respecting TEU capacity and deadlines.
    Algorithm: greedy assignment sorted by (priority, deadline) with transshipment fallback.
    """
    from core.ocean_optimizer import assign_orders, build_utilisation

    orders   = store.get_orders()
    services = store.get_services()
    vessels  = store.get_vessels()
    ports    = store.get_ports()

    if not orders:
        raise HTTPException(status_code=400, detail="No orders loaded. Seed data first.")
    if not services:
        raise HTTPException(status_code=400, detail="No liner services loaded.")

    logger.info("Running ocean optimiser on %d orders", len(orders))
    t0 = time.perf_counter()

    assignments, unassigned, tracker = assign_orders(orders, services, vessels, ports)
    utilisation = build_utilisation(tracker, services, vessels)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

    store.save_ocean_results(assignments, unassigned, utilisation)
    logger.info("Ocean optimiser done in %.1f ms — %d assigned, %d unassigned",
                elapsed_ms, len(assignments), len(unassigned))

    total_rev  = sum(a["revenue_usd"] for a in assignments)
    total_cost = sum(a["cost_usd"]    for a in assignments)

    return OptimizeOceanResponse(
        assigned=len(assignments),
        unassigned=len(unassigned),
        duration_ms=elapsed_ms,
        summary={
            "assignment_rate_pct":  round(len(assignments) / max(len(orders), 1) * 100, 1),
            "on_time_pct":          round(sum(1 for a in assignments if a["on_time"]) / max(len(assignments), 1) * 100, 1),
            "total_revenue_usd":    total_rev,
            "gross_margin_usd":     total_rev - total_cost,
        },
    )


@router.post("/inland", response_model=OptimizeInlandResponse, summary="Run inland truck VRP")
def optimize_inland(
    body: InlandOptimizeRequest = InlandOptimizeRequest(),
    store: StateStore = Depends(get_store),
) -> OptimizeInlandResponse:
    """
    Routes trucks from the depot port to inland delivery locations.
    Algorithm: Clarke-Wright savings heuristic + 2-opt improvement.
    Constraints: truck TEU capacity, EU 9-hour drive limit, time windows.
    """
    from core.road_vrp import build_distance_matrix, clarke_wright

    ports  = store.get_ports()
    locs   = store.get_inland_locations()
    trucks = store.get_truck_fleet()

    if body.depot_port not in ports:
        raise HTTPException(status_code=422, detail=f"Unknown depot port: {body.depot_port}")
    if not locs:
        raise HTTPException(status_code=400, detail="No inland locations loaded.")
    if not trucks:
        raise HTTPException(status_code=400, detail="No truck fleet loaded.")

    p = ports[body.depot_port]
    depot = {"name": p["name"], "lat": p["lat"], "lon": p["lon"]}

    logger.info("Running inland VRP from %s (%d locations, %d trucks)",
                body.depot_port, len(locs), len(trucks))
    t0 = time.perf_counter()

    dist, nodes = build_distance_matrix(depot, locs)
    routes, _unserved = clarke_wright(depot, locs, trucks, dist, nodes)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

    store.save_inland_results(routes)
    logger.info("Inland VRP done in %.1f ms — %d routes", elapsed_ms, len(routes))

    return OptimizeInlandResponse(
        routes=len(routes),
        stops=sum(r["n_stops"]  for r in routes),
        total_km=round(sum(r["total_km"]  for r in routes), 1),
        total_cost=round(sum(r["cost_usd"] for r in routes), 2),
        duration_ms=elapsed_ms,
    )


@router.post("/full", response_model=OptimizeFullResponse, summary="Run full optimisation pipeline")
def optimize_full(store: StateStore = Depends(get_store)) -> OptimizeFullResponse:
    """
    Runs ocean then inland optimisation in sequence.
    In production this would be an async job — the response shape includes
    a job_id field stub for that migration path.
    """
    ocean_result  = optimize_ocean(store=store)
    inland_result = optimize_inland(store=store)
    return OptimizeFullResponse(ocean=ocean_result, inland=inland_result)
