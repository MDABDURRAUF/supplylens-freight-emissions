from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import freight_emissions as fe
from freight_emissions import evaluate as ev
from freight_emissions.cli import main

APP = Path(__file__).resolve().parents[1] / "app.py"


@pytest.fixture(scope="module")
def sample():
    return fe.generate_sample_data(with_truth=True)


@pytest.fixture(scope="module")
def result(sample):
    return fe.calculate_emissions(sample[0])


def ship(sid, mode="truckload", weight=10000.0, distance=500.0, date="2025-03-03", origin="Columbus, OH", destination="Chicago, IL", **more):
    """One hand-made shipment. The defaults give 10 t x 500 km = 5,000 tonne-km by truckload."""
    return {"shipment_id": sid, "ship_date": date, "mode": mode, "origin": origin, "destination": destination, "weight_kg": weight,
            "distance_km": distance, **more}


def calc(rows, **kwargs):
    return fe.calculate_emissions(pd.DataFrame(rows), **kwargs).set_index("shipment_id")


# --------------------------------------------------------------------- data
def test_sample_data_is_reproducible_and_sensible(sample):
    shipments, truth = sample
    again, truth_again = fe.generate_sample_data(with_truth=True)
    pd.testing.assert_frame_equal(shipments, again)
    pd.testing.assert_frame_equal(truth, truth_again)
    pd.testing.assert_frame_equal(shipments, fe.generate_sample_data())  # the truth is optional
    other = fe.generate_sample_data(seed=2)
    assert not shipments["weight_kg"].equals(other["weight_kg"])
    assert len(shipments) == 4000 and shipments["shipment_id"].is_unique and list(truth["shipment_id"]) == list(shipments["shipment_id"])
    assert set(shipments["mode"]) == set(fe.MODES)
    assert shipments["ship_date"].min() >= pd.Timestamp("2025-01-01") and shipments["ship_date"].max() <= pd.Timestamp("2025-12-31")
    assert shipments["ship_date"].dt.month.nunique() == 12
    assert shipments["carrier"].str.fullmatch(r"Carrier [A-Z]").all() and shipments["customer"].str.fullmatch(r"Customer \d\d").all()
    # the gaps the data-quality logic has to deal with
    assert 0.03 < shipments["weight_kg"].isna().mean() < 0.30 and 0.20 < shipments["distance_km"].isna().mean() < 0.80
    assert not set(shipments["destination"]) <= set(fe.METROS)  # some places are not in the metro table
    assert shipments.loc[shipments["mode"] != "truckload", "load_factor"].isna().all()
    assert shipments.loc[shipments["mode"] == "truckload", "load_factor"].notna().mean() > 0.6
    assert (truth[["true_weight_kg", "true_distance_km", "true_kg_co2e"]] > 0).all().all()
    assert len(fe.generate_sample_data(seed=3, n_shipments=250)) == 250


def test_validation_reports_problems():
    with pytest.raises(fe.SchemaError, match="missing required column.*ship_date, mode"):
        fe.validate_shipments(pd.DataFrame({"shipment_id": ["1"], "origin": ["a"], "destination": ["b"]}))
    with pytest.raises(fe.SchemaError, match="no rows"):
        fe.validate_shipments(pd.DataFrame(columns=["shipment_id", "ship_date", "mode", "origin", "destination"]))
    with pytest.raises(fe.SchemaError, match="DataFrame"):
        fe.validate_shipments([1, 2, 3])
    bad = pd.DataFrame([
        ship("1", mode="teleport"), ship("1", date="not a date"), ship("3", weight=-5.0), ship("4", distance=0.0),
        ship("5", load_factor=1.4), ship("6", empty_running=1.0), ship("7", weight="heavy"), ship("8", destination="")])
    with pytest.raises(fe.SchemaError) as error:
        fe.validate_shipments(bad)
    message = str(error.value)
    for needle in ("1 duplicated shipment_id", "1 ship_date value(s) are missing or not dates", "unknown mode: 'teleport' (1)",
                   "1 value(s) in 'weight_kg' are zero or negative", "1 value(s) in 'distance_km' are zero or negative",
                   "'load_factor' are outside 0 to 1", "'empty_running' are outside 0 to 1", "'weight_kg' are not numbers",
                   "1 row(s) have no destination"):
        assert needle in message, needle


def test_validation_normalises_modes_units_and_optional_columns():
    raw = pd.DataFrame({" Shipment_ID ": [101, 102, 103, 104], "ship_date": ["2025-01-05", "2025-01-06", "2025-01-07", "2025-01-08"],
                        "MODE": ["FTL", " Rail ", "Sea", "ltl"], "origin": ["Dallas, TX"] * 4, "destination": [" Denver, CO "] * 4,
                        "weight_lb": [22046.23, None, 1000, 500], "distance_miles": [100, 200, None, 50], "carrier": ["X", None, "", "Y"],
                        "note": ["kept", "", "", ""]})
    clean = fe.validate_shipments(raw)
    assert list(clean["mode"]) == ["truckload", "intermodal", "ocean", "ltl"]
    assert list(clean["shipment_id"]) == ["101", "102", "103", "104"] and list(clean["destination"]) == ["Denver, CO"] * 4
    assert clean["weight_kg"].iloc[0] == pytest.approx(10000.0, abs=0.01) and np.isnan(clean["weight_kg"].iloc[1])
    assert clean["distance_km"].iloc[0] == pytest.approx(160.9344) and np.isnan(clean["distance_km"].iloc[2])
    assert list(clean["carrier"]) == ["X", "Unknown", "Unknown", "Y"] and list(clean["customer"]) == ["Unknown"] * 4
    assert clean["load_factor"].isna().all() and "note" in clean.columns and "weight_lb" not in clean.columns
    assert pd.api.types.is_datetime64_any_dtype(clean["ship_date"])
    pd.testing.assert_frame_equal(fe.validate_shipments(clean), clean)  # validating twice changes nothing


def test_save_and_load_round_trip(tmp_path, sample):
    path = fe.save_shipments(sample[0], tmp_path / "nested" / "shipments.csv")
    loaded = fe.load_shipments(path)
    assert "origin_lat" not in pd.read_csv(path).columns  # empty columns are not written
    pd.testing.assert_frame_equal(loaded, sample[0], check_dtype=False)
    with pytest.raises(FileNotFoundError):
        fe.load_shipments(tmp_path / "missing.csv")


def test_great_circle_distance_by_hand():
    assert fe.great_circle_km(0, 0, 0, 1) == pytest.approx(2 * np.pi * 6371 / 360)  # one degree along the equator: 111.19 km
    assert fe.great_circle_km(0, 0, 90, 0) == pytest.approx(np.pi * 6371 / 2)  # equator to pole: a quarter of the way round
    assert fe.great_circle_km(40.0, -80.0, 40.0, -80.0) == 0
    new_york, los_angeles = fe.METROS["New York, NY"], fe.METROS["Los Angeles, CA"]
    assert fe.great_circle_km(*new_york, *los_angeles) == pytest.approx(3936, rel=0.01)
    assert len(fe.METROS) == 36 and all(-90 <= lat <= 90 and -180 <= lon <= 180 for lat, lon in fe.METROS.values())


