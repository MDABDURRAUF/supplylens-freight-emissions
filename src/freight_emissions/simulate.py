"""A simulated year of shipments for a made-up US shipper, with the emissions that the simulation "really" produced.

Nothing here describes a real company, carrier, customer or lane volume. The simulation exists so that the
calculation can be run end to end and checked: because it also draws the true weight, distance, load factor,
empty running and per-carrier factor of every shipment, the estimate can be compared with a known truth.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .data import METROS, MODES, great_circle_km, validate_shipments
from .factors import default_factors

FACILITIES = ["Columbus, OH", "Dallas, TX", "Atlanta, GA", "Reno, NV"]
OFFSHORE_LANES = [("Los Angeles, CA", "Honolulu, HI"), ("Seattle, WA", "Anchorage, AK"), ("Jacksonville, FL", "San Juan, PR")]
# Destinations that are deliberately absent from the built-in metro table, so that a shipment to one of them
# without a reported distance has to fall back on the default distance.
UNLISTED = {"Bozeman, MT": (45.68, -111.04), "Fargo, ND": (46.88, -96.79), "Amarillo, TX": (35.22, -101.83)}
CARRIERS = {"truckload": ["Carrier A", "Carrier B", "Carrier C", "Carrier D", "Carrier E"], "ltl": ["Carrier F", "Carrier G", "Carrier H"],
            "intermodal": ["Carrier J", "Carrier K"], "air": ["Carrier L"], "ocean": ["Carrier M"], "parcel": ["Carrier N", "Carrier P"]}
REPORTS_DISTANCE = {"Carrier A": 0.95, "Carrier B": 0.95, "Carrier C": 0.95, "Carrier D": 0.10, "Carrier E": 0.10, "Carrier F": 0.95,
                    "Carrier G": 0.10, "Carrier H": 0.10, "Carrier J": 0.95, "Carrier K": 0.10, "Carrier L": 0.10, "Carrier M": 0.10,
                    "Carrier N": 0.10, "Carrier P": 0.10}
REPORTS_EMPTY_RUNNING = ("Carrier A", "Carrier C")
WEIGHT_MISSING = {"truckload": 0.04, "ltl": 0.14, "intermodal": 0.04, "air": 0.06, "ocean": 0.03, "parcel": 0.22}
TRUCK_PAYLOAD_KG = 20000.0
MONTH_VOLUME = [0.92, 0.90, 1.00, 1.00, 1.02, 1.00, 0.95, 1.00, 1.05, 1.12, 1.15, 0.95]
FACTOR_SPREAD = 0.12  # one standard deviation of each mode's true factor around the default, on a log scale
TRUTH_COLUMNS = ["shipment_id", "true_weight_kg", "true_distance_km", "true_tonne_km", "true_kg_co2e"]


def _pick(rng: np.random.Generator, probabilities: np.ndarray) -> np.ndarray:
    """One column index per row, drawn with the row's probabilities (rows need not sum to 1)."""
    cumulative = np.cumsum(probabilities, axis=1)
    draw = rng.random(len(probabilities)) * cumulative[:, -1]
    return np.minimum((cumulative < draw[:, None]).sum(axis=1), probabilities.shape[1] - 1)


