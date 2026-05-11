"""
data_generator.py
Synthesizes realistic Maersk-scale shipping data:
  - Global hub & feeder ports
  - Vessel fleet (ULCV, Large, Feeder)
  - Liner services (Asia-Europe, Trans-Pacific, Trans-Atlantic corridors)
  - Randomised cargo orders
  - Inland delivery locations near 3 focus ports (Rotterdam, LA, Singapore)
"""

import json
import random
import math
from datetime import datetime, timedelta

random.seed(42)

# ── 1. PORTS ────────────────────────────────────────────────────────────────

PORTS = {
    # Asia
    "CNSHA": {"name": "Shanghai",          "country": "CN", "lat": 31.22,  "lon": 121.47, "type": "mega-hub",  "capacity_teu": 47_000_000, "handling_days": 1.5},
    "CNNGB": {"name": "Ningbo",            "country": "CN", "lat": 29.86,  "lon": 121.55, "type": "hub",       "capacity_teu": 33_000_000, "handling_days": 1.0},
    "CNYTN": {"name": "Yantian (Shenzhen)","country": "CN", "lat": 22.57,  "lon": 114.27, "type": "hub",       "capacity_teu": 14_000_000, "handling_days": 1.0},
    "CNQIN": {"name": "Qingdao",           "country": "CN", "lat": 36.07,  "lon": 120.38, "type": "hub",       "capacity_teu": 23_000_000, "handling_days": 1.0},
    "KRPUS": {"name": "Busan",             "country": "KR", "lat": 35.10,  "lon": 129.04, "type": "hub",       "capacity_teu": 22_000_000, "handling_days": 1.0},
    "SGSIN": {"name": "Singapore",         "country": "SG", "lat":  1.29,  "lon": 103.85, "type": "mega-hub",  "capacity_teu": 37_000_000, "handling_days": 1.0},
    "MYTPP": {"name": "Tanjung Pelepas",   "country": "MY", "lat":  1.36,  "lon": 103.55, "type": "hub",       "capacity_teu":  9_000_000, "handling_days": 0.8},
    "LKCMB": {"name": "Colombo",           "country": "LK", "lat":  6.93,  "lon": 79.85,  "type": "hub",       "capacity_teu":  7_000_000, "handling_days": 1.0},
    "INJNK": {"name": "Jawaharlal Nehru",  "country": "IN", "lat": 18.95,  "lon": 72.95,  "type": "regional",  "capacity_teu":  5_000_000, "handling_days": 1.5},
    "JOAQB": {"name": "Aqaba",             "country": "JO", "lat": 29.52,  "lon": 35.00,  "type": "regional",  "capacity_teu":    800_000, "handling_days": 1.0},
    # Middle East / Suez
    "AEDXB": {"name": "Jebel Ali (Dubai)", "country": "AE", "lat": 24.98,  "lon": 55.07,  "type": "hub",       "capacity_teu": 15_000_000, "handling_days": 1.0},
    "EGPSD": {"name": "Port Said",         "country": "EG", "lat": 31.25,  "lon": 32.28,  "type": "hub",       "capacity_teu":  5_500_000, "handling_days": 0.5},
    # Europe
    "NLRTM": {"name": "Rotterdam",         "country": "NL", "lat": 51.95,  "lon":  4.14,  "type": "mega-hub",  "capacity_teu": 15_300_000, "handling_days": 1.5},
    "DEHAM": {"name": "Hamburg",           "country": "DE", "lat": 53.55,  "lon":  9.99,  "type": "hub",       "capacity_teu":  8_900_000, "handling_days": 1.5},
    "BEANR": {"name": "Antwerp",           "country": "BE", "lat": 51.23,  "lon":  4.40,  "type": "hub",       "capacity_teu": 12_000_000, "handling_days": 1.5},
    "GBFXT": {"name": "Felixstowe",        "country": "GB", "lat": 51.95,  "lon":  1.35,  "type": "hub",       "capacity_teu":  4_100_000, "handling_days": 1.5},
    "ESBCN": {"name": "Barcelona",         "country": "ES", "lat": 41.35,  "lon":  2.16,  "type": "regional",  "capacity_teu":  3_400_000, "handling_days": 1.0},
    # North America
    "USLAX": {"name": "Los Angeles",       "country": "US", "lat": 33.74,  "lon":-118.27, "type": "mega-hub",  "capacity_teu": 10_700_000, "handling_days": 2.0},
    "USLGB": {"name": "Long Beach",        "country": "US", "lat": 33.75,  "lon":-118.22, "type": "hub",       "capacity_teu": 10_000_000, "handling_days": 2.0},
    "USNYC": {"name": "New York",          "country": "US", "lat": 40.64,  "lon": -74.04, "type": "hub",       "capacity_teu":  9_500_000, "handling_days": 2.0},
    "CAHAL": {"name": "Halifax",           "country": "CA", "lat": 44.64,  "lon": -63.58, "type": "regional",  "capacity_teu":    600_000, "handling_days": 1.0},
    # Other
    "ZADUR": {"name": "Durban",            "country": "ZA", "lat":-29.87,  "lon":  31.02, "type": "regional",  "capacity_teu":  2_900_000, "handling_days": 1.5},
    "BRSSZ": {"name": "Santos",            "country": "BR", "lat":-23.95,  "lon": -46.33, "type": "regional",  "capacity_teu":  4_000_000, "handling_days": 2.0},
    "AUBNE": {"name": "Brisbane",          "country": "AU", "lat":-27.38,  "lon": 153.18, "type": "regional",  "capacity_teu":  1_200_000, "handling_days": 1.5},
}