# -------------------------------------------------------------- calculation
def test_emissions_match_hand_worked_numbers():
    r = calc([ship("TL"), ship("LTL", "ltl", 500.0, 1000.0), ship("RAIL", "intermodal", 16000.0, 2500.0), ship("AIR", "air", 100.0, 2000.0),
              ship("SEA", "ocean", 12000.0, 4000.0), ship("BOX", "parcel", 8.0, 1000.0)])
    # weight (t) x distance (km) x factor (g per tonne-km) / 1000
    expected = {"TL": 10 * 500 * 70 / 1000, "LTL": 0.5 * 1000 * 120 / 1000, "RAIL": 16 * 2500 * 25 / 1000, "AIR": 0.1 * 2000 * 800 / 1000,
                "SEA": 12 * 4000 * 15 / 1000, "BOX": 0.008 * 1000 * 350 / 1000}
    assert expected == {"TL": 350.0, "LTL": 60.0, "RAIL": 1000.0, "AIR": 160.0, "SEA": 720.0, "BOX": 2.8}
    for sid, kg in expected.items():
        assert r.loc[sid, "kg_co2e"] == pytest.approx(kg), sid
    assert r.loc["TL", "tonne_km"] == pytest.approx(5000) and r.loc["TL", "adjustment"] == pytest.approx(1.0)
    assert r.loc["TL", "kg_co2e_low"] == pytest.approx(10 * 500 * 55 / 1000) and r.loc["TL", "kg_co2e_high"] == pytest.approx(10 * 500 * 90 / 1000)
    assert r.loc["AIR", "kg_co2e_low"] == pytest.approx(120.0) and r.loc["AIR", "kg_co2e_high"] == pytest.approx(210.0)
    assert (r["data_quality"] == "A").all() and (r["weight_source"] == "actual").all() and (r["distance_source"] == "actual").all()
    assert r.loc["TL", "lane"] == "Columbus, OH -> Chicago, IL" and r.loc["TL", "month"] == pd.Timestamp("2025-03-01")


def test_load_factor_and_empty_running_adjustments_by_hand():
    r = calc([ship("plain"), ship("half", load_factor=0.5), ship("full", load_factor=1.0), ship("empty", empty_running=0.25),
              ship("both", load_factor=0.5, empty_running=0.25), ship("tiny", load_factor=0.02)])
    # the truckload factor assumes a 65% load factor and 17% empty running
    assert r.loc["plain", "kg_co2e"] == pytest.approx(350.0)
    assert r.loc["half", "kg_co2e"] == pytest.approx(350 * 0.65 / 0.5) == pytest.approx(455.0)
    assert r.loc["full", "kg_co2e"] == pytest.approx(350 * 0.65) == pytest.approx(227.5)
    assert r.loc["empty", "kg_co2e"] == pytest.approx(350 * 0.83 / 0.75) == pytest.approx(387.3333333)
    assert r.loc["both", "kg_co2e"] == pytest.approx(350 * 1.3 * 0.83 / 0.75)
    assert r.loc["tiny", "load_factor_used"] == pytest.approx(0.10) and r.loc["tiny", "kg_co2e"] == pytest.approx(350 * 6.5)  # floored at 10%
    assert list(r["load_factor_source"]) == ["reference", "reported", "reported", "reference", "reported", "reported"]
    assert r.loc["plain", "load_factor_used"] == 0.65 and r.loc["plain", "empty_running_used"] == 0.17
    assert r.loc["half", "kg_co2e_low"] == pytest.approx(455 * 55 / 70) and r.loc["half", "kg_co2e_high"] == pytest.approx(455 * 90 / 70)
    assert fe.Rules(min_load_factor=0.5).min_load_factor == 0.5
    floored = calc([ship("tiny", load_factor=0.02)], rules=fe.Rules(min_load_factor=0.5))
    assert floored.loc["tiny", "kg_co2e"] == pytest.approx(455.0)


def test_missing_weight_takes_the_mode_average_then_the_table_default():
    rows = [ship("a", "ltl", 400.0, 1000.0), ship("b", "ltl", 600.0, 1000.0), ship("c", "ltl", None, 1000.0), ship("d", "air", None, 2000.0)]
    r = calc(rows, rules=fe.Rules(min_reported_for_average=2))
    assert r.loc["c", "weight_kg_used"] == pytest.approx(500.0) and r.loc["c", "weight_source"] == "mode_average" and r.loc["c", "data_quality"] == "C"
    assert r.loc["c", "kg_co2e"] == pytest.approx(0.5 * 1000 * 120 / 1000) == pytest.approx(60.0)
    assert r.loc["c", "kg_co2e_low"] == pytest.approx(60 * 90 / 120 * 0.7) and r.loc["c", "kg_co2e_high"] == pytest.approx(60 * 160 / 120 * 1.3)
    # no other air shipment reports a weight: the table default of 300 kg, grade D, and a 50% margin
    assert r.loc["d", "weight_kg_used"] == 300.0 and r.loc["d", "weight_source"] == "default" and r.loc["d", "data_quality"] == "D"
    assert r.loc["d", "kg_co2e"] == pytest.approx(0.3 * 2000 * 800 / 1000) == pytest.approx(480.0)
    assert r.loc["d", "kg_co2e_low"] == pytest.approx(480 * 600 / 800 * 0.5) and r.loc["d", "kg_co2e_high"] == pytest.approx(480 * 1050 / 800 * 1.5)
    # with the default rule two reported weights are too few for an average
    strict = calc(rows)
    assert strict.loc["c", "weight_kg_used"] == 700.0 and strict.loc["c", "weight_source"] == "default" and strict.loc["c", "data_quality"] == "D"


