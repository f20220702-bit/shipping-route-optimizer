"""
orders.py
CRUD for cargo orders. POST /orders adds a new order and immediately
attempts to slot it into the existing assignment plan — this is the
"incremental re-optimisation" pattern used by production TMS systems.
"""

import math
import random
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query

from api.models.requests import AddOrderRequest
from api.models.responses import OrderResponse
from api.state import StateStore, get_store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["orders"])


@router.get("/ports", summary="List all ports")
def list_ports(store: StateStore = Depends(get_store)) -> dict:
    return store.get_ports()


@router.get("/services", summary="List liner services")
def list_services(store: StateStore = Depends(get_store)) -> list:
    return store.get_services()


@router.get(
    "/orders",
    response_model=list[OrderResponse],
    summary="List all cargo orders",
)
def list_orders(
    priority: str | None = Query(None, description="Filter by priority: high | medium | low"),
    container_type: str | None = Query(None, description="Filter by Dry | Reefer | Dangerous | OOG"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    store: StateStore = Depends(get_store),
) -> list[OrderResponse]:
    orders = store.get_orders()
    if priority:
        orders = [o for o in orders if o["priority"] == priority]
    if container_type:
        orders = [o for o in orders if o["container_type"] == container_type]
    return [OrderResponse(**o) for o in orders[offset : offset + limit]]


@router.get(
    "/orders/{order_id}",
    response_model=OrderResponse,
    summary="Get a single order by ID",
)
def get_order(order_id: str, store: StateStore = Depends(get_store)) -> OrderResponse:
    for o in store.get_orders():
        if o["id"] == order_id:
            return OrderResponse(**o)
    raise HTTPException(status_code=404, detail=f"Order {order_id!r} not found")


@router.post(
    "/orders",
    response_model=dict,
    status_code=201,
    summary="Add a new cargo order and attempt incremental assignment",
)
def add_order(body: AddOrderRequest, store: StateStore = Depends(get_store)) -> dict:
    """
    Adds an order and immediately tries to slot it into the current plan
    without re-running the full optimisation. This is the 'slot booking'
    flow in a real TMS.

    Returns the new order ID and whether it was immediately assignable.
    """
    ports = store.get_ports()

    if body.origin_port not in ports:
        raise HTTPException(status_code=422, detail=f"Unknown origin port: {body.origin_port}")
    if body.destination_port not in ports:
        raise HTTPException(status_code=422, detail=f"Unknown destination port: {body.destination_port}")

    # Generate ID
    existing_ids = {o["id"] for o in store.get_orders()}
    new_id = f"ORD-{len(existing_ids)+1:04d}"
    while new_id in existing_ids:
        new_id = f"ORD-{random.randint(1000, 9999)}"

    # Estimate distance & revenue
    po, pd_ = ports[body.origin_port], ports[body.destination_port]
    dist_nm = _haversine(po["lat"], po["lon"], pd_["lat"], pd_["lon"])
    base_rate = {"Dry": 1800, "Reefer": 4200, "Dangerous": 3200, "OOG": 4800}[body.container_type]
    dist_factor = min(2.0, max(0.5, dist_nm / 5000))
    revenue_usd = int(base_rate * body.teu_count * dist_factor)

    order = {
        "id":               new_id,
        "origin_port":      body.origin_port,
        "destination_port": body.destination_port,
        "container_type":   body.container_type,
        "teu_count":        body.teu_count,
        "weight_mt":        round(body.teu_count * 12.0, 1),
        "commodity":        body.commodity,
        "ready_date":       body.ready_date.isoformat(),
        "deadline":         body.deadline.isoformat(),
        "revenue_usd":      revenue_usd,
        "priority":         body.priority,
        "applicable_services": [],
        "distance_nm":      round(dist_nm),
    }
    store.add_order(order)
    logger.info("New order %s added (%d TEU %s→%s)", new_id, body.teu_count,
                body.origin_port, body.destination_port)

    # Attempt immediate incremental slot-fit
    note = _try_incremental_assign(order, store)

    return {"order_id": new_id, "status": "created", "note": note}


# ── helpers ───────────────────────────────────────────────────────────────────

def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 3440.065
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))


def _try_incremental_assign(order: dict, store: StateStore) -> str:
    """
    Best-effort slot fit without running the full solver.
    Used after POST /orders to give instant feedback.
    """
    from core.ocean_optimizer import find_routings, SPEED_BY_CLASS, week_of, meets_deadline

    services = store.get_services()
    ports    = store.get_ports()
    vessels  = store.get_vessels()

    routings = find_routings(order, services, ports)
    if not routings:
        return "No feasible route found in current network — run POST /optimize/ocean to re-evaluate."

    # Check if any routing fits within deadline
    earliest_week = week_of(order["ready_date"])
    for routing in routings:
        td = routing["transit_days"]
        for w in range(earliest_week, 17):
            if meets_deadline(w, td, order["deadline"]):
                return (f"Assignable via {routing['services']} "
                        f"({'direct' if routing['type']=='direct' else 'transship via '+str(routing['hub'])}) "
                        f"— run POST /optimize/ocean to commit the assignment.")
    return "No departure week meets the deadline — consider extending the deadline or run full re-optimisation."
