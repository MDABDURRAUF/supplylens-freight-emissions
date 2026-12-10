"""What-ifs: mode shift, LTL consolidation into truckload, and fuller trucks.

Each scenario reports the emissions saved next to the change in freight cost and in transit time, so the
trade-off is visible. The cost and transit assumptions are inputs with illustrative defaults: set your own.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .data import MODE_LABELS
from .factors import validate_factors

SUMMARY_COLUMNS = ["scenario", "shipments", "t_before", "t_after", "t_saved", "t_saved_low", "t_saved_high", "share_of_total",
                   "cost_before", "cost_after", "cost_change", "transit_before", "transit_after", "transit_change",
                   "usd_per_tonne_saved"]


@dataclass
class Scenario:
    """The outcome of one what-if, for the shipments it touches.

    ``t_before`` and ``t_after`` are tonnes of CO2e for the affected shipments; ``t_saved_low`` and
    ``t_saved_high`` take the least and the most favourable combination of the low and high factors.
    ``total_t`` is the emissions of all shipments, affected or not. Costs are totals in dollars and transit
    times are averages in days over the affected shipments; either is missing when the data has no such column.
    ``detail`` breaks the result down by lane, and ``notes`` holds scenario-specific counts (pools, trucks).
    """

    name: str
    description: str
    shipments: float
    t_before: float
    t_after: float
    t_saved_low: float
    t_saved_high: float
    total_t: float
    cost_before: float
    cost_after: float
    transit_before: float
    transit_after: float
    detail: pd.DataFrame = field(repr=False, default_factory=pd.DataFrame)
    notes: dict = field(default_factory=dict)

    @property
    def t_saved(self) -> float:
        """Tonnes of CO2e saved; negative when the change adds emissions."""
        return self.t_before - self.t_after

    @property
    def share_of_total(self) -> float:
        """The saving as a share of the emissions of all shipments."""
        return self.t_saved / self.total_t if self.total_t else 0.0

    @property
    def cost_change(self) -> float:
        """Change in freight cost on the affected shipments, in dollars."""
        return self.cost_after - self.cost_before

    @property
    def transit_change(self) -> float:
        """Change in average transit time of the affected shipments, in days."""
        return self.transit_after - self.transit_before

    @property
    def usd_per_tonne_saved(self) -> float:
        """Cost change per tonne of CO2e saved; negative means the change also saves money."""
        return self.cost_change / self.t_saved if self.t_saved > 0 else float("nan")

    def summary(self) -> dict:
        """The scenario as one row of figures."""
        values = {"scenario": self.name, "shipments": self.shipments}
        values.update({c: getattr(self, c) for c in SUMMARY_COLUMNS[2:]})
        return values

    def sentence(self) -> str:
        """The scenario in plain words: emissions saved, then what it costs in money and days."""
        if not self.shipments:
            return f"{self.name}: no shipments qualify."
        text = (f"{self.name}: {self.shipments:,.0f} shipments, {self.t_saved:,.0f} t CO2e saved (range {self.t_saved_low:,.0f} to "
                f"{self.t_saved_high:,.0f}), {self.share_of_total:.1%} of the total.")
        if not np.isnan(self.cost_change):
            relative = f" ({self.cost_change / self.cost_before:+.0%})" if self.cost_before else ""
            text += f" Freight cost on those shipments changes by {_signed_money(self.cost_change)}{relative}."
        if not np.isnan(self.transit_change):
            text += f" Average transit goes from {self.transit_before:.1f} to {self.transit_after:.1f} days."
        return text


def _signed_money(x: float) -> str:
    return f"{'-' if x < 0 else '+'}${abs(x):,.0f}"


def _sum(values: pd.Series, weight: float = 1.0) -> float:
    """A sum that stays missing when every value is missing."""
    return float(values.sum()) * weight if values.notna().any() else float("nan")


def _known_sum(values: pd.Series) -> float:
    return values.sum(min_count=1)


def _build(name: str, description: str, result: pd.DataFrame, rows: pd.DataFrame, share: float = 1.0) -> Scenario:
    """Total a per-shipment before/after table into a Scenario; ``share`` scales every total."""
    known = rows["transit_before"].notna() & rows["transit_after"].notna()
    detail = rows.assign(shipments=share).groupby("lane", sort=False).agg(
        shipments=("shipments", "sum"), t_before=("kg_before", "sum"), t_after=("kg_after", "sum"),
        cost_before=("cost_before", _known_sum), cost_after=("cost_after", _known_sum)).reset_index()
    for column in ("t_before", "t_after"):
        detail[column] = detail[column] * share / 1000
    for column in ("cost_before", "cost_after"):
        detail[column] = detail[column] * share
    detail["t_saved"] = detail["t_before"] - detail["t_after"]
    detail["cost_change"] = detail["cost_after"] - detail["cost_before"]
    detail = detail.sort_values("t_saved", ascending=False, kind="stable").reset_index(drop=True)
    costed = rows["cost_before"].notna() & rows["cost_after"].notna()
    return Scenario(
        name=name, description=description, shipments=float(len(rows)) * share,
        t_before=float(rows["kg_before"].sum()) * share / 1000, t_after=float(rows["kg_after"].sum()) * share / 1000,
        t_saved_low=float(rows["kg_saved_low"].sum()) * share / 1000, t_saved_high=float(rows["kg_saved_high"].sum()) * share / 1000,
        total_t=float(result["kg_co2e"].sum()) / 1000,
        cost_before=_sum(rows.loc[costed, "cost_before"], share), cost_after=_sum(rows.loc[costed, "cost_after"], share),
        transit_before=float(rows.loc[known, "transit_before"].mean()) if known.any() else float("nan"),
        transit_after=float(rows.loc[known, "transit_after"].mean()) if known.any() else float("nan"),
        detail=detail[["lane", "shipments", "t_before", "t_after", "t_saved", "cost_before", "cost_after", "cost_change"]])


def mode_shift(result: pd.DataFrame, factors: pd.DataFrame | None = None, from_mode: str = "truckload", to_mode: str = "intermodal",
               min_distance_km: float = 1200.0, share: float = 0.5, cost_change: float = -0.10, extra_transit_days: float = 2.0,
               lanes=None) -> Scenario:
    """Move a share of one mode's shipments to another mode on lanes long enough to qualify.

    A shipment qualifies when it is in ``from_mode`` and its distance is at least ``min_distance_km`` (and its
    lane is in ``lanes`` when given). The new distance is the old one scaled by the two modes' circuity; the
    new emissions use the ``to_mode`` factor. A shipment with a reported load factor keeps that loading in the
    new mode; the others are taken at the new mode's reference loading. ``cost_change`` is the relative change
    in freight cost per shifted shipment (-0.10 means 10% cheaper) and ``extra_transit_days`` the added days:
    both are assumptions to set, not estimates.
    """
    f = validate_factors(factors)
    for mode in (from_mode, to_mode):
        if mode not in f.index:
            raise ValueError(f"'{mode}' is not a mode in the factor table; choose from {', '.join(f.index)}")
    if from_mode == to_mode:
        raise ValueError("from_mode and to_mode must differ")
    if not 0 <= share <= 1:
        raise ValueError("share must be between 0 and 1")
    a, b = f.loc[from_mode], f.loc[to_mode]
    eligible = (result["mode"] == from_mode) & (result["distance_km_used"] >= min_distance_km)
    if lanes is not None:
        eligible &= result["lane"].isin(list(lanes))
    e = result[eligible]
    distance = e["distance_km_used"] * b["circuity"] / a["circuity"]
    loading = np.where(e["load_factor_source"] == "reported", b["reference_load_factor"] / e["load_factor_used"], 1.0)
    after = e["weight_kg_used"] / 1000 * distance * b["g_per_tkm"] / 1000 * loading
    rows = pd.DataFrame({
        "lane": e["lane"], "kg_before": e["kg_co2e"], "kg_after": after,
        "kg_saved_low": e["kg_co2e"] * a["g_per_tkm_low"] / a["g_per_tkm"] - after * b["g_per_tkm_high"] / b["g_per_tkm"],
        "kg_saved_high": e["kg_co2e"] * a["g_per_tkm_high"] / a["g_per_tkm"] - after * b["g_per_tkm_low"] / b["g_per_tkm"],
        "cost_before": e["freight_cost_usd"], "cost_after": e["freight_cost_usd"] * (1 + cost_change),
        "transit_before": e["transit_days"], "transit_after": e["transit_days"] + extra_transit_days})
    name = f"{MODE_LABELS[from_mode]} to {MODE_LABELS[to_mode].lower()}"
    description = (f"{share:.0%} of {MODE_LABELS[from_mode].lower()} shipments of {min_distance_km:,.0f} km or more move to "
                   f"{MODE_LABELS[to_mode].lower()}, assuming a freight cost change of {cost_change:+.0%} and {extra_transit_days:+g} days in transit.")
    return _build(name, description, result, rows, share)


def observed_truck_rate(result: pd.DataFrame) -> float:
    """Median truckload cost per km in the data (missing when no truckload shipment has a cost)."""
    truck = result[(result["mode"] == "truckload") & result["freight_cost_usd"].notna()]
    return float((truck["freight_cost_usd"] / truck["distance_km_used"]).median()) if len(truck) else float("nan")


def consolidate_ltl(result: pd.DataFrame, factors: pd.DataFrame | None = None, window_days: int = 7, min_fill: float = 0.5,
                    truck_payload_kg: float = 20000.0, truck_cost_per_km: float | None = None,
                    truck_km_per_day: float = 800.0) -> Scenario:
    """Pool LTL shipments on the same lane within a time window into truckloads.

    LTL shipments with the same origin and destination whose ship dates fall in the same ``window_days`` block
    are pooled. A pool is consolidated when it holds at least two shipments and its weight is at least
    ``min_fill`` of a truck's ``truck_payload_kg``. It then moves in as few trucks as carry the weight, at the
    truckload factor adjusted for how full those trucks are. Cost is trucks x distance x ``truck_cost_per_km``
    (default: the median truckload cost per km observed in the data). Each shipment waits for the last one in
    its pool and then takes distance / ``truck_km_per_day`` days, rounded up.
    """
    f = validate_factors(factors)
    if window_days < 1 or not 0 < min_fill <= 1 or truck_payload_kg <= 0:
        raise ValueError("window_days must be at least 1, min_fill between 0 and 1, and truck_payload_kg above 0")
    a, b = f.loc["ltl"], f.loc["truckload"]
    rate = observed_truck_rate(result) if truck_cost_per_km is None else float(truck_cost_per_km)
    ltl = result[result["mode"] == "ltl"].copy()
    ltl["_window"] = (ltl["ship_date"] - result["ship_date"].min().normalize()).dt.days // int(window_days)
    ltl["_distance"] = ltl["distance_km_used"] * b["circuity"] / a["circuity"]
    pools = ltl.groupby(["origin", "destination", "_window"], sort=False)
    pool_weight = pools["weight_kg_used"].transform("sum")
    e = ltl[(pools["shipment_id"].transform("count") >= 2) & (pool_weight >= min_fill * truck_payload_kg)].copy()
    pools = e.groupby(["origin", "destination", "_window"], sort=False)
    pool_weight = pools["weight_kg_used"].transform("sum")
    trucks = np.ceil(pool_weight / truck_payload_kg)
    fill = pool_weight / (trucks * truck_payload_kg)
    after = e["weight_kg_used"] / 1000 * e["_distance"] * b["g_per_tkm"] / 1000 * (b["reference_load_factor"] / fill)
    pool_distance = pools["_distance"].transform("mean")
    wait = (pools["ship_date"].transform("max") - e["ship_date"]).dt.days
    rows = pd.DataFrame({
        "lane": e["lane"], "kg_before": e["kg_co2e"], "kg_after": after,
        "kg_saved_low": e["kg_co2e"] * a["g_per_tkm_low"] / a["g_per_tkm"] - after * b["g_per_tkm_high"] / b["g_per_tkm"],
        "kg_saved_high": e["kg_co2e"] * a["g_per_tkm_high"] / a["g_per_tkm"] - after * b["g_per_tkm_low"] / b["g_per_tkm"],
        "cost_before": e["freight_cost_usd"], "cost_after": trucks * pool_distance * rate * e["weight_kg_used"] / pool_weight,
        "transit_before": e["transit_days"], "transit_after": wait + np.ceil(e["_distance"] / truck_km_per_day)})
    description = (f"LTL shipments on the same lane within {window_days} days are pooled into truckloads when the pool fills at least "
                   f"{min_fill:.0%} of a {truck_payload_kg / 1000:,.0f} t truck"
                   + (f", costed at ${rate:,.2f} per truck-km." if not np.isnan(rate) else "; no truckload cost is available."))
    scenario = _build("LTL consolidation into truckload", description, result, rows)
    scenario.notes = {"pools": int(pools.ngroups), "truck_cost_per_km": rate,
                      "trucks": int(trucks.groupby([e["origin"], e["destination"], e["_window"]]).first().sum()) if len(e) else 0}
    return scenario


def improve_load_factor(result: pd.DataFrame, factors: pd.DataFrame | None = None, target: float = 0.75, mode: str = "truckload",
                        hold_days: float = 1.0) -> Scenario:
    """Run fuller vehicles: the same freight in fewer runs.

    Shipments of ``mode`` with a reported load factor below ``target`` are treated as if their freight had
    moved in vehicles filled to ``target``. Emissions and freight cost both scale by load factor / target,
    because fewer vehicle runs carry the same tonne-km. ``hold_days`` is the assumed wait to build a fuller
    load. Shipments without a reported load factor are left alone. Nothing here checks that the freight can
    in fact be combined: a truck may be full by volume long before it is full by weight.
    """
    f = validate_factors(factors)
    if mode not in f.index:
        raise ValueError(f"'{mode}' is not a mode in the factor table; choose from {', '.join(f.index)}")
    if not 0 < target <= 1:
        raise ValueError("target must be above 0 and at most 1")
    a = f.loc[mode]
    e = result[(result["mode"] == mode) & (result["load_factor_source"] == "reported") & (result["load_factor_used"] < target)]
    ratio = e["load_factor_used"] / target
    saved = e["kg_co2e"] * (1 - ratio)
    rows = pd.DataFrame({
        "lane": e["lane"], "kg_before": e["kg_co2e"], "kg_after": e["kg_co2e"] * ratio,
        "kg_saved_low": saved * a["g_per_tkm_low"] / a["g_per_tkm"], "kg_saved_high": saved * a["g_per_tkm_high"] / a["g_per_tkm"],
        "cost_before": e["freight_cost_usd"], "cost_after": e["freight_cost_usd"] * ratio,
        "transit_before": e["transit_days"], "transit_after": e["transit_days"] + hold_days})
    description = (f"{MODE_LABELS[mode]} freight now moving in vehicles less than {target:.0%} full is combined until they are "
                   f"{target:.0%} full, with {hold_days:g} day(s) of waiting to build each load.")
    return _build(f"{MODE_LABELS[mode]} load factor to {target:.0%}", description, result, rows)


def default_scenarios(result: pd.DataFrame, factors: pd.DataFrame | None = None) -> list[Scenario]:
    """The three what-ifs with their default settings."""
    return [mode_shift(result, factors), consolidate_ltl(result, factors), improve_load_factor(result, factors)]


def compare(scenarios: list[Scenario]) -> pd.DataFrame:
    """One row per scenario: emissions saved, cost change and transit change side by side.

    The rows are separate what-ifs. Do not add them up: two of them act on the same truckload shipments.
    """
    return pd.DataFrame([s.summary() for s in scenarios], columns=SUMMARY_COLUMNS)