def test_missing_distance_is_estimated_from_the_lane_then_defaulted():
    r = calc([ship("known", distance=None), ship("ltl", "ltl", 500.0, None), ship("nowhere", distance=None, destination="Smallville, KS"),
              ship("coords", distance=None, destination="Smallville, KS", dest_lat=41.88, dest_lon=-87.63),
              ship("same", distance=None, destination="Columbus, OH")])
    great_circle = fe.great_circle_km(39.96, -83.00, 41.88, -87.63)  # Columbus to Chicago
    assert great_circle == pytest.approx(444, abs=3)
    assert r.loc["known", "distance_km_used"] == pytest.approx(great_circle * 1.20) and r.loc["known", "distance_source"] == "estimated"
    assert r.loc["ltl", "distance_km_used"] == pytest.approx(great_circle * 1.25)  # each mode has its own circuity
    assert r.loc["known", "data_quality"] == "B"
    kg = 10 * great_circle * 1.20 * 70 / 1000
    assert r.loc["known", "kg_co2e"] == pytest.approx(kg)
    assert r.loc["known", "kg_co2e_low"] == pytest.approx(kg * 55 / 70 * 0.9) and r.loc["known", "kg_co2e_high"] == pytest.approx(kg * 90 / 70 * 1.1)
    # a place outside the metro table: the table default of 900 km for truckload, unless coordinates are supplied
    assert r.loc["nowhere", "distance_km_used"] == 900.0 and r.loc["nowhere", "distance_source"] == "default" and r.loc["nowhere", "data_quality"] == "D"
    assert r.loc["nowhere", "kg_co2e_low"] == pytest.approx(630 * 55 / 70 * 0.5) and r.loc["nowhere", "kg_co2e_high"] == pytest.approx(630 * 90 / 70 * 1.5)
    assert r.loc["coords", "distance_km_used"] == pytest.approx(great_circle * 1.20) and r.loc["coords", "distance_source"] == "estimated"
    assert r.loc["same", "distance_source"] == "default"  # origin and destination coincide, so there is nothing to estimate from
    wide = calc([ship("known", distance=None)], rules=fe.Rules(estimated_distance_margin=0.25))
    assert wide.loc["known", "kg_co2e_low"] == pytest.approx(kg * 55 / 70 * 0.75)


def test_grade_is_that_of_the_weaker_input():
    rows = [ship(f"r{i}", "ltl", 500.0, 800.0) for i in range(30)]  # enough reported weights for a mode average
    rows += [ship("A"), ship("B", distance=None), ship("C1", "ltl", None, 800.0), ship("C2", "ltl", None, None),
             ship("D1", destination="Smallville, KS", distance=None), ship("D2", "ltl", None, None, destination="Smallville, KS"),
             ship("D3", "air", None, 900.0)]
    r = calc(rows)
    assert r.loc[["A", "B", "C1", "C2", "D1", "D2", "D3"], "data_quality"].tolist() == ["A", "B", "C", "C", "D", "D", "D"]
    assert r.loc["C2", "weight_source"] == "mode_average" and r.loc["C2", "distance_source"] == "estimated"
    assert r.loc["D2", "weight_source"] == "mode_average" and r.loc["D2", "distance_source"] == "default"
    assert set(fe.GRADES) == {"A", "B", "C", "D"}
    # both margins widen the range of a shipment with two filled-in inputs
    c2 = r.loc["C2"]
    assert c2["kg_co2e_low"] == pytest.approx(c2["kg_co2e"] * 90 / 120 * 0.7 * 0.9) and c2["kg_co2e_high"] == pytest.approx(c2["kg_co2e"] * 160 / 120 * 1.3 * 1.1)


def test_custom_factors_and_factor_validation(tmp_path):
    table = fe.default_factors()
    assert list(table.index) == fe.MODES and table.loc["truckload", "g_per_tkm"] == 70.0
    assert ((table["g_per_tkm_low"] < table["g_per_tkm"]) & (table["g_per_tkm"] < table["g_per_tkm_high"])).all()
    assert "illustrative placeholders" in fe.FACTOR_NOTE and "not a certified or audited" in fe.NOT_CERTIFIED
    mine = pd.DataFrame({"mode": ["truckload", "ltl"], "g_per_tkm": [100.0, 150.0], "g_per_tkm_low": [80.0, 120.0], "g_per_tkm_high": [130.0, 200.0]})
    checked = fe.validate_factors(mine)
    assert checked.loc["truckload", "reference_load_factor"] == 0.65 and checked.loc["ltl", "circuity"] == 1.25  # optional columns are filled
    r = calc([ship("TL"), ship("LTL", "ltl", 500.0, 1000.0)], factors=mine)
    assert r.loc["TL", "kg_co2e"] == pytest.approx(500.0) and r.loc["TL", "kg_co2e_low"] == pytest.approx(400.0)
    assert r.loc["LTL", "kg_co2e"] == pytest.approx(75.0) and r.loc["LTL", "kg_co2e_high"] == pytest.approx(100.0)
    with pytest.raises(fe.SchemaError, match="no row for mode.*air"):
        calc([ship("AIR", "air", 100.0, 2000.0)], factors=mine)
    with pytest.raises(fe.SchemaError, match="missing required column.*g_per_tkm_low"):
        fe.validate_factors(mine.drop(columns=["g_per_tkm_low"]))
    with pytest.raises(fe.SchemaError, match="g_per_tkm_low <= g_per_tkm <= g_per_tkm_high"):
        fe.validate_factors(mine.assign(g_per_tkm_low=[120.0, 120.0]))
    with pytest.raises(fe.SchemaError, match="unknown mode.*hovercraft"):
        fe.validate_factors(mine.assign(mode=["truckload", "hovercraft"]))
    with pytest.raises(fe.SchemaError, match="above zero"):
        fe.validate_factors(mine.assign(g_per_tkm=[0.0, 150.0]))
    with pytest.raises(fe.SchemaError, match="more than once"):
        fe.validate_factors(mine.assign(mode=["ltl", "ltl"]))
    with pytest.raises(fe.SchemaError, match="reference_load_factor"):
        fe.validate_factors(mine.assign(reference_load_factor=[1.5, 0.6]))
    path = fe.save_factors(table, tmp_path / "factors.csv")
    pd.testing.assert_frame_equal(fe.load_factors(path), table)
    pd.testing.assert_frame_equal(fe.validate_factors(table), table)  # a table indexed by mode is accepted as it is


def test_range_contains_the_point_estimate(result):
    assert (result["kg_co2e"] > 0).all()
    assert (result["kg_co2e_low"] < result["kg_co2e"]).all() and (result["kg_co2e"] < result["kg_co2e_high"]).all()
    t = fe.totals(result)
    assert t["t_co2e_low"] < t["t_co2e"] < t["t_co2e_high"]
    for by in ("mode", "lane", "carrier", "month"):
        table = fe.summarise(result, by)
        assert (table["t_co2e_low"] < table["t_co2e"]).all() and (table["t_co2e"] < table["t_co2e_high"]).all()
    # with both inputs reported the range is exactly the factor range
    a = result[(result["data_quality"] == "A") & (result["mode"] == "ltl")]
    assert len(a) > 100
    np.testing.assert_allclose(a["kg_co2e_low"] / a["kg_co2e"], 90 / 120)
    np.testing.assert_allclose(a["kg_co2e_high"] / a["kg_co2e"], 160 / 120)
    # a filled-in input makes the range wider than that
    c = result[(result["data_quality"] == "C") & (result["mode"] == "ltl")]
    assert len(c) > 20 and (c["kg_co2e_low"] / c["kg_co2e"] < 90 / 120 - 0.01).all() and (c["kg_co2e_high"] / c["kg_co2e"] > 160 / 120 + 0.01).all()


