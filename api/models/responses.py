"""
responses.py
Pydantic v2 response models — shape the JSON the API returns.
Keeping request/response models separate makes versioning easier.
"""

from typing import Any, Optional
from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    version: str
    optimised: bool


class KPIResponse(BaseModel):
    total_orders:         int
    assigned_orders:      int
    unassigned_orders:    int
    assignment_rate_pct:  float
    on_time_pct:          float
    direct_routing_pct:   float
    total_teu_shipped:    int
    avg_transit_days:     float
    total_revenue_usd:    int
    total_cost_usd:       int
    gross_margin_usd:     int
    margin_pct:           float
    truck_routes:         int
    truck_stops_served:   int
    truck_total_km:       float
    truck_total_cost_usd: float


class OrderResponse(BaseModel):
    id:               str
    origin_port:      str
    destination_port: str
    container_type:   str
    teu_count:        int
    commodity:        str
    ready_date:       str
    deadline:         str
    priority:         str
    distance_nm:      Optional[int] = None
    revenue_usd:      Optional[int] = None


class AssignmentResponse(BaseModel):
    order_id:       str
    origin:         str
    destination:    str
    teu:            int
    routing_type:   str
    services_used:  list[str]
    hub:            Optional[str]
    departure_date: str
    transit_days:   float
    arrival_date:   str
    deadline:       str
    on_time:        bool
    revenue_usd:    int
    cost_usd:       int
    margin_usd:     int


class TruckStopResponse(BaseModel):
    location_id:          str
    city:                 str
    lat:                  float
    lon:                  float
    demand_teu:           int
    arrival_time:         str
    dist_from_prev_km:    float


class TruckRouteResponse(BaseModel):
    route_id:   str
    truck_id:   str
    depot:      str
    stops:      list[TruckStopResponse]
    n_stops:    int
    total_teu:  int
    total_km:   float
    duration_h: float
    cost_usd:   float
    feasible:   bool


class OptimizeOceanResponse(BaseModel):
    assigned:   int
    unassigned: int
    duration_ms: float
    summary: dict[str, Any]


class OptimizeInlandResponse(BaseModel):
    routes:     int
    stops:      int
    total_km:   float
    total_cost: float
    duration_ms: float


class OptimizeFullResponse(BaseModel):
    ocean: OptimizeOceanResponse
    inland: OptimizeInlandResponse
