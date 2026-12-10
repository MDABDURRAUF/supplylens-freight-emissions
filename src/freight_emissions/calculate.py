"""Shipment-level emissions: tonne-km times a factor, with load-factor and empty-running adjustments.

    kg CO2e = weight (t) x distance (km) x factor (g per tonne-km) / 1000 x load adjustment x empty adjustment

Missing weights and distances are filled, the way each value was obtained is recorded, and every shipment gets
a data-quality grade and a low/high range.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .data import MODE_LABELS, SchemaError, great_circle_km, metro_coordinates, validate_shipments
from .factors import validate_factors

GRADES = {
    "A": "weight and distance both reported",
    "B": "weight reported; distance estimated from the great-circle distance between origin and destination",
    "C": "weight filled with the average reported weight of the mode",
    "D": "weight or distance taken from the default table",
}
WEIGHT_LEVEL = {"actual": 0, "mode_average": 2, "default": 3}
DISTANCE_LEVEL = {"actual": 0, "estimated": 1, "default": 3}
RESULT_COLUMNS = ["weight_kg_used", "weight_source", "distance_km_used", "distance_source", "data_quality", "load_factor_used",
                  "load_factor_source", "empty_running_used", "empty_running_source", "tonne_km", "g_per_tkm", "adjustment",
                  "kg_co2e", "kg_co2e_low", "kg_co2e_high", "lane", "month"]
KEY_COLUMNS = ["shipment_id", "data_quality", "weight_kg_used", "weight_source", "distance_km_used", "distance_source", "tonne_km",
               "g_per_tkm", "adjustment", "kg_co2e", "kg_co2e_low", "kg_co2e_high"]


@dataclass(frozen=True)
class Rules:
    """Settings for filling gaps and widening the range. All are illustrative defaults; set your own.

    ``min_reported_for_average``: a missing weight takes the mode's average reported weight only when at least
    this many shipments of the mode report one; otherwise the table default is used.
    The four margins widen the low/high range of a shipment whose weight or distance was not reported: 0.10
    means the value could be 10% lower or higher. ``min_load_factor`` floors a reported load factor so that a
    nearly empty vehicle cannot multiply a shipment's emissions without limit.
    """

    min_reported_for_average: int = 30
    estimated_distance_margin: float = 0.10
    default_distance_margin: float = 0.50
    average_weight_margin: float = 0.30
    default_weight_margin: float = 0.50
    min_load_factor: float = 0.10


def calculate_emissions(shipments: pd.DataFrame, factors: pd.DataFrame | None = None, rules: Rules | None = None) -> pd.DataFrame:
    """Emissions for every shipment. Returns the validated shipments with the calculated columns added.

    Weight: the reported value, else the average reported weight of the mode, else the table default.
    Distance: the reported value, else the great-circle distance between origin and destination (from the
    coordinate columns or the built-in metro table) times the mode's circuity, else the table default.
    Load factor and empty running: the reported value, else the reference value the factor assumes, in which
    case the adjustment is 1. ``data_quality`` is the grade of the weaker of weight and distance (A to D).
    ``kg_co2e_low`` and ``kg_co2e_high`` use the low and high factor, widened for any filled-in input.
    """
    rules = rules or Rules()
    s = validate_shipments(shipments)
    f = validate_factors(factors)
    absent = sorted(set(s["mode"]) - set(f.index))
    if absent:
        raise SchemaError(f"factors has no row for mode(s) used by the shipments: {', '.join(absent)}")
    per = f.reindex(s["mode"]).reset_index(drop=True)

    reported = s["weight_kg"].notna()
    stats = s.loc[reported].groupby("mode")["weight_kg"].agg(["mean", "count"])
    mode_mean = s["mode"].map(stats["mean"])
    use_average = ~reported & (s["mode"].map(stats["count"]).fillna(0) >= rules.min_reported_for_average)
    weight = s["weight_kg"].where(reported, mode_mean.where(use_average, per["default_weight_kg"]))
    weight_source = np.select([reported, use_average], ["actual", "mode_average"], "default")

    origin, destination = metro_coordinates(s["origin"]), metro_coordinates(s["destination"])
    great_circle = great_circle_km(s["origin_lat"].fillna(origin["lat"]), s["origin_lon"].fillna(origin["lon"]),
                                   s["dest_lat"].fillna(destination["lat"]), s["dest_lon"].fillna(destination["lon"]))
    estimate = pd.Series(great_circle, index=s.index) * per["circuity"]
    has_distance = s["distance_km"].notna()
    can_estimate = ~has_distance & (estimate > 0)
    distance = s["distance_km"].where(has_distance, estimate.where(can_estimate, per["default_distance_km"]))
    distance_source = np.select([has_distance, can_estimate], ["actual", "estimated"], "default")

    has_load = s["load_factor"].notna()
    load_factor = s["load_factor"].clip(lower=rules.min_load_factor).where(has_load, per["reference_load_factor"])
    has_empty = s["empty_running"].notna()
    empty = s["empty_running"].where(has_empty, per["reference_empty_running"])
    adjustment = (per["reference_load_factor"] / load_factor) * ((1 - per["reference_empty_running"]) / (1 - empty))

    tonne_km = weight / 1000.0 * distance
    kg = tonne_km * per["g_per_tkm"] / 1000.0 * adjustment
    weight_margin = pd.Series(weight_source).map({"actual": 0.0, "mode_average": rules.average_weight_margin,
                                                  "default": rules.default_weight_margin})
    distance_margin = pd.Series(distance_source).map({"actual": 0.0, "estimated": rules.estimated_distance_margin,
                                                      "default": rules.default_distance_margin})
    level = np.maximum(pd.Series(weight_source).map(WEIGHT_LEVEL).to_numpy(), pd.Series(distance_source).map(DISTANCE_LEVEL).to_numpy())

    out = s.copy()
    out["weight_kg_used"] = weight
    out["weight_source"] = weight_source
    out["distance_km_used"] = distance
    out["distance_source"] = distance_source
    out["data_quality"] = np.array(list("ABCD"))[level]
    out["load_factor_used"] = load_factor
    out["load_factor_source"] = np.where(has_load, "reported", "reference")
    out["empty_running_used"] = empty
    out["empty_running_source"] = np.where(has_empty, "reported", "reference")
    out["tonne_km"] = tonne_km
    out["g_per_tkm"] = per["g_per_tkm"]
    out["adjustment"] = adjustment
    out["kg_co2e"] = kg
    out["kg_co2e_low"] = kg * (per["g_per_tkm_low"] / per["g_per_tkm"]) * (1 - weight_margin) * (1 - distance_margin)
    out["kg_co2e_high"] = kg * (per["g_per_tkm_high"] / per["g_per_tkm"]) * (1 + weight_margin) * (1 + distance_margin)
    out["lane"] = out["origin"] + " -> " + out["destination"]
    out["month"] = out["ship_date"].dt.to_period("M").dt.to_timestamp()
    return out


def is_result(frame: pd.DataFrame) -> bool:
    """True when ``frame`` already carries the calculated columns."""
    return isinstance(frame, pd.DataFrame) and set(RESULT_COLUMNS) <= set(frame.columns)


def ensure_result(frame: pd.DataFrame, factors: pd.DataFrame | None = None, rules: Rules | None = None) -> pd.DataFrame:
    """Pass a calculated table through unchanged; calculate a plain shipment table first."""
    return frame if is_result(frame) else calculate_emissions(frame, factors, rules)


def explain_shipment(result: pd.DataFrame, shipment_id: str) -> str:
    """One shipment's calculation written out in a sentence, with where each input came from."""
    row = result[result["shipment_id"] == str(shipment_id)]
    if row.empty:
        raise ValueError(f"No shipment '{shipment_id}'")
    r = row.iloc[0]
    weight = {"actual": "reported", "mode_average": "the average reported weight of the mode", "default": "the table default"}
    distance = {"actual": "reported", "estimated": "estimated from the great-circle distance", "default": "the table default"}
    adjust = ""
    if abs(r["adjustment"] - 1) > 1e-9:
        parts = []
        if r["load_factor_source"] == "reported":
            parts.append(f"load factor {r['load_factor_used']:.0%}")
        if r["empty_running_source"] == "reported":
            parts.append(f"empty running {r['empty_running_used']:.0%}")
        adjust = f" x {r['adjustment']:.3f} ({', '.join(parts)} against what the factor assumes)"
    return (f"{r['shipment_id']} ({MODE_LABELS[r['mode']]}, {r['lane']}): {r['weight_kg_used'] / 1000:,.3f} t x "
            f"{r['distance_km_used']:,.0f} km = {r['tonne_km']:,.1f} tonne-km x {r['g_per_tkm']:g} g per tonne-km{adjust} = "
            f"{r['kg_co2e']:,.1f} kg CO2e (range {r['kg_co2e_low']:,.1f} to {r['kg_co2e_high']:,.1f}). "
            f"Weight: {weight[r['weight_source']]}. Distance: {distance[r['distance_source']]}. "
            f"Data quality {r['data_quality']}: {GRADES[r['data_quality']]}.")