# ── 2. VESSELS ───────────────────────────────────────────────────────────────

def make_vessels():
    """Return a list of Maersk-like vessel records."""
    classes = [
        # (class, capacity_teu, speed_knots, fuel_mt_day, count, prefix)
        ("Triple-E",  23_756, 23, 260, 6,  "MSK-TE"),
        ("ULCV",      18_270, 25, 210, 10, "MSK-UL"),
        ("Large",     13_092, 23, 160, 12, "MSK-LG"),
        ("Feeder",     4_200, 20,  80, 18, "MSK-FD"),
        ("SmFeeder",   1_800, 18,  40, 14, "MSK-SF"),
    ]
    names = [
        "Majestic","Horizon","Endeavour","Aurora","Sovereign","Pioneer",
        "Atlantic","Pacific","Nordic","Baltic","Adriatic","Aegean",
        "Polar","Arctic","Tropic","Monsoon","Typhoon","Cyclone",
        "Crest","Wave","Current","Tide","Drift","Surge",
        "Noble","Brave","Swift","Strong","Steady","True",
        "Apex","Zenith","Nadir","Peak","Summit","Ridge",
        "Dawn","Dusk","Noon","Twilight","Eclipse","Solstice",
        "Orion","Sirius","Vega","Altair","Deneb","Rigel",
        "Amber","Cobalt","Ivory","Obsidian","Scarlet","Teal",
    ]
    vessels = []
    name_pool = list(names)
    random.shuffle(name_pool)
    idx = 0
    for cls, cap, spd, fuel, count, prefix in classes:
        for i in range(count):
            vid = f"{prefix}{i+1:02d}"
            vname = name_pool[idx % len(name_pool)]
            idx += 1
            vessels.append({
                "id": vid,
                "name": f"Maersk {vname}",
                "class": cls,
                "capacity_teu": cap,
                "speed_knots": spd,
                "fuel_consumption_mt_per_day": fuel,
                "fuel_cost_usd_per_mt": 620,
                "port_cost_usd_per_call": random.randint(50_000, 250_000),
                "status": "available",
            })
    return vessels