def test_calculation_leaves_its_input_alone_and_explains_itself(sample, result):
    shipments = sample[0]
    before = shipments.copy()
    fe.calculate_emissions(shipments)
    pd.testing.assert_frame_equal(shipments, before)
    assert set(fe.RESULT_COLUMNS) <= set(result.columns) and set(fe.KEY_COLUMNS) <= set(result.columns) and len(result) == len(shipments)
    text = fe.explain_shipment(calc([ship("X1", load_factor=0.5)]).reset_index(), "X1")
    assert text.startswith("X1 (Truckload, Columbus, OH -> Chicago, IL): 10.000 t x 500 km = 5,000.0 tonne-km x 70 g per tonne-km x 1.300 (load factor 50%")
    assert "= 455.0 kg CO2e (range 357.5 to 585.0)" in text and "Weight: reported. Distance: reported. Data quality A" in text
    assert "the average reported weight of the mode" in fe.explain_shipment(result, result.loc[result["weight_source"] == "mode_average", "shipment_id"].iloc[0])
    with pytest.raises(ValueError, match="No shipment"):
        fe.explain_shipment(result, "nope")


# -------------------------------------------------------------- aggregation
def test_aggregation_totals_reconcile(result):
    t = fe.totals(result)
    assert t["shipments"] == 4000 and t["t_co2e"] == pytest.approx(result["kg_co2e"].sum() / 1000)
    assert t["g_per_tkm"] == pytest.approx(result["kg_co2e"].sum() * 1000 / result["tonne_km"].sum())
    for by in fe.DIMENSIONS + [["month", "mode"], ["carrier", "data_quality"]]:
        table = fe.summarise(result, by)
        assert table["shipments"].sum() == 4000, by
        assert table["tonne_km"].sum() == pytest.approx(t["tonne_km"]), by
        assert table["t_co2e"].sum() == pytest.approx(t["t_co2e"]), by
        assert table["t_co2e_low"].sum() == pytest.approx(t["t_co2e_low"]) and table["t_co2e_high"].sum() == pytest.approx(t["t_co2e_high"]), by
        assert table["share"].sum() == pytest.approx(1.0), by
        assert table["freight_cost_usd"].sum() == pytest.approx(t["freight_cost_usd"]), by
        np.testing.assert_allclose(table["g_per_tkm"], table["t_co2e"] * 1e6 / table["tonne_km"])
        assert table["share_on_defaults"].between(0, 1).all()
    months = fe.monthly(result)
    assert list(months["month"]) == list(pd.date_range("2025-01-01", periods=12, freq="MS"))
    assert fe.summarise(result, "lane")["t_co2e"].is_monotonic_decreasing
    with pytest.raises(ValueError, match="Cannot summarise by colour"):
        fe.summarise(result, "colour")
    text = fe.headline(result)
    assert text.startswith("4,000 shipments from January 2025 to December 2025") and f"{t['t_co2e']:,.0f} t CO2e" in text and "Truckload accounts for" in text


def test_summary_hotspots_and_data_quality_by_hand():
    r = fe.calculate_emissions(pd.DataFrame([
        ship("1", carrier="Carrier A"),                                               # 350 kg, grade A
        ship("2", carrier="Carrier A", destination="Smallville, KS", distance=None),  # 10 t x 900 km default: 630 kg, grade D
        ship("3", "air", 100.0, 2000.0, carrier="Carrier B"),                         # 160 kg, grade A
        ship("4", "ltl", 500.0, None, carrier="Carrier C")]))                         # distance estimated, grade B
    ltl_kg = 0.5 * fe.great_circle_km(39.96, -83.00, 41.88, -87.63) * 1.25 * 120 / 1000
    total = 350 + 630 + 160 + ltl_kg
    by_mode = fe.summarise(r, "mode").set_index("mode")
    assert list(by_mode.index) == ["truckload", "air", "ltl"]  # largest first
    assert by_mode.loc["truckload", "t_co2e"] == pytest.approx(0.98) and by_mode.loc["truckload", "shipments"] == 2
    assert by_mode.loc["truckload", "share"] == pytest.approx(980 / total)
    assert by_mode.loc["truckload", "g_per_tkm"] == pytest.approx(70.0) and by_mode.loc["air", "g_per_tkm"] == pytest.approx(800.0)
    assert by_mode.loc["truckload", "share_on_defaults"] == pytest.approx(630 / 980) and by_mode.loc["air", "share_on_defaults"] == 0
    assert by_mode.loc["truckload", "t_co2e_low"] == pytest.approx((275 + 630 * 55 / 70 * 0.5) / 1000)

    hot = fe.hotspots(r, "carrier", top=2)
    assert list(hot["carrier"]) == ["Carrier A", "Carrier B"] and list(hot["rank"]) == [1, 2]
    assert hot["cumulative_share"].tolist() == pytest.approx([980 / total, 1140 / total])
    everyone = fe.hotspots(r, "lane", top=0)
    assert len(everyone) == 2 and everyone["cumulative_share"].iloc[-1] == pytest.approx(1.0)

    quality = fe.data_quality(r).set_index("data_quality")
    assert list(quality.index) == ["A", "B", "C", "D"] and quality["shipments"].tolist() == [2, 1, 0, 1]
    assert quality.loc["A", "share"] == pytest.approx(510 / total) and quality.loc["D", "share"] == pytest.approx(630 / total)
    assert quality.loc["C", "t_co2e"] == 0 and quality["share_of_shipments"].tolist() == [0.5, 0.25, 0.0, 0.25]
    share = fe.defaults_share(r)
    assert share["graded_c_or_d"] == pytest.approx(630 / total) and share["default_distance"] == pytest.approx(630 / total)
    assert share["estimated_distance"] == pytest.approx(ltl_kg / total) and share["filled_weight"] == 0 and share["graded_a"] == pytest.approx(510 / total)
    assert share["reference_load_factor_truckload"] == 1.0


def test_hotspots_and_data_quality_on_the_sample(result):
    lanes = fe.hotspots(result, "lane", 10)
    assert len(lanes) == 10 and lanes["t_co2e"].is_monotonic_decreasing and lanes["cumulative_share"].is_monotonic_increasing
    assert 0.3 < lanes["cumulative_share"].iloc[-1] < 0.9  # a handful of lanes carry a large part of the total
    carriers = fe.hotspots(result, "carrier", 0)
    assert carriers["cumulative_share"].iloc[-1] == pytest.approx(1.0) and len(carriers) == result["carrier"].nunique()
    quality = fe.data_quality(result)
    assert (quality["shipments"] > 0).all() and quality["shipments"].sum() == 4000 and quality["share"].sum() == pytest.approx(1.0)
    share = fe.defaults_share(result)
    assert share["graded_c_or_d"] == pytest.approx(quality.set_index("data_quality").loc[["C", "D"], "share"].sum())
    assert 0.02 < share["graded_c_or_d"] < 0.30 and share["graded_a"] > 0.4 and 0 < share["reference_load_factor_truckload"] < 0.5


