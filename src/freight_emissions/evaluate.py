"""How far the estimate lands from a known truth. Only possible on simulated data, where the truth is known.

``generate_sample_data(with_truth=True)`` returns the emissions the simulation actually drew for every
shipment. These functions compare the calculation with that: overall, by data-quality grade, and how often
the low/high range contains the truth. On real shipments there is no truth table and none of this applies.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .aggregate import FILLED_GRADES, defaults_share
from .calculate import GRADES, Rules, calculate_emissions
from .simulate import generate_sample_data


def compare_to_truth(result: pd.DataFrame, truth: pd.DataFrame) -> pd.DataFrame:
    """The calculated table with the true weight, distance and emissions joined on, and each shipment's error."""
    missing = sorted(set(result["shipment_id"]) - set(truth["shipment_id"]))
    if missing:
        raise ValueError(f"{len(missing)} shipment(s) have no row in the truth table, for example {missing[0]}")
    both = result.merge(truth, on="shipment_id", how="left", validate="one_to_one")
    both["error"] = both["kg_co2e"] / both["true_kg_co2e"] - 1
    both["in_range"] = (both["kg_co2e_low"] <= both["true_kg_co2e"]) & (both["true_kg_co2e"] <= both["kg_co2e_high"])
    return both


def _row(name: str, rows: pd.DataFrame) -> dict:
    if rows.empty:
        return {"group": name, "shipments": 0}
    estimated, true = rows["kg_co2e"].sum() / 1000, rows["true_kg_co2e"].sum() / 1000
    return {"group": name, "shipments": len(rows), "t_estimated": estimated, "t_true": true, "error": estimated / true - 1,
            "tonne_km_error": rows["tonne_km"].sum() / rows["true_tonne_km"].sum() - 1,
            "median_abs_error": float(rows["error"].abs().median()), "in_range": float(rows["in_range"].mean())}


def accuracy(result: pd.DataFrame, truth: pd.DataFrame) -> pd.DataFrame:
    """Estimate against truth: for all shipments, for each data-quality grade, and for grades C and D together.

    ``error`` is the group's estimated total over its true total, less one (+0.05 means 5% too high).
    ``tonne_km_error`` is the same for tonne-km, which isolates the effect of filled-in weights and distances
    from that of the factors. ``median_abs_error`` is the typical error of a single shipment, and ``in_range``
    the share of shipments whose low/high range contains the true value.
    """
    both = compare_to_truth(result, truth)
    rows = [_row("All shipments", both)]
    rows += [_row(f"Grade {g}", both[both["data_quality"] == g]) for g in GRADES]
    rows.append(_row("Grades C and D", both[both["data_quality"].isin(FILLED_GRADES)]))
    table = pd.DataFrame(rows)
    table["shipments"] = table["shipments"].astype(int)
    return table


def coverage(result: pd.DataFrame, truth: pd.DataFrame) -> dict:
    """How often the low/high range contains the truth: per shipment, per mode and month, per lane, and overall."""
    both = compare_to_truth(result, truth)

    def groups(keys) -> float:
        g = both.groupby(keys)[["kg_co2e_low", "kg_co2e_high", "true_kg_co2e"]].sum()
        return float(((g["kg_co2e_low"] <= g["true_kg_co2e"]) & (g["true_kg_co2e"] <= g["kg_co2e_high"])).mean())

    total = both[["kg_co2e_low", "kg_co2e_high", "true_kg_co2e"]].sum()
    return {"shipments": float(both["in_range"].mean()), "mode_months": groups(["mode", "month"]), "modes": groups(["mode"]),
            "lanes": groups(["lane"]), "total": bool(total["kg_co2e_low"] <= total["true_kg_co2e"] <= total["kg_co2e_high"])}


def by_mode(result: pd.DataFrame, truth: pd.DataFrame) -> pd.DataFrame:
    """Estimated against true emissions for each mode, and whether the mode's range contains the truth."""
    both = compare_to_truth(result, truth)
    g = both.groupby("mode")[["kg_co2e", "kg_co2e_low", "kg_co2e_high", "true_kg_co2e"]].sum() / 1000
    out = pd.DataFrame({"t_estimated": g["kg_co2e"], "t_low": g["kg_co2e_low"], "t_high": g["kg_co2e_high"], "t_true": g["true_kg_co2e"]})
    out["error"] = out["t_estimated"] / out["t_true"] - 1
    out["in_range"] = (out["t_low"] <= out["t_true"]) & (out["t_true"] <= out["t_high"])
    return out.sort_values("t_true", ascending=False).reset_index()


def summary(seed: int = 9, factors: pd.DataFrame | None = None, rules: Rules | None = None, **sample_options) -> dict:
    """Simulate one year with ``seed``, calculate, and return the headline accuracy figures."""
    shipments, truth = generate_sample_data(seed=seed, with_truth=True, **sample_options)
    result = calculate_emissions(shipments, factors, rules)
    table = accuracy(result, truth).set_index("group")
    both = compare_to_truth(result, truth)
    reported = _row("reported", both[~both["data_quality"].isin(FILLED_GRADES)])
    everything, filled = table.loc["All shipments"], table.loc["Grades C and D"]
    cover = coverage(result, truth)
    return {"seed": seed, "shipments": int(everything["shipments"]), "t_true": float(everything["t_true"]),
            "t_estimated": float(everything["t_estimated"]), "t_low": float(result["kg_co2e_low"].sum() / 1000),
            "t_high": float(result["kg_co2e_high"].sum() / 1000), "total_error": float(everything["error"]),
            "tonne_km_error": float(everything["tonne_km_error"]), "median_abs_error": float(everything["median_abs_error"]),
            "error_reported": float(reported["error"]), "filled_shipments": int(filled["shipments"]),
            "error_filled": float(filled["error"]), "tonne_km_error_filled": float(filled["tonne_km_error"]),
            "median_abs_error_filled": float(filled["median_abs_error"]), "share_filled": defaults_share(result)["graded_c_or_d"],
            "shipment_coverage": cover["shipments"], "shipment_coverage_filled": float(filled["in_range"]),
            "mode_month_coverage": cover["mode_months"], "mode_coverage": cover["modes"], "total_in_range": cover["total"]}


def seed_check(seeds=range(1, 11), **sample_options) -> pd.DataFrame:
    """Repeat ``summary`` on freshly simulated years to see how much the headline figures move.

    One row per seed. Each seed draws its own customers, lanes, shipments, data gaps and true factors, so the
    spread of ``total_error`` shows how far a set of default factors can sit from the truth in this
    simulation, and ``total_in_range`` how often the low/high range on the total contains it.
    Applies to the simulated data only.
    """
    return pd.DataFrame([summary(seed, **sample_options) for seed in seeds])


def seed_check_text(table: pd.DataFrame) -> str:
    """The seed check in two sentences."""
    error, filled = table["total_error"], table["error_filled"]
    return (f"Across {len(table)} simulated years the total was off by {error.abs().mean():.1%} on average (from {error.min():+.1%} to "
            f"{error.max():+.1%}), and the low/high range contained the true total in {int(table['total_in_range'].sum())} of {len(table)}. "
            f"Shipments with a filled-in weight or default distance were off by {filled.abs().mean():.1%} in total on average "
            f"(from {filled.min():+.1%} to {filled.max():+.1%}); a single one of them was typically off by "
            f"{table['median_abs_error_filled'].mean():.0%}. The range contained the truth for {table['shipment_coverage'].mean():.0%} of "
            f"shipments and {np.mean(table['mode_month_coverage']):.0%} of mode-months.")