# ── 3. LINER SERVICES ────────────────────────────────────────────────────────
# Each service = a named, repeating port rotation with a weekly frequency.
# Ships are assigned to a service and sail the rotation continuously.

LINER_SERVICES = [
    {
        "id": "AE1",
        "name": "Asia-Europe 1 (Shogun)",
        "corridor": "Asia-Europe",
        "frequency_days": 7,
        "vessel_class": "Triple-E",
        "vessels_deployed": 12,   # ships needed to maintain weekly frequency
        "port_rotation": [
            "CNQIN","CNSHA","CNNGB","CNYTN","SGSIN","MYTPP",
            "EGPSD","NLRTM","DEHAM","BEANR","GBFXT","EGPSD",
            "SGSIN","CNNGB","CNSHA","CNQIN"
        ],
        "round_trip_days": 77,
    },
    {
        "id": "AE2",
        "name": "Asia-Europe 2 (Swan)",
        "corridor": "Asia-Europe",
        "frequency_days": 7,
        "vessel_class": "Triple-E",
        "vessels_deployed": 11,
        "port_rotation": [
            "KRPUS","CNSHA","CNNGB","CNYTN","SGSIN","LKCMB",
            "AEDXB","EGPSD","BEANR","NLRTM","DEHAM","GBFXT",
            "EGPSD","AEDXB","SGSIN","CNNGB","KRPUS"
        ],
        "round_trip_days": 84,
    },
    {
        "id": "TP1",
        "name": "Trans-Pacific 1 (Condor)",
        "corridor": "Trans-Pacific",
        "frequency_days": 7,
        "vessel_class": "ULCV",
        "vessels_deployed": 10,
        "port_rotation": [
            "CNSHA","CNNGB","CNYTN","KRPUS","USLAX","USLGB",
            "KRPUS","CNSHA"
        ],
        "round_trip_days": 35,
    },
    {
        "id": "TP2",
        "name": "Trans-Pacific 2 (Dragon)",
        "corridor": "Trans-Pacific",
        "frequency_days": 7,
        "vessel_class": "ULCV",
        "vessels_deployed": 9,
        "port_rotation": [
            "CNSHA","CNQIN","KRPUS","USNYC","CAHAL","KRPUS","CNSHA"
        ],
        "round_trip_days": 42,
    },
    {
        "id": "TA1",
        "name": "Trans-Atlantic 1 (Griffin)",
        "corridor": "Trans-Atlantic",
        "frequency_days": 7,
        "vessel_class": "Large",
        "vessels_deployed": 8,
        "port_rotation": [
            "NLRTM","DEHAM","BEANR","GBFXT","USNYC","CAHAL",
            "GBFXT","NLRTM"
        ],
        "round_trip_days": 28,
    },
    {
        "id": "ME1",
        "name": "Middle East Express 1",
        "corridor": "Asia-Middle East",
        "frequency_days": 7,
        "vessel_class": "Large",
        "vessels_deployed": 6,
        "port_rotation": [
            "CNSHA","CNNGB","SGSIN","LKCMB","AEDXB","INJNK",
            "AEDXB","SGSIN","CNSHA"
        ],
        "round_trip_days": 42,
    },
    {
        "id": "LAT1",
        "name": "Latin America 1 (Condor)",
        "corridor": "Europe-LatAm",
        "frequency_days": 7,
        "vessel_class": "Large",
        "vessels_deployed": 7,
        "port_rotation": [
            "NLRTM","BEANR","ESBCN","BRSSZ","ZADUR","ESBCN","NLRTM"
        ],
        "round_trip_days": 49,
    },
    {
        "id": "OCE1",
        "name": "Oceania 1",
        "corridor": "Asia-Oceania",
        "frequency_days": 14,
        "vessel_class": "Feeder",
        "vessels_deployed": 4,
        "port_rotation": [
            "SGSIN","AUBNE","SGSIN"
        ],
        "round_trip_days": 28,
    },
]

# ── 4. CARGO ORDERS ──────────────────────────────────────────────────────────

