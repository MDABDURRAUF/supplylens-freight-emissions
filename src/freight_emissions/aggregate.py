"""Totals, intensity, hotspots, data quality and progress against a reduction target.

Every function takes the table returned by ``calculate_emissions``. Totals are in tonnes of CO2e; intensity is
grams of CO2e per tonne-km.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .calculate import GRADES
from .data import MODE_LABELS

DIMENSIONS = ["mode", "lane", "carrier", "customer", "month", "origin", "destination", "data_quality"]
FILLED_GRADES = ("C", "D")


def totals(result: pd.DataFrame) -> dict:
    """Headline figures for a set of shipments: tonnes of CO2e with the low/high range, tonne-km and intensity."""
    kg, tkm = float(result["kg_co2e"].sum()), float(result["tonne_km"].sum())
    cost = result["freight_cost_usd"]
    return {"shipments": int(len(result)), "tonne_km": tkm, "t_co2e": kg / 1000, "t_co2e_low": float(result["kg_co2e_low"].sum()) / 1000,
            "t_co2e_high": float(result["kg_co2e_high"].sum()) / 1000, "g_per_tkm": kg * 1000 / tkm if tkm else float("nan"),
            "freight_cost_usd": float(cost.sum()) if cost.notna().any() else float("nan"),
            "first_date": result["ship_date"].min(), "last_date": result["ship_date"].max()}


def summarise(result: pd.DataFrame, by="mode") -> pd.DataFrame:
    """Emissions and intensity for each value of ``by`` (one of ``DIMENSIONS``, or a list of them).

    ``share`` is the group's share of all emissions in ``result``. ``share_on_defaults`` is the share of the
    group's own emissions that comes from shipments graded C or D (a filled-in weight or a default distance).
    The low/high range of a group is the sum of its shipments' ranges, which assumes that the errors all fall
    the same way: it is an outer range, not a confidence interval.
    """
    keys = [by] if isinstance(by, str) else list(by)
    unknown = [k for k in keys if k not in result.columns]
    if unknown:
        raise ValueError(f"Cannot summarise by {', '.join(unknown)}; choose from {', '.join(DIMENSIONS)}")
    work = result[keys].copy()
    work["shipments"] = 1
    work["tonne_km"] = result["tonne_km"]
    for source, name in (("kg_co2e", "t_co2e"), ("kg_co2e_low", "t_co2e_low"), ("kg_co2e_high", "t_co2e_high")):
        work[name] = result[source] / 1000
    work["_filled"] = work["t_co2e"].where(result["data_quality"].isin(FILLED_GRADES), 0.0)
    work["freight_cost_usd"] = result["freight_cost_usd"].fillna(0.0)
    out = work.groupby(keys, sort=True).sum(numeric_only=True).reset_index()
    total = out["t_co2e"].sum()
    out["share"] = out["t_co2e"] / total if total else 0.0
    out["g_per_tkm"] = out["t_co2e"] * 1e6 / out["tonne_km"]
    out["share_on_defaults"] = (out["_filled"] / out["t_co2e"]).fillna(0.0)
    columns = keys + ["shipments", "tonne_km", "t_co2e", "t_co2e_low", "t_co2e_high", "share", "g_per_tkm", "share_on_defaults", "freight_cost_usd"]
    out = out[columns]
    if not set(keys) & {"month", "data_quality"}:
        out = out.sort_values("t_co2e", ascending=False, kind="stable")
    return out.reset_index(drop=True)


def hotspots(result: pd.DataFrame, by: str = "lane", top: int = 10) -> pd.DataFrame:
    """The ``top`` lanes, carriers, customers or modes by emissions, with their cumulative share of the total."""
    table = summarise(result, by).sort_values("t_co2e", ascending=False, kind="stable").reset_index(drop=True)
    table.insert(0, "rank", np.arange(1, len(table) + 1))
    table["cumulative_share"] = table["share"].cumsum()
    return table.head(top) if top else table


def data_quality(result: pd.DataFrame) -> pd.DataFrame:
    """Shipments and emissions by data-quality grade, A (both inputs reported) to D (a table default)."""
    table = summarise(result, "data_quality").set_index("data_quality").reindex(list(GRADES)).reset_index()
    counts = ["shipments", "tonne_km", "t_co2e", "share"]
    table[counts] = table[counts].fillna(0.0)
    table["shipments"] = table["shipments"].astype(int)
    table.insert(1, "meaning", table["data_quality"].map(GRADES))
    table["share_of_shipments"] = table["shipments"] / len(result)
    return table[["data_quality", "meaning", "shipments", "share_of_shipments", "t_co2e", "share", "g_per_tkm"]]


def defaults_share(result: pd.DataFrame) -> dict:
    """How much of the total rests on values that were not reported, as shares of total emissions.

    ``filled_weight``: the weight was filled in. ``estimated_distance``: the distance came from the
    great-circle estimate. ``default_distance``: the distance came from the default table. ``graded_c_or_d``:
    a filled-in weight or a default distance (the headline figure). ``reference_load_factor_truckload``: share
    of truckload emissions calculated without a reported load factor.
    """
    kg = result["kg_co2e"]
    total = float(kg.sum())
    truck = result["mode"] == "truckload"
    truck_total = float(kg[truck].sum())

    def share(mask) -> float:
        return float(kg[mask].sum()) / total if total else 0.0

    return {"filled_weight": share(result["weight_source"] != "actual"),
            "estimated_distance": share(result["distance_source"] == "estimated"),
            "default_distance": share(result["distance_source"] == "default"),
            "graded_c_or_d": share(result["data_quality"].isin(FILLED_GRADES)),
            "graded_a": share(result["data_quality"] == "A"),
            "reference_load_factor_truckload": (float(kg[truck & (result["load_factor_source"] == "reference")].sum()) / truck_total
                                                if truck_total else 0.0)}


def monthly(result: pd.DataFrame) -> pd.DataFrame:
    """Emissions, tonne-km and intensity by calendar month, in order."""
    return summarise(result, "month")


def target_progress(result: pd.DataFrame, reduction: float = 0.10, metric: str = "intensity", baseline_months: int = 3,
                    target_month=None) -> dict:
    """Progress against a reduction target, with a straight-line trend.

    The baseline is the first ``baseline_months`` months; the target is the baseline less ``reduction``, to be
    reached by ``target_month`` (default: twelve months after the last month in the data). ``metric`` is
    ``intensity`` (g CO2e per tonne-km) or ``total`` (t CO2e a month). The trend is a least-squares line through
    the monthly values, extended to the target month. ``on_track`` says whether that line reaches the target.
    A straight line through a few months is a rough guide: it knows nothing about seasons or plans.
    """
    if metric not in ("intensity", "total"):
        raise ValueError("metric must be 'intensity' or 'total'")
    if not 0 < reduction < 1:
        raise ValueError("reduction must be between 0 and 1, for example 0.10 for 10%")
    table = monthly(result)
    if len(table) < baseline_months + 2:
        raise ValueError(f"A trend needs at least {baseline_months + 2} months of shipments; the data has {len(table)}")
    column = "g_per_tkm" if metric == "intensity" else "t_co2e"

    def level(rows: pd.DataFrame) -> float:
        return float(rows["t_co2e"].sum() * 1e6 / rows["tonne_km"].sum()) if metric == "intensity" else float(rows["t_co2e"].mean())

    months = pd.DatetimeIndex(table["month"])
    first, last = months[0], months[-1]
    target_month = (pd.Timestamp(target_month).to_period("M").to_timestamp() if target_month is not None
                    else last + pd.DateOffset(months=12))
    if target_month <= last:
        raise ValueError(f"The target month must be after {last:%B %Y}, the last month in the data")
    position = np.array([(m.year - first.year) * 12 + m.month - first.month for m in months], dtype=float)
    slope, intercept = np.polyfit(position, table[column].to_numpy(dtype=float), 1)
    steps = (target_month.year - first.year) * 12 + target_month.month - first.month
    baseline, latest = level(table.head(baseline_months)), level(table.tail(baseline_months))
    target = baseline * (1 - reduction)
    projected = float(intercept + slope * steps)
    return {"metric": metric, "unit": "g CO2e per tonne-km" if metric == "intensity" else "t CO2e a month", "reduction": reduction,
            "baseline_months": baseline_months, "baseline": baseline, "target": target, "latest": latest,
            "change": latest / baseline - 1, "slope_per_month": float(slope), "months": int(len(table)),
            "target_month": target_month, "projected": projected, "gap": projected - target, "on_track": bool(projected <= target),
            "required_slope_per_month": (target - latest) / max(steps - position[-1], 1.0), "monthly": table}


def target_sentence(progress: dict) -> str:
    """The target position in one or two sentences."""
    p = progress
    what = "Intensity" if p["metric"] == "intensity" else "Monthly emissions"
    number = (lambda v: f"{v:,.1f}") if p["metric"] == "intensity" else (lambda v: f"{v:,.0f}")
    verdict = "reaches" if p["on_track"] else "does not reach"
    return (f"{what} averaged {number(p['baseline'])} {p['unit']} in the first {p['baseline_months']} months and "
            f"{number(p['latest'])} in the last {p['baseline_months']} ({p['change']:+.1%}). The target is {number(p['target'])} "
            f"({p['reduction']:.0%} below the baseline) by {p['target_month']:%B %Y}. A straight line through the {p['months']} months "
            f"changes by {p['slope_per_month']:+.2f} a month and {verdict} the target: it gives {number(p['projected'])} in that month.")


def headline(result: pd.DataFrame) -> str:
    """The whole picture in three sentences."""
    t, share = totals(result), defaults_share(result)
    top = summarise(result, "mode").iloc[0]
    moved = f"{t['tonne_km'] / 1e6:,.1f} million" if t["tonne_km"] >= 1e6 else f"{t['tonne_km']:,.0f}"
    return (f"{t['shipments']:,} shipments from {t['first_date']:%B %Y} to {t['last_date']:%B %Y} moved {moved} "
            f"tonne-km and emitted an estimated {t['t_co2e']:,.0f} t CO2e (range {t['t_co2e_low']:,.0f} to {t['t_co2e_high']:,.0f}), "
            f"or {t['g_per_tkm']:,.0f} g per tonne-km. {MODE_LABELS.get(top['mode'], top['mode'])} accounts for {top['share']:.0%} of it. "
            f"{share['graded_c_or_d']:.0%} of the total rests on a filled-in weight or a default distance.")
