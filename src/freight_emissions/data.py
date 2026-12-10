"""Shipment records: the expected table, validation, and a small table of US metro coordinates.

One table describes the freight: one row per shipment, with its date, mode, origin and destination. Weight
and distance are optional because real records have gaps; ``calculate_emissions`` fills them and records how.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

MODES = ["truckload", "ltl", "intermodal", "air", "ocean", "parcel"]
MODE_LABELS = {"truckload": "Truckload", "ltl": "LTL", "intermodal": "Intermodal rail", "air": "Air", "ocean": "Ocean",
               "parcel": "Parcel"}
MODE_ALIASES = {"tl": "truckload", "ftl": "truckload", "truck": "truckload", "full truckload": "truckload",
                "less than truckload": "ltl", "less-than-truckload": "ltl", "rail": "intermodal", "intermodal rail": "intermodal",
                "imdl": "intermodal", "air freight": "air", "sea": "ocean", "water": "ocean", "ocean freight": "ocean",
                "small parcel": "parcel", "package": "parcel"}

SHIPMENT_REQUIRED = ["shipment_id", "ship_date", "mode", "origin", "destination"]
SHIPMENT_TEXT = ["carrier", "customer"]
SHIPMENT_NUMERIC = ["weight_kg", "distance_km", "freight_cost_usd", "transit_days", "load_factor", "empty_running",
                    "origin_lat", "origin_lon", "dest_lat", "dest_lon"]
SHIPMENT_COLUMNS = SHIPMENT_REQUIRED + SHIPMENT_TEXT + SHIPMENT_NUMERIC
KG_PER_LB = 0.45359237
KM_PER_MILE = 1.609344
EARTH_RADIUS_KM = 6371.0
UNKNOWN = "Unknown"

# Approximate city-centre coordinates (latitude, longitude) used to estimate a distance when a shipment has
# none. A place that is not listed here needs a reported distance or its own coordinate columns.
METROS = {
    "Allentown, PA": (40.60, -75.47), "Anchorage, AK": (61.22, -149.90), "Atlanta, GA": (33.75, -84.39),
    "Boston, MA": (42.36, -71.06), "Charlotte, NC": (35.23, -80.84), "Chicago, IL": (41.88, -87.63),
    "Cincinnati, OH": (39.10, -84.51), "Cleveland, OH": (41.50, -81.69), "Columbus, OH": (39.96, -83.00),
    "Dallas, TX": (32.78, -96.80), "Denver, CO": (39.74, -104.99), "Detroit, MI": (42.33, -83.05),
    "Honolulu, HI": (21.31, -157.86), "Houston, TX": (29.76, -95.37), "Indianapolis, IN": (39.77, -86.16),
    "Jacksonville, FL": (30.33, -81.66), "Kansas City, MO": (39.10, -94.58), "Las Vegas, NV": (36.17, -115.14),
    "Los Angeles, CA": (34.05, -118.24), "Memphis, TN": (35.15, -90.05), "Miami, FL": (25.76, -80.19),
    "Minneapolis, MN": (44.98, -93.27), "Nashville, TN": (36.16, -86.78), "New York, NY": (40.71, -74.01),
    "Orlando, FL": (28.54, -81.38), "Philadelphia, PA": (39.95, -75.17), "Phoenix, AZ": (33.45, -112.07),
    "Pittsburgh, PA": (40.44, -80.00), "Portland, OR": (45.52, -122.68), "Reno, NV": (39.53, -119.81),
    "Salt Lake City, UT": (40.76, -111.89), "San Antonio, TX": (29.42, -98.49), "San Francisco, CA": (37.77, -122.42),
    "San Juan, PR": (18.47, -66.11), "Seattle, WA": (47.61, -122.33), "St. Louis, MO": (38.63, -90.20),
}
_METRO_KEYS = {" ".join(name.lower().split()): xy for name, xy in METROS.items()}


class SchemaError(ValueError):
    """Raised when a shipment table or a factor table does not match the expected layout."""


def great_circle_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km between two points given in degrees (haversine; arrays or numbers)."""
    lat1, lon1, lat2, lon2 = (np.radians(np.asarray(v, dtype=float)) for v in (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def metro_coordinates(places: pd.Series) -> pd.DataFrame:
    """Latitude and longitude for each place name found in ``METROS`` (case-insensitive); missing where unknown."""
    keys = places.astype(str).str.lower().str.split().str.join(" ")
    found = [_METRO_KEYS.get(k, (np.nan, np.nan)) for k in keys]
    return pd.DataFrame(found, columns=["lat", "lon"], index=places.index, dtype=float)


def _text(s: pd.Series) -> pd.Series:
    """Trimmed text with blanks for missing values."""
    return s.where(s.notna(), "").astype(str).str.strip()


def _number(df: pd.DataFrame, column: str, problems: list[str]) -> pd.Series:
    """A numeric column; blanks stay missing, anything else unreadable is reported."""
    raw = df[column]
    values = pd.to_numeric(raw, errors="coerce")
    blank = raw.isna() | (_text(raw) == "")
    unreadable = int((values.isna() & ~blank).sum())
    if unreadable:
        problems.append(f"{unreadable} value(s) in '{column}' are not numbers")
    return values.astype(float)


def validate_shipments(shipments: pd.DataFrame) -> pd.DataFrame:
    """Check a shipment table and return a clean copy with every expected column.

    Required: ``shipment_id``, ``ship_date``, ``mode``, ``origin``, ``destination``. Everything else is optional
    and is added as missing when absent. ``weight_lb`` and ``distance_miles`` are converted when the metric
    column is absent or blank. Mode names are lower-cased and common aliases (TL, FTL, rail, sea ...) mapped
    to the six modes. Problems are collected and raised together as a ``SchemaError``; no row is dropped.
    """
    if not isinstance(shipments, pd.DataFrame):
        raise SchemaError("shipments must be a pandas DataFrame")
    df = shipments.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [c for c in SHIPMENT_REQUIRED if c not in df.columns]
    if missing:
        raise SchemaError(f"shipments is missing required column(s): {', '.join(missing)}. Found: {', '.join(df.columns)}")
    if df.empty:
        raise SchemaError("shipments has no rows")
    df = df.reset_index(drop=True)
    problems: list[str] = []

    df["shipment_id"] = _text(df["shipment_id"])
    if (df["shipment_id"] == "").any():
        problems.append(f"{int((df['shipment_id'] == '').sum())} row(s) have no shipment_id")
    duplicated = int(df["shipment_id"].duplicated().sum())
    if duplicated:
        problems.append(f"{duplicated} duplicated shipment_id value(s)")

    dates = pd.to_datetime(df["ship_date"], errors="coerce")
    if dates.isna().any():
        problems.append(f"{int(dates.isna().sum())} ship_date value(s) are missing or not dates")
    df["ship_date"] = dates

    mode = _text(df["mode"]).str.lower()
    mode = mode.map(lambda m: MODE_ALIASES.get(m, m))
    unknown = mode[~mode.isin(MODES)]
    if len(unknown):
        counts = ", ".join(f"'{name}' ({n})" for name, n in unknown.value_counts().head(5).items())
        problems.append(f"{len(unknown)} row(s) have an unknown mode: {counts}; expected one of {', '.join(MODES)}")
    df["mode"] = mode

    for column in ("origin", "destination"):
        df[column] = _text(df[column])
        if (df[column] == "").any():
            problems.append(f"{int((df[column] == '').sum())} row(s) have no {column}")
    for column in SHIPMENT_TEXT:
        df[column] = _text(df[column]).replace("", UNKNOWN) if column in df.columns else UNKNOWN

    for metric, imperial, rate in (("weight_kg", "weight_lb", KG_PER_LB), ("distance_km", "distance_miles", KM_PER_MILE)):
        if imperial in df.columns:
            converted = _number(df, imperial, problems) * rate
            df[metric] = _number(df, metric, problems).fillna(converted) if metric in df.columns else converted
    for column in SHIPMENT_NUMERIC:
        df[column] = _number(df, column, problems) if column in df.columns else np.nan

    def check(column: str, bad: pd.Series, rule: str) -> None:
        if bad.any():
            problems.append(f"{int(bad.sum())} value(s) in '{column}' are {rule}")

    check("weight_kg", df["weight_kg"] <= 0, "zero or negative")
    check("distance_km", df["distance_km"] <= 0, "zero or negative")
    check("freight_cost_usd", df["freight_cost_usd"] < 0, "negative")
    check("transit_days", df["transit_days"] < 0, "negative")
    check("load_factor", (df["load_factor"] <= 0) | (df["load_factor"] > 1), "outside 0 to 1 (a share of capacity, above 0)")
    check("empty_running", (df["empty_running"] < 0) | (df["empty_running"] >= 1), "outside 0 to 1 (a share of distance, below 1)")
    check("origin_lat", df["origin_lat"].abs() > 90, "not a latitude")
    check("dest_lat", df["dest_lat"].abs() > 90, "not a latitude")
    check("origin_lon", df["origin_lon"].abs() > 180, "not a longitude")
    check("dest_lon", df["dest_lon"].abs() > 180, "not a longitude")
    if problems:
        raise SchemaError("shipments: " + "; ".join(problems))
    extra = [c for c in df.columns if c not in SHIPMENT_COLUMNS and c not in ("weight_lb", "distance_miles")]
    return df[SHIPMENT_COLUMNS + extra]


def load_shipments(path) -> pd.DataFrame:
    """Read a shipment CSV file and validate it."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"No shipment file at {path}")
    return validate_shipments(pd.read_csv(path, dtype={"shipment_id": str}))


def save_shipments(shipments: pd.DataFrame, path) -> Path:
    """Write a shipment table as CSV with dates as YYYY-MM-DD, leaving out columns that are entirely empty."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = shipments.copy()
    out["ship_date"] = pd.to_datetime(out["ship_date"]).dt.strftime("%Y-%m-%d")
    keep = [c for c in out.columns if c in SHIPMENT_REQUIRED or out[c].notna().any()]
    out[keep].to_csv(path, index=False)
    return path
