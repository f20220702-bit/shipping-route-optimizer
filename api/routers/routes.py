"""
routes.py
Read endpoints for assignments, truck routes, utilisation, and KPIs.
"""

from fastapi import APIRouter, Depends, HTTPException, Query

from api.models.responses import AssignmentResponse, TruckRouteResponse, KPIResponse
from api.state import StateStore, get_store

router = APIRouter(prefix="/api/v1", tags=["routes"])


@router.get(
    "/assignments",
    response_model=list[AssignmentResponse],
    summary="List all ocean cargo assignments",
)
def list_assignments(
    routing_type: str | None = Query(None, description="Filter: direct | transship"),
    on_time: bool | None     = Query(None, description="Filter by on-time status"),
    limit: int  = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    store: StateStore = Depends(get_store),
) -> list[AssignmentResponse]:
    items = store.get_assignments()
    if routing_type:
        items = [a for a in items if a["routing_type"] == routing_type]
    if on_time is not None:
        items = [a for a in items if a["on_time"] == on_time]
    return [AssignmentResponse(**a) for a in items[offset : offset + limit]]


@router.get(
    "/assignments/{order_id}",
    response_model=AssignmentResponse,
    summary="Get assignment for a specific order",
)
def get_assignment(order_id: str, store: StateStore = Depends(get_store)) -> AssignmentResponse:
    for a in store.get_assignments():
        if a["order_id"] == order_id:
            return AssignmentResponse(**a)
    raise HTTPException(status_code=404, detail=f"No assignment found for order {order_id!r}")


@router.get(
    "/routes/inland",
    response_model=list[TruckRouteResponse],
    summary="List inland truck routes",
)
def list_truck_routes(
    store: StateStore = Depends(get_store),
) -> list[TruckRouteResponse]:
    return [TruckRouteResponse(**r) for r in store.get_truck_routes()]


@router.get(
    "/utilisation",
    summary="Service utilisation by liner service",
)
def get_utilisation(store: StateStore = Depends(get_store)) -> list:
    return store.get_utilisation()


@router.get(
    "/kpis",
    response_model=KPIResponse,
    summary="Aggregated dashboard KPIs",
)
def get_kpis(store: StateStore = Depends(get_store)) -> KPIResponse:
    if not store.is_optimised():
        raise HTTPException(
            status_code=400,
            detail="No optimisation results available yet. Run POST /api/v1/optimize/full first."
        )
    return KPIResponse(**store.compute_kpis())