def test_target_progress_by_hand():
    # one truckload shipment a month, 500 km: 10, 9, 8, 7, 6 and 5 tonnes of freight give 0.35, 0.315 ... 0.175 t CO2e
    rows = [ship(f"m{i}", weight=(10 - i) * 1000.0, date=f"2025-{i + 1:02d}-10") for i in range(6)]
    r = fe.calculate_emissions(pd.DataFrame(rows))
    p = fe.target_progress(r, reduction=0.10, metric="total")
    assert p["baseline"] == pytest.approx(0.315) and p["target"] == pytest.approx(0.2835) and p["latest"] == pytest.approx(0.21)
    assert p["change"] == pytest.approx(0.21 / 0.315 - 1) and p["slope_per_month"] == pytest.approx(-0.035) and p["months"] == 6
    assert p["target_month"] == pd.Timestamp("2026-06-01") and p["projected"] == pytest.approx(0.35 - 0.035 * 17) and p["on_track"]
    assert p["required_slope_per_month"] == pytest.approx((0.2835 - 0.21) / 12)
    soon = fe.target_progress(r, reduction=0.70, metric="total", target_month="2025-08")  # a 70% cut two months from now
    assert soon["projected"] == pytest.approx(0.35 - 0.035 * 7) and soon["target"] == pytest.approx(0.0945) and not soon["on_track"]
    assert soon["gap"] == pytest.approx(0.105 - 0.0945)
    # every month is all truckload at the reference loading, so intensity is flat at 70 and a cut is not on track
    flat = fe.target_progress(r, reduction=0.10)
    assert flat["baseline"] == pytest.approx(70.0) and flat["latest"] == pytest.approx(70.0) and flat["slope_per_month"] == pytest.approx(0.0, abs=1e-9)
    assert flat["target"] == pytest.approx(63.0) and not flat["on_track"] and flat["unit"] == "g CO2e per tonne-km"
    assert "does not reach the target" in fe.target_sentence(flat) and "reaches the target" in fe.target_sentence(p)
    # the intensity baseline is total emissions over total tonne-km, not the mean of the monthly ratios
    mixed = fe.calculate_emissions(pd.DataFrame(rows + [ship("air", "air", 1000.0, 500.0, date="2025-01-20")]))
    assert fe.target_progress(mixed)["baseline"] == pytest.approx((350 + 315 + 280 + 400) * 1000 / (5000 + 4500 + 4000 + 500))
    with pytest.raises(ValueError, match="at least 5 months"):
        fe.target_progress(fe.calculate_emissions(pd.DataFrame(rows[:4])))
    with pytest.raises(ValueError, match="reduction must be between 0 and 1"):
        fe.target_progress(r, reduction=10)
    with pytest.raises(ValueError, match="must be after June 2025"):
        fe.target_progress(r, target_month="2025-03")
    with pytest.raises(ValueError, match="metric"):
        fe.target_progress(r, metric="vibes")


def test_target_progress_on_the_sample(result):
    p = fe.target_progress(result)
    assert p["months"] == 12 and p["target"] == pytest.approx(p["baseline"] * 0.9) and p["target_month"] == pd.Timestamp("2026-12-01")
    assert 30 < p["baseline"] < 120 and p["slope_per_month"] < 0  # the simulation shifts freight to rail and away from air
    total = fe.target_progress(result, metric="total", reduction=0.2)
    assert total["baseline"] == pytest.approx(fe.monthly(result)["t_co2e"].head(3).mean())


# ------------------------------------------------------------------ what-ifs
def test_mode_shift_by_hand():
    r = fe.calculate_emissions(pd.DataFrame([
        ship("long", distance=2000.0, freight_cost_usd=3000.0, transit_days=3),
        ship("short", distance=500.0, freight_cost_usd=900.0, transit_days=1),
        ship("ltl", "ltl", 500.0, 2000.0, freight_cost_usd=400.0, transit_days=4)]))
    s = fe.mode_shift(r, share=1.0)  # truckload to intermodal on 1,200 km or more
    before = 10 * 2000 * 70 / 1000                      # 1,400 kg
    after = 10 * (2000 * 1.30 / 1.20) * 25 / 1000       # rail routes are longer: 2,166.7 km, 541.7 kg
    assert s.shipments == 1 and s.t_before == pytest.approx(before / 1000) and s.t_after == pytest.approx(after / 1000)
    assert s.t_saved == pytest.approx((before - after) / 1000) == pytest.approx(0.8583333)
    assert s.t_saved_low == pytest.approx((before * 55 / 70 - after * 35 / 25) / 1000)   # least favourable: low truck factor, high rail factor
    assert s.t_saved_high == pytest.approx((before * 90 / 70 - after * 18 / 25) / 1000)
    assert s.share_of_total == pytest.approx((before - after) / r["kg_co2e"].sum())
    assert s.cost_before == 3000 and s.cost_after == pytest.approx(2700) and s.cost_change == pytest.approx(-300)
    assert s.transit_before == 3 and s.transit_after == 5 and s.transit_change == 2
    assert s.usd_per_tonne_saved == pytest.approx(-300 / 0.8583333)
    assert list(s.detail["lane"]) == ["Columbus, OH -> Chicago, IL"] and s.detail["t_saved"].iloc[0] == pytest.approx(s.t_saved)
    assert "saved" in s.sentence() and "from 3.0 to 5.0 days" in s.sentence() and "-10%" in s.description

    half = fe.mode_shift(r, share=0.5, cost_change=0.2, extra_transit_days=1.5)
    assert half.shipments == 0.5 and half.t_saved == pytest.approx(s.t_saved / 2) and half.cost_change == pytest.approx(300)
    assert half.transit_after == 4.5
    assert fe.mode_shift(r, min_distance_km=5000).shipments == 0 and "no shipments qualify" in fe.mode_shift(r, min_distance_km=5000).sentence()
    assert fe.mode_shift(r, share=1.0, lanes=["Somewhere else"]).shipments == 0
    everything = fe.mode_shift(r, share=1.0, min_distance_km=0)
    assert everything.shipments == 2

    # a reported load factor carries over: a half-full truck becomes a half-full container
    loaded = fe.calculate_emissions(pd.DataFrame([ship("long", distance=2000.0, load_factor=0.5)]))
    s = fe.mode_shift(loaded, share=1.0)
    assert s.t_before == pytest.approx(1.4 * 0.65 / 0.5) and s.t_after == pytest.approx(after / 1000 * 0.70 / 0.5)
    assert np.isnan(s.cost_change) and np.isnan(s.transit_change) and "cost" not in s.sentence()  # no cost or transit columns

    air = fe.mode_shift(r, from_mode="ltl", to_mode="air", share=1.0, min_distance_km=0)
    assert air.t_saved < 0  # shifting to air costs emissions, and the function says so
    with pytest.raises(ValueError, match="must differ"):
        fe.mode_shift(r, from_mode="air", to_mode="air")
    with pytest.raises(ValueError, match="share must be between 0 and 1"):
        fe.mode_shift(r, share=1.5)
    with pytest.raises(ValueError, match="not a mode"):
        fe.mode_shift(r, to_mode="hovercraft")


