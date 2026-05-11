"""
main.py
FastAPI application factory.

Startup sequence:
  1. Configure structured logging
  2. Load settings from .env
  3. Seed data store from disk (JSON files)
  4. Mount routers
  5. Expose OpenAPI docs at /docs and /redoc
"""

import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.config import settings
from api.state import get_store
from api.routers import health, orders, optimize, routes

# ── Logging ────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=settings.log_level.upper(),
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)


# ── Lifespan (startup / shutdown) ─────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load data on startup; clean up on shutdown."""
    logger.info("Starting ShipRoute API (env=%s)", settings.app_env)
    store = get_store()
    store.load_from_disk(settings.data_dir)
    logger.info("Data store ready")
    yield
    logger.info("ShipRoute API shutting down")


# ── App factory ───────────────────────────────────────────────────────────────

def create_app() -> FastAPI:
    app = FastAPI(
        title="ShipRoute — Freight Route Optimisation API",
        description=(
            "REST API for optimising container shipping routes. "
            "Covers ocean liner service assignment (VRP) and "
            "inland truck distribution (CVRP-TW)."
        ),
        version="1.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    # CORS — tighten origins in production
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if not settings.is_production else ["https://f20220702-bit.github.io"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Routers
    app.include_router(health.router)
    app.include_router(orders.router)
    app.include_router(optimize.router)
    app.include_router(routes.router)

    return app


app = create_app()