CONTAINER_TYPES = ["Dry", "Reefer", "Dangerous", "OOG"]
CONTAINER_WEIGHTS = {"Dry": (3, 28), "Reefer": (5, 25), "Dangerous": (2, 15), "OOG": (5, 30)}

# Commodity categories and typical cargo descriptions
COMMODITIES = [
    "Electronics","Machinery","Automotive Parts","Textiles & Apparel",
    "Chemicals","Pharmaceuticals","Food & Beverages","Consumer Goods",
    "Industrial Equipment","Raw Materials","Paper & Pulp","Plastics",
]

def haversine(lat1, lon1, lat2, lon2):
    """Great-circle distance in nautical miles."""
    R = 3440.065
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))

def find_service_for_od(origin, destination, services):
    """Return services whose port rotation covers both origin and destination."""
    valid = []
    for svc in services:
        rot = svc["port_rotation"]
        if origin in rot and destination in rot:
            oi = rot.index(origin)
            di = rot.index(destination)
            if di > oi:   # destination comes after origin in rotation
                valid.append(svc["id"])
    return valid

def generate_cargo_orders(n=120):
    port_codes = list(PORTS.keys())
    hub_ports = [k for k, v in PORTS.items() if v["type"] in ("mega-hub","hub")]

    orders = []
    base_date = datetime(2025, 3, 1)

    for i in range(n):
        # Bias origins toward Asian hubs (high export volume)
        asia_hubs = [p for p in hub_ports if PORTS[p]["country"] in ("CN","KR","SG","MY","LK","IN")]
        if random.random() < 0.65:
            origin = random.choice(asia_hubs)
        else:
            origin = random.choice(hub_ports)

        # Destination must differ
        dest_pool = [p for p in hub_ports if p != origin]
        destination = random.choice(dest_pool)

        # Cargo details
        ctype = random.choices(CONTAINER_TYPES, weights=[70,15,8,7])[0]
        w_min, w_max = CONTAINER_WEIGHTS[ctype]
        teu_count = random.randint(1, 12) * 20   # 20–240 TEU per order
        weight_mt  = round(random.uniform(w_min, w_max) * teu_count, 1)

        # Timing
        ready_date = base_date + timedelta(days=random.randint(0, 60))
        # Transit time estimate: distance / speed rough conversion
        dist_nm = haversine(
            PORTS[origin]["lat"], PORTS[origin]["lon"],
            PORTS[destination]["lat"], PORTS[destination]["lon"]
        )
        estimated_days = max(7, int(dist_nm / (24 * 20)))
        deadline = ready_date + timedelta(days=estimated_days + random.randint(5, 20))

        # Revenue: realistic freight rate per TEU × quantity
        # Asia-Europe ~$2k, Trans-Pacific ~$1.8k, short-haul ~$900 per TEU
        base_rate = {"Dry": 1800, "Reefer": 4200, "Dangerous": 3200, "OOG": 4800}[ctype]
        # Scale rate slightly with distance (long haul costs more)
        dist_factor = min(2.0, max(0.5, dist_nm / 5000))
        revenue_usd = int(base_rate * teu_count * dist_factor * random.uniform(0.85, 1.25))

        # Find applicable liner services
        applicable = find_service_for_od(origin, destination, LINER_SERVICES)

        orders.append({
            "id": f"ORD-{i+1:04d}",
            "origin_port": origin,
            "destination_port": destination,
            "container_type": ctype,
            "teu_count": teu_count,
            "weight_mt": weight_mt,
            "commodity": random.choice(COMMODITIES),
            "ready_date": ready_date.strftime("%Y-%m-%d"),
            "deadline": deadline.strftime("%Y-%m-%d"),
            "revenue_usd": revenue_usd,
            "priority": random.choices(["high","medium","low"], weights=[20,60,20])[0],
            "applicable_services": applicable,
            "distance_nm": round(dist_nm),
        })
    return orders