def test_ltl_consolidation_by_hand():
    def ltl(sid, date, weight=4000.0, **more):
        return ship(sid, "ltl", weight, 1000.0, date=date, freight_cost_usd=700.0, transit_days=3, **more)

    rows = [ltl("a", "2025-03-03"), ltl("b", "2025-03-05"), ltl("c", "2025-03-07"),     # same lane, same week: 12 t
            ltl("later", "2025-03-24"),                                                 # same lane, alone in its week
            ltl("x", "2025-03-04", destination="Detroit, MI"), ltl("y", "2025-03-06", 1000.0, destination="Detroit, MI"),  # 5 t: too little
            ship("truck", distance=500.0, date="2025-03-03", freight_cost_usd=1000.0)]  # truckloads cost $2.00 a km here
    r = fe.calculate_emissions(pd.DataFrame(rows))
    assert fe.scenarios.observed_truck_rate(r) == pytest.approx(2.0)
    s = fe.consolidate_ltl(r)
    before = 3 * 4 * 1000 * 120 / 1000                           # 1,440 kg as LTL
    distance = 1000 * 1.20 / 1.25                                # 960 km by truck
    after = 3 * 4 * distance * 70 / 1000 * (0.65 / 0.6)          # one truck 60% full: 873.6 kg
    assert s.shipments == 3 and s.notes["pools"] == 1 and s.notes["trucks"] == 1
    assert s.t_before == pytest.approx(before / 1000) and s.t_after == pytest.approx(after / 1000) == pytest.approx(0.8736)
    assert s.t_saved_low == pytest.approx((before * 90 / 120 - after * 90 / 70) / 1000)
    assert s.t_saved_high == pytest.approx((before * 160 / 120 - after * 55 / 70) / 1000)
    assert s.cost_before == 2100 and s.cost_after == pytest.approx(1 * distance * 2.0) and s.cost_change == pytest.approx(-180)
    # the first shipment waits four days for the last, then two days on the road (960 km at 800 km a day)
    assert s.transit_before == 3 and s.transit_after == pytest.approx((6 + 4 + 2) / 3)
    assert "$2.00 per truck-km" in s.description

    assert fe.consolidate_ltl(r, min_fill=0.25).shipments == 5        # now the 5 t pool to Detroit qualifies too
    assert fe.consolidate_ltl(r, window_days=1).shipments == 0        # no two shipments on the same day
    month = fe.consolidate_ltl(r, window_days=28, truck_cost_per_km=3.0)
    assert month.shipments == 4 and month.notes["trucks"] == 1 and month.cost_after == pytest.approx(distance * 3.0)
    assert month.t_after == pytest.approx(4 * 4 * distance * 70 / 1000 * (0.65 / 0.8) / 1000)
    heavy = fe.calculate_emissions(pd.DataFrame([ltl("a", "2025-03-03", 4500.0, load_factor=None)] + [ltl(f"h{i}", "2025-03-04", 4100.0) for i in range(5)]))
    two = fe.consolidate_ltl(heavy)  # 25 t needs two 20 t trucks, each 62.5% full
    assert two.notes["trucks"] == 2 and two.t_after == pytest.approx(25 * distance * 70 / 1000 * (0.65 / 0.625) / 1000)
    assert np.isnan(two.cost_after)  # no truckload in the data to take a rate from, and none given
    with pytest.raises(ValueError, match="window_days"):
        fe.consolidate_ltl(r, window_days=0)


def test_load_factor_improvement_by_hand():
    r = fe.calculate_emissions(pd.DataFrame([
        ship("half", load_factor=0.5, freight_cost_usd=900.0, transit_days=1), ship("full", load_factor=0.9, freight_cost_usd=900.0, transit_days=1),
        ship("unknown", freight_cost_usd=900.0, transit_days=1), ship("ltl", "ltl", 500.0, 1000.0)]))
    s = fe.improve_load_factor(r)  # to 75%
    assert s.shipments == 1 and s.t_before == pytest.approx(0.455) and s.t_after == pytest.approx(0.455 * 0.5 / 0.75)
    assert s.t_saved == pytest.approx(0.455 / 3) and s.t_saved_low == pytest.approx(0.455 / 3 * 55 / 70) and s.t_saved_high == pytest.approx(0.455 / 3 * 90 / 70)
    assert s.cost_before == 900 and s.cost_after == pytest.approx(600) and s.transit_change == 1.0
    assert s.name == "Truckload load factor to 75%"
    more = fe.improve_load_factor(r, target=1.0, hold_days=0)
    assert more.shipments == 2 and more.t_after == pytest.approx((455 * 0.5 + 350 * 0.65) / 1000) and more.transit_change == 0
    assert fe.improve_load_factor(r, target=0.4).shipments == 0
    with pytest.raises(ValueError, match="target"):
        fe.improve_load_factor(r, target=1.2)


def test_scenarios_on_the_sample_show_the_trade_off(result):
    shift, pool, fuller = scenarios = fe.default_scenarios(result)
    table = fe.compare(scenarios)
    assert list(table["scenario"]) == ["Truckload to intermodal rail", "LTL consolidation into truckload", "Truckload load factor to 75%"]
    assert {"t_saved", "t_saved_low", "t_saved_high", "cost_change", "transit_change", "usd_per_tonne_saved"} <= set(table.columns)
    eligible = result[(result["mode"] == "truckload") & (result["distance_km_used"] >= 1200)]
    assert shift.shipments == len(eligible) / 2 and shift.t_before == pytest.approx(eligible["kg_co2e"].sum() / 2000)
    assert 0 < shift.t_saved_low < shift.t_saved < shift.t_saved_high and 0.02 < shift.share_of_total < 0.4
    assert shift.cost_change == pytest.approx(-0.10 * shift.cost_before) and shift.transit_change == pytest.approx(2.0)
    assert shift.detail["t_saved"].sum() == pytest.approx(shift.t_saved) and shift.detail["shipments"].sum() == pytest.approx(shift.shipments)
    assert fe.mode_shift(result, share=1.0).t_saved == pytest.approx(2 * shift.t_saved)
    assert fe.mode_shift(result, share=0.0).t_saved == 0
    assert fuller.t_saved > 0 and fuller.cost_change < 0 and fuller.transit_change == pytest.approx(1.0)
    assert fuller.t_saved < fe.improve_load_factor(result, target=0.9).t_saved
    assert pool.shipments >= 0 and pool.t_after <= pool.t_before  # at half a truck or more, a truckload beats LTL with these factors
    assert fe.consolidate_ltl(result, window_days=14, min_fill=0.3).shipments > pool.shipments
    text = fe.scenario_text(table)
    assert list(text.columns) == ["scenario", "shipments", "t_co2e_saved", "share_of_total", "cost_change", "transit_days", "usd_per_t_saved"]
    assert text["cost_change"].iloc[0].startswith("-$") and "(-10%)" in text["cost_change"].iloc[0] and " to " in text["transit_days"].iloc[0]


