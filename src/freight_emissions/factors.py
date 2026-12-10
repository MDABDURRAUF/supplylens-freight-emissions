"""Emission factors: an ILLUSTRATIVE default table, and loading your own.

The numbers in ``ILLUSTRATIVE_FACTORS`` are round placeholders of a plausible order of magnitude, written for
this project so that the code runs end to end. They are not the published values of any agency, standard or
reporting programme. Before reporting anything, replace them with the factors published by the programme you
report under (``freight-emissions factors --out my_factors.csv``, edit, then pass ``--factors``).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .data import MODES, SchemaError

FACTOR_REQUIRED = ["mode", "g_per_tkm", "g_per_tkm_low", "g_per_tkm_high"]
FACTOR_OPTIONAL = ["reference_load_factor", "reference_empty_running", "circuity", "default_weight_kg", "default_distance_km"]
FACTOR_COLUMNS = FACTOR_REQUIRED + FACTOR_OPTIONAL
FACTOR_NOTE = ("The emission factors are illustrative placeholders, not the published values of any agency, standard or "
               "reporting programme. Replace them with the factors of the programme you report under.")
NOT_CERTIFIED = ("These figures are estimates from shipment records and a factor table. They are not a certified or audited "
                 "emissions inventory.")

# mode: (g CO2e per tonne-km, low, high, reference load factor, reference empty running, circuity,
#        default shipment weight in kg, default distance in km). ILLUSTRATIVE PLACEHOLDERS: see the module note.
ILLUSTRATIVE_FACTORS = {
    "truckload": (70.0, 55.0, 90.0, 0.65, 0.17, 1.20, 13000.0, 900.0),
    "ltl": (120.0, 90.0, 160.0, 0.60, 0.10, 1.25, 700.0, 1000.0),
    "intermodal": (25.0, 18.0, 35.0, 0.70, 0.10, 1.30, 15000.0, 2200.0),
    "air": (800.0, 600.0, 1050.0, 0.65, 0.00, 1.05, 300.0, 2500.0),
    "ocean": (15.0, 9.0, 24.0, 0.70, 0.00, 1.15, 12000.0, 4500.0),
    "parcel": (350.0, 240.0, 500.0, 0.50, 0.10, 1.30, 8.0, 1200.0),
}


def default_factors() -> pd.DataFrame:
    """The illustrative factor table, one row per mode, indexed by mode.

    ``g_per_tkm`` is grams of CO2e per tonne-km with a low and a high value. The factor is taken to describe a
    vehicle loaded to ``reference_load_factor`` with ``reference_empty_running`` of its distance run empty.
    ``circuity`` turns a great-circle distance into a route distance. ``default_weight_kg`` and
    ``default_distance_km`` are the last resort when a shipment has neither a value nor anything to estimate from.
    """
    table = pd.DataFrame.from_dict(ILLUSTRATIVE_FACTORS, orient="index", columns=FACTOR_COLUMNS[1:])
    table.index.name = "mode"
    return table.loc[MODES]


def validate_factors(factors: pd.DataFrame | None = None) -> pd.DataFrame:
    """Check a factor table and return it indexed by mode; ``None`` gives the illustrative defaults.

    Needs ``mode``, ``g_per_tkm``, ``g_per_tkm_low`` and ``g_per_tkm_high``. The other columns are filled from
    the illustrative table when absent. A table need not list every mode, but ``calculate_emissions`` refuses
    shipments in a mode that it does not list.
    """
    if factors is None:
        return default_factors()
    if not isinstance(factors, pd.DataFrame):
        raise SchemaError("factors must be a pandas DataFrame")
    df = factors.copy()
    if "mode" not in df.columns and df.index.name == "mode":
        df = df.reset_index()
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [c for c in FACTOR_REQUIRED if c not in df.columns]
    if missing:
        raise SchemaError(f"factors is missing required column(s): {', '.join(missing)}")
    df["mode"] = df["mode"].astype(str).str.strip().str.lower()
    problems = []
    unknown = sorted(set(df["mode"]) - set(MODES))
    if unknown:
        problems.append(f"unknown mode(s) {', '.join(unknown)}; expected {', '.join(MODES)}")
    if df["mode"].duplicated().any():
        problems.append("a mode is listed more than once")
    if problems:
        raise SchemaError("factors: " + "; ".join(problems))
    df = df.set_index("mode")
    defaults = default_factors()
    for column in FACTOR_OPTIONAL:
        fallback = defaults[column].reindex(df.index)
        df[column] = pd.to_numeric(df[column], errors="coerce").fillna(fallback) if column in df.columns else fallback
    for column in FACTOR_REQUIRED[1:]:
        df[column] = pd.to_numeric(df[column], errors="coerce")
    df = df[FACTOR_COLUMNS[1:]].astype(float)
    if df[FACTOR_REQUIRED[1:]].isna().any().any() or (df[FACTOR_REQUIRED[1:]] <= 0).any().any():
        problems.append("every factor must be a number above zero")
    elif ((df["g_per_tkm_low"] > df["g_per_tkm"]) | (df["g_per_tkm"] > df["g_per_tkm_high"])).any():
        problems.append("each row needs g_per_tkm_low <= g_per_tkm <= g_per_tkm_high")
    if ((df["reference_load_factor"] <= 0) | (df["reference_load_factor"] > 1)).any():
        problems.append("reference_load_factor must be above 0 and at most 1")
    if ((df["reference_empty_running"] < 0) | (df["reference_empty_running"] >= 1)).any():
        problems.append("reference_empty_running must be at least 0 and below 1")
    if (df["circuity"] < 1).any():
        problems.append("circuity must be at least 1")
    if (df[["default_weight_kg", "default_distance_km"]] <= 0).any().any():
        problems.append("default_weight_kg and default_distance_km must be above zero")
    if problems:
        raise SchemaError("factors: " + "; ".join(problems))
    return df.loc[[m for m in MODES if m in df.index]]


def load_factors(path) -> pd.DataFrame:
    """Read a factor table from a CSV file and validate it."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"No factor file at {path}")
    return validate_factors(pd.read_csv(path))


def save_factors(factors: pd.DataFrame, path) -> Path:
    """Write a factor table as CSV, ready to edit and pass back in."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    validate_factors(factors).reset_index().to_csv(path, index=False)
    return path