def generate_sample_data(seed: int = 9, n_shipments: int = 4000, year: int = 2025, with_truth: bool = False):
    """A simulated year of shipments. Returns the shipment table, or ``(shipments, truth)`` with ``with_truth``.

    About ``n_shipments`` shipments from four distribution centres and three port cities to some 34 customers,
    in six modes, with invented carriers ("Carrier A" ...). Over the year a little truckload moves to
    intermodal on long lanes and air is used less, so intensity drifts down. Records have gaps: some weights
    are missing (more often for lighter shipments), several carriers report no distance, three destinations
    are not in the metro table, and only truckload shipments carry a load factor.

    ``truth`` holds, per shipment, the weight, distance and emissions the simulation actually drew. The true
    factor of each mode is drawn around the illustrative default (``FACTOR_SPREAD``), each carrier differs a
    little from its mode, and each lane has its own circuity. The same seed always gives the same data.
    """
    rng = np.random.default_rng(seed)
    f = default_factors()
    m = {mode: i for i, mode in enumerate(MODES)}

    # ---- customers and lanes
    continental = [p for p in METROS if p not in FACILITIES and p not in [d for _, d in OFFSHORE_LANES]]
    destinations = list(rng.choice(continental, size=28, replace=False)) + list(UNLISTED) + [d for _, d in OFFSHORE_LANES]
    n_customers = len(destinations)
    coordinates = {**METROS, **UNLISTED}
    offshore = np.array([d in [x for _, x in OFFSHORE_LANES] for d in destinations])
    facility_xy = np.array([METROS[p] for p in FACILITIES])
    dest_xy = np.array([coordinates[d] for d in destinations])
    to_facility = great_circle_km(dest_xy[:, None, 0], dest_xy[:, None, 1], facility_xy[None, :, 0], facility_xy[None, :, 1])
    order = np.argsort(to_facility, axis=1)
    nearest_first = rng.random(n_customers) < 0.7
    primary = np.where(nearest_first, order[:, 0], order[:, 1])
    secondary = np.where(nearest_first, order[:, 1], order[:, 0])
    volume = rng.lognormal(0.0, 1.0, n_customers)
    volume[offshore] *= 0.5
    tilt = rng.gamma(2.0, 0.5, (n_customers, len(MODES)))
    heavy = np.exp(rng.normal(0.0, 0.45, n_customers))
    lane_circuity = np.maximum(rng.normal(f["circuity"].to_numpy(), 0.05, (n_customers, 2, len(MODES))), 1.02)

    # ---- one row per shipment: customer, origin, date
    n = int(n_shipments)
    customer = rng.choice(n_customers, size=n, p=volume / volume.sum())
    second = (rng.random(n) < 0.2) & ~offshore[customer]
    origin = np.array(FACILITIES)[np.where(second, secondary[customer], primary[customer])]
    port = {d: o for o, d in OFFSHORE_LANES}
    destination = np.array(destinations)[customer]
    origin = np.where(offshore[customer], np.array([port.get(d, "") for d in destination]), origin)
    days = pd.bdate_range(f"{year}-01-01", f"{year}-12-31")
    day_weight = np.array(MONTH_VOLUME)[days.month - 1]
    date = days[np.sort(rng.choice(len(days), size=n, p=day_weight / day_weight.sum()))]
    progress = (date.day_of_year.to_numpy() - 1) / 365.0
    origin_xy = np.array([coordinates[p] for p in origin])
    great_circle = great_circle_km(origin_xy[:, 0], origin_xy[:, 1], dest_xy[customer, 0], dest_xy[customer, 1])

    # ---- mode: depends on the customer, the distance and the time of year
    long_haul = great_circle >= 1100
    p = np.zeros((n, len(MODES)))
    p[:, m["parcel"]] = 0.20
    p[:, m["ltl"]] = 0.33
    p[:, m["truckload"]] = 0.38 - long_haul * 0.07 * progress
    p[:, m["intermodal"]] = long_haul * (0.04 + 0.10 * progress)
    p[:, m["air"]] = (0.05 - 0.025 * progress) * np.where(great_circle < 500, 0.2, 1.0)
    p *= tilt[customer]
    p[offshore[customer]] = 0.0
    p[offshore[customer], m["ocean"]] = 0.80
    p[offshore[customer], m["air"]] = 0.20
    mode_index = _pick(rng, p)
    mode = np.array(MODES)[mode_index]

    carrier = np.empty(n, dtype=object)
    for name, options in CARRIERS.items():
        rows = mode == name
        weights = np.arange(len(options), 0, -1, dtype=float)
        carrier[rows] = rng.choice(options, size=int(rows.sum()), p=weights / weights.sum())

    # ---- true weight, distance, cost and transit time
    draws = {"truckload": rng.triangular(4000, 14500, 20000, n), "ltl": np.clip(rng.lognormal(np.log(800), 0.8, n) * heavy[customer], 60, 6000),
             "intermodal": rng.triangular(8000, 16000, 20000, n), "air": np.clip(rng.lognormal(np.log(220), 0.9, n) * heavy[customer], 15, 3500),
             "ocean": rng.triangular(5000, 14000, 22000, n), "parcel": np.clip(rng.lognormal(np.log(7), 0.8, n) * heavy[customer], 0.5, 68)}
    weight = np.select([mode == name for name in MODES], [draws[name] for name in MODES])
    distance = great_circle * lane_circuity[customer, second.astype(int), mode_index]
    tonne_km = weight / 1000 * distance
    cost = np.select([mode == name for name in MODES], [
        250 + 1.45 * distance, 85 + 0.28 * tonne_km, 420 + 1.15 * distance, 120 + 1.1 * weight + 0.0011 * weight * distance,
        1500 + 0.30 * distance, 8 + 0.9 * weight + 0.004 * distance]) * rng.lognormal(0.0, 0.08, n)
    transit = np.select([mode == name for name in MODES], [
        np.ceil(distance / 850) + rng.binomial(1, 0.2, n), np.ceil(distance / 600) + 1 + rng.binomial(1, 0.3, n),
        np.ceil(distance / 700) + 1 + rng.binomial(1, 0.4, n), 1 + rng.binomial(1, 0.4, n),
        np.ceil(distance / 650) + 4 + rng.binomial(2, 0.5, n), np.ceil(distance / 750) + 1 + rng.binomial(1, 0.2, n)])

    # ---- true emissions: a factor per mode and carrier, the real loading and the real empty running
    mode_factor = f["g_per_tkm"].to_numpy() * np.exp(rng.normal(0.0, FACTOR_SPREAD, len(MODES)))
    names = [c for options in CARRIERS.values() for c in options]
    carrier_factor = dict(zip(names, np.exp(rng.normal(0.0, 0.06, len(names)))))
    carrier_loading = dict(zip(names, np.exp(rng.normal(0.0, 0.08, len(names)))))
    empty_low = {"truckload": 0.10, "ltl": 0.06, "intermodal": 0.06, "parcel": 0.06, "air": 0.0, "ocean": 0.0}
    empty_high = {"truckload": 0.26, "ltl": 0.14, "intermodal": 0.14, "parcel": 0.14, "air": 0.0, "ocean": 0.0}
    carrier_empty = {c: float(rng.uniform(empty_low[name], empty_high[name])) for name, options in CARRIERS.items() for c in options}
    reference_load = f["reference_load_factor"].to_numpy()[mode_index]
    reference_empty = f["reference_empty_running"].to_numpy()[mode_index]
    truck = mode == "truckload"
    load_factor = np.where(truck, np.clip(weight / TRUCK_PAYLOAD_KG, 0.2, 1.0),
                           np.minimum(reference_load * np.array([carrier_loading[c] for c in carrier]), 1.0))
    empty = np.array([carrier_empty[c] for c in carrier])
    true_kg = (tonne_km * mode_factor[mode_index] * np.array([carrier_factor[c] for c in carrier]) / 1000
               * (reference_load / load_factor) * ((1 - reference_empty) / (1 - empty)) * np.exp(rng.normal(0.0, 0.05, n)))

    # ---- what the shipper's records show
    median = pd.Series(weight).groupby(mode).transform("median").to_numpy()
    missing_weight = rng.random(n) < np.array([WEIGHT_MISSING[x] for x in mode]) * np.where(weight < median, 1.5, 0.5)
    has_distance = rng.random(n) < np.array([REPORTS_DISTANCE[c] for c in carrier])
    has_load = truck & ~missing_weight & (rng.random(n) < 0.88)
    has_empty = np.isin(carrier, REPORTS_EMPTY_RUNNING)
    digits = len(str(n))
    shipments = pd.DataFrame({
        "shipment_id": [f"S{i:0{digits}d}" for i in range(1, n + 1)], "ship_date": date, "mode": mode, "origin": origin,
        "destination": destination, "carrier": carrier, "customer": [f"Customer {i + 1:02d}" for i in customer],
        "weight_kg": np.where(missing_weight, np.nan, np.round(weight, 1)), "distance_km": np.where(has_distance, np.round(distance), np.nan),
        "freight_cost_usd": np.round(cost, 2), "transit_days": transit, "load_factor": np.where(has_load, np.round(load_factor, 3), np.nan),
        "empty_running": np.where(has_empty, np.round(empty, 3), np.nan)})
    shipments = validate_shipments(shipments)
    if not with_truth:
        return shipments
    truth = pd.DataFrame({"shipment_id": shipments["shipment_id"], "true_weight_kg": weight, "true_distance_km": distance,
                          "true_tonne_km": tonne_km, "true_kg_co2e": true_kg})
    return shipments, truth[TRUTH_COLUMNS]