# --------------------------------------------------------------- evaluation
def test_estimate_against_the_simulated_truth(sample, result):
    truth = sample[1]
    table = ev.accuracy(result, truth).set_index("group")
    assert list(table.index) == ["All shipments", "Grade A", "Grade B", "Grade C", "Grade D", "Grades C and D"]
    assert table.loc["All shipments", "shipments"] == 4000 and table.loc["Grades C and D", "shipments"] == table.loc[["Grade C", "Grade D"], "shipments"].sum()
    assert table.loc["All shipments", "t_true"] == pytest.approx(truth["true_kg_co2e"].sum() / 1000)
    assert abs(table.loc["All shipments", "error"]) < 0.30                                   # within the reach of the factor range
    assert abs(table.loc["Grade A", "tonne_km_error"]) < 0.001                               # reported inputs: tonne-km is right
    assert abs(table.loc["Grade B", "tonne_km_error"]) < 0.05                                # great-circle estimates are close in total
    assert abs(table.loc["All shipments", "tonne_km_error"]) < 0.05
    assert table.loc["Grade C", "median_abs_error"] > 2 * table.loc["Grade A", "median_abs_error"]   # a mode average says little about one shipment
    assert table.loc["Grade C", "in_range"] < table.loc["Grade A", "in_range"]
    cover = ev.coverage(result, truth)
    assert cover["total"] and cover["shipments"] == pytest.approx(table.loc["All shipments", "in_range"]) and cover["mode_months"] > 0.8
    modes = ev.by_mode(result, truth)
    assert set(modes["mode"]) == set(fe.MODES) and modes["t_true"].sum() == pytest.approx(table.loc["All shipments", "t_true"])
    both = ev.compare_to_truth(result, truth)
    assert len(both) == 4000 and both["error"].notna().all()
    with pytest.raises(ValueError, match="no row in the truth table"):
        ev.compare_to_truth(result, truth.head(10))
    s = ev.summary()
    assert s["seed"] == 9 and s["t_estimated"] == pytest.approx(fe.totals(result)["t_co2e"]) and s["total_error"] == pytest.approx(table.loc["All shipments", "error"])
    assert s["share_filled"] == pytest.approx(fe.defaults_share(result)["graded_c_or_d"]) and s["t_low"] < s["t_true"] < s["t_high"]


def test_seed_check():
    table = ev.seed_check(range(1, 4), n_shipments=1500)
    assert list(table["seed"]) == [1, 2, 3] and (table["shipments"] == 1500).all() and table["t_true"].nunique() == 3
    assert table["total_error"].abs().max() < 0.5 and table["shipment_coverage"].between(0.5, 1).all()
    assert (table["median_abs_error_filled"] > table["median_abs_error"]).all()
    text = ev.seed_check_text(table)
    assert text.startswith("Across 3 simulated years") and "of 3" in text


# ------------------------------------------------------------ report and CLI
def test_report_builds(tmp_path, sample, result):
    html = fe.build_report(result, note="Simulated data.")
    t = fe.totals(result)
    for needle in ("<title>Freight emissions report</title>", "Simulated data.", "By mode", "By month", "Progress against a 10% reduction target",
                   "Hotspots: the 10 lanes", "Hotspots: the 10 carriers", "Hotspots: the 10 customers", "Data quality", "What-if scenarios",
                   "Truckload to intermodal rail", "Factors used", "Method", "<svg", "not a certified or audited emissions inventory",
                   "illustrative placeholders", f"{t['t_co2e']:,.0f} t CO2e", "Intermodal rail", "Carrier A", "do not add them up"):
        assert needle in html, needle
    assert "http://" not in html and "https://" not in html and "<script" not in html  # one file, nothing fetched
    assert fe.build_report(sample[0]) == fe.build_report(result)  # a plain shipment table is calculated first
    other = fe.build_report(result, reduction=0.25, top=3, scenarios=[fe.mode_shift(result, from_mode="air", to_mode="ltl", min_distance_km=0)])
    assert "Progress against a 25% reduction target" in other and "Hotspots: the 3 lanes" in other and "Air to ltl" in other
    small = fe.build_report(pd.DataFrame([ship("1"), ship("2", "air", 100.0, 2000.0, origin="<b>Dallas</b>, TX")]))
    assert "No target position" in small and "&lt;b&gt;Dallas&lt;/b&gt;" in small and "<b>Dallas" not in small
    path = fe.write_html(html, tmp_path / "out" / "report.html")
    assert path.read_text(encoding="utf-8") == html and path.stat().st_size > 15000


