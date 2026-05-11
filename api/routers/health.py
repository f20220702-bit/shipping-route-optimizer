from fastapi import APIRouter, Depends
from api.models.responses import HealthResponse
from api.state import StateStore, get_store

router = APIRouter(tags=["health"])

VERSION = "1.0.0"


@router.get("/health", response_model=HealthResponse, summary="Liveness check")
def health(store: StateStore = Depends(get_store)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        version=VERSION,
        optimised=store.is_optimised(),
    )
