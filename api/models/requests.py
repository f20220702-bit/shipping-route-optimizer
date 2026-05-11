"""
requests.py
Pydantic v2 request models — validated at the API boundary before
any business logic runs.
"""

from datetime import date
from typing import Literal
from pydantic import BaseModel, Field, model_validator


ContainerType = Literal["Dry", "Reefer", "Dangerous", "OOG"]
Priority       = Literal["high", "medium", "low"]


class AddOrderRequest(BaseModel):
    """Body for POST /api/v1/orders"""

    origin_port:      str = Field(..., min_length=5, max_length=5, pattern=r"^[A-Z]{5}$",
                                  description="5-letter UN/LOCODE, e.g. CNSHA")
    destination_port: str = Field(..., min_length=5, max_length=5, pattern=r"^[A-Z]{5}$",
                                  description="5-letter UN/LOCODE, e.g. NLRTM")
    container_type:   ContainerType = "Dry"
    teu_count:        int  = Field(..., ge=1, le=10_000, description="Number of TEU")
    commodity:        str  = Field(..., min_length=1, max_length=100)
    ready_date:       date = Field(..., description="Earliest cargo departure date (YYYY-MM-DD)")
    deadline:         date = Field(..., description="Latest acceptable arrival date (YYYY-MM-DD)")
    priority:         Priority = "medium"

    @model_validator(mode="after")
    def deadline_after_ready(self) -> "AddOrderRequest":
        if self.deadline <= self.ready_date:
            raise ValueError("deadline must be after ready_date")
        return self

    @model_validator(mode="after")
    def origin_ne_destination(self) -> "AddOrderRequest":
        if self.origin_port == self.destination_port:
            raise ValueError("origin_port and destination_port must differ")
        return self


class OceanOptimizeRequest(BaseModel):
    """Body for POST /api/v1/optimize/ocean — all fields optional (uses loaded data)."""
    reoptimize: bool = Field(
        True,
        description="If True, re-runs the full assignment; if False, only assigns unassigned orders."
    )


class InlandOptimizeRequest(BaseModel):
    """Body for POST /api/v1/optimize/inland"""
    depot_port: str = Field(
        "NLRTM",
        min_length=5, max_length=5,
        description="Port code to use as truck depot"
    )
