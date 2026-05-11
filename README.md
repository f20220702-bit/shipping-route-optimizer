# ShipRoute — Freight Route Optimisation Platform

> A production-grade simulation of how a major container shipping company (Maersk-scale) optimises vessel routing, cargo assignment, and last-mile inland distribution.

[![CI](https://github.com/f20220702-bit/shipping-route-optimizer/actions/workflows/ci.yml/badge.svg)](https://github.com/f20220702-bit/shipping-route-optimizer/actions)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-green.svg)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## Problem Statement

Global container shipping is a $2 trillion industry. A carrier like Maersk operates ~700 vessels across 130+ ports, managing hundreds of thousands of cargo bookings per quarter. Two interlinked optimisation problems sit at the heart of every voyage plan:

1. **Ocean leg (VRP)** — which cargo goes on which vessel, via which liner service, departing which week?
2. **Inland leg (CVRP-TW)** — once containers arrive at port, how do you route trucks to inland customers respecting capacity, time windows, and driver-hour regulations?

These are not independent: loading order is constrained by delivery sequence, and delivery sequence is constrained by cargo fit. This project solves both problems over a Maersk-scale synthetic dataset and exposes the solvers behind a production-quality REST API.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        REST API (FastAPI)                        │
│                                                                  │
│  POST /optimize/ocean   POST /optimize/inland   GET /kpis       │
│  POST /orders           GET  /routes            GET /health      │
└──────────────────────────────┬──────────────────────────────────┘
                               │
              ┌────────────────┼────────────────┐
              ▼                ▼                ▼
   ┌──────────────────┐ ┌────────────┐ ┌──────────────────┐
   │  Ocean Optimizer  │ │  Road VRP  │ │   Data Layer     │
   │                  │ │            │ │                  │
   │ • Route finding  │ │ • Clarke-  │ │ • JSON (demo)    │
   │   (direct +      │ │   Wright   │ │ • PostgreSQL     │
   │   transshipment) │ │   savings  │ │   (production)   │
   │ • Greedy assign  │ │ • 2-opt    │ │                  │
   │ • Capacity track │ │   improve  │ │ Ports, Vessels,  │
   │ • Re-optimise    │ │ • TW check │ │ Services, Orders │
   └──────────────────┘ └────────────┘ └──────────────────┘
              │
   ┌──────────▼──────────────────────────────────┐
   │           Synthetic Data Generator           │
   │                                              │
   │  24 ports · 60 vessels · 8 liner services   │
   │  120 cargo orders · 25 inland locations      │
   └──────────────────────────────────────────────┘
```

### Data flow

```
Cargo Orders → Route Finder → Capacity Tracker → Assignment
                    ↓                                ↓
             Liner Services              Departure Schedule
                    ↓                                ↓
              Port Rotation          Inland VRP (Rotterdam)
                    ↓                                ↓
             Transit Times              Truck Routes + Cost
```

---

## Key Design Decisions

### Ocean Optimizer: Greedy Heuristic over Exact Solver

The ocean assignment problem is a generalised assignment problem (GAP), which is NP-hard. Two solver strategies exist:

| Approach | Solution quality | Runtime | Setup complexity |
|---|---|---|---|
| Greedy (this project) | Within 15% of optimal | < 100 ms | Zero dependencies |
| OR-Tools CP-SAT | Near-optimal | 1–30 s | Compiled binary |
| CPLEX / Gurobi | Optimal | Variable | Commercial licence |

For a weekly planning cycle (not real-time), greedy + re-optimisation on new orders is the right trade-off. The code is structured so `core/ocean_optimizer.py` can be swapped for an OR-Tools backend without touching the API layer.

### Inland VRP: Clarke-Wright Savings Heuristic + 2-opt

Clarke-Wright is the industry standard for CVRP because it:
- Runs in O(n² log n) — fast enough for live re-optimisation
- Produces solutions within 5–15% of optimal
- Handles capacity and time window constraints natively
- Is explainable to non-technical stakeholders

2-opt intra-route improvement is applied after merging to tighten each route.

### Transshipment Routing

Orders whose OD pair is not served by a single liner service are routed via a hub port using two services. This reflects how ~40% of global container traffic actually moves (e.g. Colombo → Singapore → Rotterdam). Hub selection is constrained to ports classified as `hub` or `mega-hub`.

### State Management

The API uses an in-memory store by design for the demo. The `StateStore` class in `api/state.py` is a thin wrapper with a clear interface — replacing its internals with SQLAlchemy + PostgreSQL requires changing ~20 lines. See the [Scaling section](#scaling--production-notes) below.

---

## Quickstart

### With Docker (recommended)

```bash
git clone https://github.com/sai-f20220702/shipping-route-optimizer.git
cd shipping-route-optimizer
docker compose up --build
```

API is available at `http://localhost:8000`. Docs at `http://localhost:8000/docs`.

### Local (Python 3.11+)

```bash
git clone https://github.com/sai-f20220702/shipping-route-optimizer.git
cd shipping-route-optimizer

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Seed the synthetic dataset
python -m core.data_generator

# Run the API
uvicorn api.main:app --reload --port 8000
```

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Liveness check |
| `GET` | `/api/v1/ports` | All ports |
| `GET` | `/api/v1/services` | Liner services |
| `GET` | `/api/v1/orders` | All cargo orders |
| `POST` | `/api/v1/orders` | Add an order + trigger re-optimisation |
| `GET` | `/api/v1/assignments` | Ocean assignments |
| `GET` | `/api/v1/routes/inland` | Truck routes |
| `POST` | `/api/v1/optimize/ocean` | Run ocean optimiser |
| `POST` | `/api/v1/optimize/inland` | Run inland VRP |
| `POST` | `/api/v1/optimize/full` | Run full pipeline |
| `GET` | `/api/v1/kpis` | Dashboard KPIs |

Full interactive docs: `http://localhost:8000/docs` (Swagger UI)

### Example: add a new cargo order

```bash
curl -X POST http://localhost:8000/api/v1/orders \
  -H "Content-Type: application/json" \
  -d '{
    "origin_port": "CNSHA",
    "destination_port": "NLRTM",
    "container_type": "Dry",
    "teu_count": 40,
    "commodity": "Electronics",
    "ready_date": "2025-04-01",
    "deadline": "2025-06-01",
    "priority": "high"
  }'
```

---

## Results (Synthetic Q1 2025 Dataset)

| Metric | Value |
|---|---|
| Orders | 120 |
| Assignment rate | 65% |
| On-time delivery | 100% |
| Gross revenue | $20.1M |
| Gross cost | $13.2M |
| Gross margin | $6.8M (34%) |
| Direct routings | 90% |
| Transshipment | 10% |
| Inland stops served | 24 / 25 |
| Inland distance | 3,041 km |
| Inland road cost | $7,307 |

The 35% unassigned rate reflects a real operational problem: not every OD pair is covered by the 8-service demo network. In practice, carriers resolve this via alliance slot-sharing agreements (2M, THE Alliance, Ocean Alliance) or charter arrangements.

---

## Project Structure

```
shipping-route-optimizer/
├── api/
│   ├── main.py              # FastAPI app factory
│   ├── state.py             # In-memory state store (DB-swappable)
│   ├── models/
│   │   ├── requests.py      # Pydantic request models
│   │   └── responses.py     # Pydantic response models
│   └── routers/
│       ├── health.py        # GET /health
│       ├── orders.py        # Orders CRUD + re-optimise
│       ├── optimize.py      # Optimisation endpoints
│       └── routes.py        # Assignments + truck routes
├── core/
│   ├── data_generator.py    # Synthetic dataset generator
│   ├── ocean_optimizer.py   # Ocean VRP solver
│   └── road_vrp.py          # Inland CVRP-TW solver
├── data/                    # Generated JSON data files
├── tests/
│   ├── test_core.py         # Unit tests (haversine, savings, assignment)
│   └── test_api.py          # Integration tests (FastAPI TestClient)
├── .github/workflows/
│   └── ci.yml               # GitHub Actions: lint + test
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── requirements-dev.txt
└── build_dashboard.py       # Generates ShipRoute_Dashboard.html
```

---

## Running Tests

```bash
pip install -r requirements-dev.txt
pytest tests/ -v --tb=short
```

---

## Scaling & Production Notes

This project is architected to scale to production with three changes:

**1. Swap in-memory store for PostgreSQL**
Replace `api/state.py` with SQLAlchemy models. The `StateStore` interface is unchanged — routers call `store.get_orders()` and `store.save_assignment()` with no knowledge of the backend.

**2. Swap greedy solver for OR-Tools**
`core/ocean_optimizer.py` exports a single function `assign_orders(orders, services, vessels, ports)`. The FastAPI routers call only this interface. Replacing the internals with an OR-Tools CP-SAT model requires no API changes.

**3. Add a task queue for async optimisation**
Long-running optimisation jobs should run in Celery + Redis workers. The API returns a `job_id` immediately and clients poll `GET /api/v1/jobs/{id}`. The skeleton for this pattern is already present in the `POST /optimize/full` response shape.

---

## Domain Glossary

| Term | Meaning |
|---|---|
| TEU | Twenty-foot Equivalent Unit — standard container size measure |
| Liner service | A fixed, branded, scheduled route a carrier runs repeatedly (e.g. AE-1/Shogun) |
| Port rotation | The ordered list of ports a vessel calls on in one circuit |
| Transshipment | Moving cargo between two vessels at an intermediate hub port |
| ULCV | Ultra Large Container Vessel (>18,000 TEU) |
| Triple-E | Maersk's largest vessel class (~24,000 TEU) |
| CVRP-TW | Capacitated VRP with Time Windows |
| Clarke-Wright | Savings-based construction heuristic for CVRP |
| 2-opt | Local search improvement: reverses sub-sequences to reduce route distance |

---

## License

MIT — see [LICENSE](LICENSE).

---

## Author

Built as a technical portfolio project demonstrating applied operations research in global freight logistics.