# ── 5. INLAND DELIVERY LOCATIONS (Rotterdam focus) ──────────────────────────

def generate_inland_locations(port_code="NLRTM", n=25):
    """
    Generate inland delivery points within ~300 km of a port.
    Simulates distribution centres, factories, rail depots.
    """
    port = PORTS[port_code]
    locations = []
    location_types = ["Distribution Centre","Factory","Rail Depot","Cold Store","Industrial Park"]

    # Plausible inland cities near Rotterdam
    city_offsets = [
        ("Amsterdam",      0.97,  0.58),("Utrecht",       0.87,  0.45),
        ("Eindhoven",      0.71,  0.45),("Antwerp",        0.25,  0.26),
        ("Brussels",       0.20,  0.17),("Cologne",        0.55,  0.75),
        ("Düsseldorf",     0.51,  0.67),("Dortmund",       0.44,  0.69),
        ("Frankfurt",      0.30,  0.88),("Stuttgart",      0.14,  1.02),
        ("Munich",        -0.27,  1.32),("Hannover",       0.47,  0.95),
        ("Bremen",         0.36,  1.05),("Berlin",         0.75,  1.30),
        ("Paris",         -0.46,  0.55),("Lyon",           -0.60,  1.05),
        ("Lille",          0.00,  0.32),("Ghent",           0.27,  0.22),
        ("Liège",          0.30,  0.46),("Aachen",          0.39,  0.56),
        ("Essen",          0.48,  0.65),("Leipzig",         0.58,  1.08),
        ("Nuremberg",      0.08,  1.15),("Zurich",         -0.03,  1.20),
        ("Vienna",         0.82,  1.52),
    ]

    for j, (city, dlon, dlat) in enumerate(city_offsets[:n]):
        lat = port["lat"] + dlat
        lon = port["lon"] + dlon
        dist_km = int(haversine(port["lat"], port["lon"], lat, lon) * 1.852)
        locations.append({
            "id": f"ILD-{j+1:03d}",
            "city": city,
            "lat": round(lat, 4),
            "lon": round(lon, 4),
            "type": random.choice(location_types),
            "distance_from_port_km": dist_km,
            "demand_teu": random.randint(1, 3),
            "time_window_open":  "06:00",
            "time_window_close": random.choice(["14:00","16:00","18:00","20:00"]),
        })
    return locations

# ── 6. TRUCK FLEET ───────────────────────────────────────────────────────────

def generate_truck_fleet(port_code="NLRTM", n=12):
    trucks = []
    for i in range(n):
        trucks.append({
            "id": f"TRK-{port_code}-{i+1:02d}",
            "depot": port_code,
            "capacity_teu": random.choice([2, 2, 4]),
            "speed_kmh": random.randint(70, 90),
            "cost_per_km": round(random.uniform(1.80, 2.60), 2),
            "max_drive_hours": 9,
        })
    return trucks

# ── MAIN ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import os
    out = os.path.join(os.path.dirname(__file__), "..", "data")
    os.makedirs(out, exist_ok=True)

    vessels = make_vessels()
    orders  = generate_cargo_orders(120)
    inland  = generate_inland_locations("NLRTM", 25)
    trucks  = generate_truck_fleet("NLRTM", 12)

    datasets = {
        "ports.json":            PORTS,
        "vessels.json":          vessels,
        "liner_services.json":   LINER_SERVICES,
        "cargo_orders.json":     orders,
        "inland_locations.json": inland,
        "truck_fleet.json":      trucks,
    }
    for fname, data in datasets.items():
        path = os.path.join(out, fname)
        with open(path, "w") as f:
            json.dump(data, f, indent=2)
        print(f"  wrote {fname}  ({len(data) if isinstance(data, list) else len(data)} records)")

    print("\nSample order:", json.dumps(orders[0], indent=2))
    print("Total TEU in orders:", sum(o["teu_count"] for o in orders))