def test_cli_end_to_end(tmp_path, capsys):
    data, out = str(tmp_path / "shipments.csv"), lambda name: str(tmp_path / name)
    assert main(["sample", "--out", data, "--truth", out("truth.csv")]) == 0
    assert "Not real data" in capsys.readouterr().out and len(pd.read_csv(data)) == 4000 and len(pd.read_csv(out("truth.csv"))) == 4000
    assert main(["factors", "--out", out("factors.csv")]) == 0
    assert "illustrative placeholders" in capsys.readouterr().out and list(pd.read_csv(out("factors.csv"))["mode"]) == fe.MODES

    assert main(["calculate", "--data", data, "--out", out("emissions.csv"), "--shipment", "S0001"]) == 0
    printed = capsys.readouterr().out
    assert "4,000 shipments from January 2025 to December 2025" in printed and "not a certified or audited" in printed and "S0001 (" in printed
    full = pd.read_csv(out("emissions.csv"))
    assert len(full) == 4000 and {"mode", "carrier", "kg_co2e", "kg_co2e_low", "kg_co2e_high", "data_quality", "lane"} <= set(full.columns)
    assert main(["calculate", "--data", data, "--out", out("key.csv"), "--results-only"]) == 0
    assert list(pd.read_csv(out("key.csv")).columns) == fe.KEY_COLUMNS

    for by in ("mode", "month", "carrier"):
        assert main(["summary", "--data", data, "--by", by, "--out", out(f"by_{by}.csv")]) == 0
    capsys.readouterr()
    by_mode = pd.read_csv(out("by_mode.csv"))
    assert set(by_mode["mode"]) == set(fe.MODES) and by_mode["t_co2e"].sum() == pytest.approx(full["kg_co2e"].sum() / 1000, rel=1e-4)
    assert list(pd.read_csv(out("by_month.csv"))["month"])[:2] == ["2025-01", "2025-02"]
    assert main(["hotspots", "--data", data, "--by", "lane", "--top", "5", "--out", out("hot.csv")]) == 0
    assert "The top 5 by lane account for" in capsys.readouterr().out and len(pd.read_csv(out("hot.csv"))) == 5
    assert main(["quality", "--data", data, "--out", out("quality.csv")]) == 0
    assert "of emissions come from shipments with a reported weight and distance" in capsys.readouterr().out
    assert list(pd.read_csv(out("quality.csv"))["data_quality"]) == ["A", "B", "C", "D"]

    assert main(["whatif", "--data", data, "--out", out("whatif.csv")]) == 0
    printed = capsys.readouterr().out
    assert "Truckload to intermodal rail" in printed and "LTL consolidation into truckload" in printed and "do not add them up" in printed
    assert len(pd.read_csv(out("whatif.csv"))) == 3
    assert main(["whatif", "--data", data, "--scenario", "mode-shift", "--share", "1", "--min-km", "800", "--cost-change", "0.05", "--extra-days", "3",
                 "--lanes-out", out("lanes.csv")]) == 0
    assert "100% of truckload shipments of 800 km or more" in capsys.readouterr().out and len(pd.read_csv(out("lanes.csv"))) > 3
    assert main(["whatif", "--data", data, "--scenario", "consolidate", "--window-days", "14", "--min-fill", "0.3"]) == 0
    assert main(["whatif", "--data", data, "--scenario", "load-factor", "--target-load-factor", "0.85", "--hold-days", "0"]) == 0
    assert "Truckload load factor to 85%" in capsys.readouterr().out
    assert main(["target", "--data", data, "--reduction", "0.2", "--metric", "total", "--due", "2026-06", "--out", out("monthly.csv")]) == 0
    assert "20% below the baseline) by June 2026" in capsys.readouterr().out and len(pd.read_csv(out("monthly.csv"))) == 12
    assert main(["report", "--data", data, "--out", out("report.html"), "--note", "Simulated data."]) == 0
    assert "Simulated data." in (tmp_path / "report.html").read_text(encoding="utf-8") and (tmp_path / "report.html").stat().st_size > 15000
    capsys.readouterr()
    assert main(["evaluate", "--seeds", "2", "--out", out("seeds.csv")]) == 0
    printed = capsys.readouterr().out
    assert "against a simulated truth of" in printed and "Across 2 simulated years" in printed and "says nothing about real shipments" in printed
    assert len(pd.read_csv(out("seeds.csv"))) == 2


def test_cli_own_factors_and_errors(tmp_path, capsys):
    data, factors = str(tmp_path / "shipments.csv"), tmp_path / "factors.csv"
    assert main(["sample", "--out", data, "--shipments", "600", "--seed", "4"]) == 0
    assert main(["factors", "--out", str(factors)]) == 0
    assert main(["summary", "--data", data, "--out", str(tmp_path / "before.csv")]) == 0
    table = pd.read_csv(factors)
    table.loc[table["mode"] == "truckload", ["g_per_tkm", "g_per_tkm_low", "g_per_tkm_high"]] *= 2
    table.to_csv(factors, index=False)
    assert main(["summary", "--data", data, "--factors", str(factors), "--out", str(tmp_path / "after.csv")]) == 0
    before, after = (pd.read_csv(tmp_path / f"{name}.csv").set_index("mode")["t_co2e"] for name in ("before", "after"))
    assert after["truckload"] == pytest.approx(2 * before["truckload"], rel=1e-3) and after["ltl"] == pytest.approx(before["ltl"])
    capsys.readouterr()
    assert main(["calculate", "--data", data, "--factors", str(factors)]) == 0
    assert "illustrative placeholders" not in capsys.readouterr().out  # the note is only printed for the built-in factors

    table[table["mode"] != "ltl"].to_csv(factors, index=False)
    assert main(["summary", "--data", data, "--factors", str(factors)]) == 1 and "no row for mode(s) used by the shipments: ltl" in capsys.readouterr().err
    assert main(["summary", "--data", str(tmp_path / "nothing.csv")]) == 1 and "No shipment file" in capsys.readouterr().err
    (tmp_path / "bad.csv").write_text("a,b\n1,2\n")
    assert main(["calculate", "--data", str(tmp_path / "bad.csv")]) == 1 and "missing required column" in capsys.readouterr().err
    assert main(["target", "--data", data, "--due", "2020-01"]) == 1 and "must be after" in capsys.readouterr().err
    assert main(["whatif", "--data", data, "--lanes-out", str(tmp_path / "l.csv")]) == 1 and "single scenario" in capsys.readouterr().err
    assert main(["calculate", "--data", data, "--shipment", "nope"]) == 1 and "No shipment 'nope'" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["summary", "--data", data, "--by", "colour"])


def test_public_api():
    assert fe.__version__ == "0.1.0"
    for name in fe.__all__:
        assert hasattr(fe, name), name
    for function in (fe.calculate_emissions, fe.summarise, fe.hotspots, fe.mode_shift, fe.consolidate_ltl, fe.improve_load_factor,
                     fe.target_progress, fe.build_report, fe.generate_sample_data, fe.validate_shipments, ev.accuracy, ev.seed_check):
        assert function.__doc__ and len(function.__doc__.strip()) > 40, function.__name__


def test_dashboard_runs_on_every_page():
    pytest.importorskip("plotly")
    testing = pytest.importorskip("streamlit.testing.v1")
    app = testing.AppTest.from_file(str(APP)).run(timeout=180)
    assert not app.exception and app.title[0].value == "Freight emissions overview"
    pages = app.sidebar.radio[0].options
    assert pages == ["Overview", "Hotspots", "Shipments & data quality", "What-if scenarios", "Method & limits"]
    for page in pages:
        app.sidebar.radio[0].set_value(page).run(timeout=180)
        assert not app.exception, page
        assert not app.error, page
    upload = (b"shipment_id,ship_date,mode,origin,destination,weight_lb,distance_miles\n"
              b'1,2025-03-01,TL,"Columbus, OH","Chicago, IL",30000,355\n2,2025-03-02,LTL,"Columbus, OH","Chicago, IL",,\n')
    app.sidebar.get("file_uploader")[0].upload("mine.csv", upload, "text/csv").run(timeout=180)
    assert not app.exception and "2 shipments" in app.sidebar.caption[-1].value
