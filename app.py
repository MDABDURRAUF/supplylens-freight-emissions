"""SupplyLens Freight Emissions dashboard. Run with:  streamlit run app.py"""

from __future__ import annotations

import sys
from pathlib import Path as _Path

# Let the app run straight from a checkout (for example on Streamlit Community
# Cloud) without the package being installed first.
_SRC = _Path(__file__).resolve().parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from io import BytesIO

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import freight_emissions as fe
from freight_emissions import evaluate as ev
from freight_emissions.report import signed_money

st.set_page_config(page_title="Freight Emissions", layout="wide")

RED, AMBER, GREEN, BLUE, GREY, DARK = "#d1495b", "#e9a23b", "#2a9d8f", "#3a6ea5", "#9aa5b1", "#1c2430"
MODE_COLORS = {"Truckload": BLUE, "LTL": AMBER, "Intermodal rail": GREEN, "Air": RED, "Ocean": "#5c7cba", "Parcel": GREY}
GRADE_COLORS = {"A": GREEN, "B": BLUE, "C": AMBER, "D": RED}
PCT = st.column_config.NumberColumn(format="percent")
USD = st.column_config.NumberColumn(format="dollar")
ONE = st.column_config.NumberColumn(format="%.1f")
WHOLE = st.column_config.NumberColumn(format="localized")
MONTH = st.column_config.DateColumn(format="MMM YYYY")
SHARE = st.column_config.ProgressColumn("Share of emissions", format="percent", min_value=0, max_value=1)
TABLE = {"t_co2e": st.column_config.NumberColumn("t CO2e", format="%.1f"), "t_co2e_low": st.column_config.NumberColumn("Low", format="%.1f"),
         "t_co2e_high": st.column_config.NumberColumn("High", format="%.1f"), "g_per_tkm": st.column_config.NumberColumn("g per tonne-km", format="%.1f"),
         "tonne_km": st.column_config.NumberColumn("Tonne-km", format="localized"), "share": SHARE,
         "share_on_defaults": st.column_config.NumberColumn("On defaults", format="percent"),
         "cumulative_share": st.column_config.NumberColumn("Cumulative share", format="percent"),
         "freight_cost_usd": st.column_config.NumberColumn("Freight cost", format="dollar"), "month": MONTH,
         "shipments": st.column_config.NumberColumn("Shipments", format="localized")}
PAGES = ["Overview", "Hotspots", "Shipments & data quality", "What-if scenarios", "Method & limits"]
SIMULATED = "Simulated data: the shipper, carriers, customers and every figure are made up."


def show(fig: go.Figure, height: int = 340, **kwargs):
    """Draw a chart at full width with tight margins."""
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=30, b=10), legend_title_text="")
    return st.plotly_chart(fig, width="stretch", **kwargs)


def label_modes(table: pd.DataFrame) -> pd.DataFrame:
    """Replace mode codes with display names."""
    return table.assign(mode=table["mode"].map(fe.MODE_LABELS))


@st.cache_data(show_spinner="Simulating a year of shipments...")
def sample_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The simulated shipments and their simulated truth."""
    return fe.generate_sample_data(with_truth=True)


@st.cache_data(max_entries=4, show_spinner="Calculating emissions...")
def calculate(shipments: pd.DataFrame, factors: pd.DataFrame) -> pd.DataFrame:
    """Shipment-level emissions, cached per data set and factor table."""
    return fe.calculate_emissions(shipments, factors)


def read_upload(upload, check):
    """A validated table from an uploaded CSV file, or None with the problem shown in the sidebar."""
    try:
        return check(pd.read_csv(BytesIO(upload.getvalue()), dtype={"shipment_id": str}))
    except (fe.SchemaError, ValueError, pd.errors.ParserError, UnicodeDecodeError) as exc:
        st.sidebar.error(f"Could not use {upload.name}: {exc}")
        return None


# ------------------------------------------------------------------- sidebar
st.sidebar.title("Freight Emissions")
st.sidebar.caption("Shipment-level freight emissions accounting")
page = st.sidebar.radio("View", PAGES)

shipment_file = st.sidebar.file_uploader("Your shipments (CSV)", type="csv",
                                         help="Needs shipment_id, ship_date, mode, origin and destination. See Method & limits for every column.")
factor_file = st.sidebar.file_uploader("Your emission factors (CSV)", type="csv",
                                       help="One row per mode with g_per_tkm, g_per_tkm_low and g_per_tkm_high. Download the template on Method & limits.")
shipments = read_upload(shipment_file, fe.validate_shipments) if shipment_file is not None else None
is_sample = shipments is None
truth = None
if is_sample:
    shipments, truth = sample_data()
    st.sidebar.info("Using simulated shipments. Upload a CSV file above to use your own.")
factors = read_upload(factor_file, fe.validate_factors) if factor_file is not None else None
own_factors = factors is not None
if not own_factors:
    factors = fe.default_factors()
    st.sidebar.warning("Using illustrative placeholder factors. Replace them with the factors of the programme you report under.")

try:
    everything = calculate(shipments, factors)
except fe.SchemaError as exc:
    st.error(f"Could not calculate: {exc}")
    st.stop()

present = [m for m in fe.MODES if m in set(everything["mode"])]
chosen = st.sidebar.multiselect("Modes", present, default=present, format_func=fe.MODE_LABELS.get)
result = everything[everything["mode"].isin(chosen)] if chosen else everything
total = fe.totals(result)
share = fe.defaults_share(result)
st.sidebar.caption(f"{total['shipments']:,} shipments, {total['first_date']:%d %b %Y} to {total['last_date']:%d %b %Y}.")
note = SIMULATED if is_sample else ""

# ================================================================== OVERVIEW
if page == "Overview":
    st.title("Freight emissions overview")
    st.info(fe.headline(result) + (f" {SIMULATED}" if is_sample else ""))
    k = st.columns(6)
    k[0].metric("t CO2e, estimated", f"{total['t_co2e']:,.0f}")
    k[1].metric("Low to high", f"{total['t_co2e_low']:,.0f} to {total['t_co2e_high']:,.0f}",
                help="The total with every factor at its low or high value, widened for filled-in weights and distances. An outer range, "
                     "not a confidence interval.")
    k[2].metric("g CO2e per tonne-km", f"{total['g_per_tkm']:,.1f}")
    k[3].metric("Million tonne-km", f"{total['tonne_km'] / 1e6:,.1f}")
    k[4].metric("Shipments", f"{total['shipments']:,}")
    k[5].metric("Emissions on defaults", f"{share['graded_c_or_d']:.0%}",
                help="Share of emissions from shipments with a filled-in weight or a default distance (grades C and D)")

    by_mode = label_modes(fe.summarise(result, "mode"))
    left, right = st.columns(2)
    with left:
        fig = go.Figure(go.Bar(
            x=by_mode["t_co2e"], y=by_mode["mode"], orientation="h", marker_color=[MODE_COLORS[m] for m in by_mode["mode"]],
            error_x=dict(type="data", symmetric=False, array=by_mode["t_co2e_high"] - by_mode["t_co2e"],
                         arrayminus=by_mode["t_co2e"] - by_mode["t_co2e_low"], color=DARK, thickness=1.2)))
        fig.update_yaxes(categoryorder="total ascending")
        fig.update_xaxes(title_text="t CO2e, with the low to high range")
        show(fig)
    with right:
        fig = px.bar(by_mode, x="g_per_tkm", y="mode", orientation="h", color="mode", color_discrete_map=MODE_COLORS,
                     labels={"g_per_tkm": "g CO2e per tonne-km", "mode": ""})
        fig.update_yaxes(categoryorder="array", categoryarray=list(by_mode["mode"])[::-1])
        fig.update_xaxes(type="log")
        fig.update_layout(showlegend=False)
        show(fig)
    st.caption("Left: emissions by mode. Right: intensity by mode on a log scale; the modes differ by more than an order of magnitude.")
    st.dataframe(by_mode[["mode", "shipments", "tonne_km", "t_co2e", "t_co2e_low", "t_co2e_high", "share", "g_per_tkm", "share_on_defaults",
                          "freight_cost_usd"]], hide_index=True, column_config=TABLE)

    st.subheader("By month, and progress against a target")
    c = st.columns(3)
    metric = c[0].radio("Measure", ["intensity", "total"], horizontal=True,
                        format_func={"intensity": "Intensity (g per tonne-km)", "total": "Total (t CO2e a month)"}.get)
    reduction = c[1].slider("Reduction target against the first three months", 5, 50, 10, 5, format="%d%%") / 100
    monthly = fe.monthly(result)
    column = "g_per_tkm" if metric == "intensity" else "t_co2e"
    try:
        progress = fe.target_progress(result, reduction=reduction, metric=metric)
    except ValueError as exc:
        progress = None
        st.caption(f"No target position: {exc}.")
    left, right = st.columns([3, 2])
    with left:
        fig = px.line(monthly, x="month", y=column, markers=True, color_discrete_sequence=[BLUE],
                      labels={"month": "", "g_per_tkm": "g CO2e per tonne-km", "t_co2e": "t CO2e"})
        if progress is not None:
            fig.add_hline(y=progress["target"], line_dash="dash", line_color=RED, annotation_text="target")
        show(fig, 320)
    with right:
        mix = label_modes(fe.summarise(result, ["month", "mode"]))
        fig = px.bar(mix, x="month", y="t_co2e", color="mode", color_discrete_map=MODE_COLORS, labels={"month": "", "t_co2e": "t CO2e"})
        fig.update_layout(legend=dict(orientation="h", y=-0.2))
        show(fig, 320)
    if progress is not None:
        st.markdown(fe.target_sentence(progress))
        st.caption("A straight line through a year of months is a rough guide. It does not know about seasons, changes in what is shipped, or plans.")
    st.caption(fe.NOT_CERTIFIED + ("" if own_factors else " " + fe.FACTOR_NOTE))
    st.download_button("Download this as an HTML report", fe.build_report(result, factors, note=note, reduction=reduction),
                       "freight_emissions_report.html", "text/html")

# ================================================================== HOTSPOTS
elif page == "Hotspots":
    st.title("Hotspots")
    st.caption("Which lanes, carriers and customers drive the total." + (f" {SIMULATED}" if is_sample else ""))
    c = st.columns(3)
    by = c[0].selectbox("Rank by", ["lane", "carrier", "customer", "origin", "destination"], format_func=str.capitalize)
    top = c[1].slider("Show the top", 5, 30, 10)
    ranked = fe.hotspots(result, by, top=0)
    shown = ranked.head(top)
    k = st.columns(4)
    k[0].metric(f"{by.capitalize()} values", len(ranked))
    k[1].metric(f"Top {len(shown)} share of emissions", f"{shown['cumulative_share'].iloc[-1]:.0%}")
    k[2].metric("Largest", str(shown[by].iloc[0]), f"{shown['share'].iloc[0]:.0%} of emissions", delta_color="off")
    half = int((ranked["cumulative_share"] < 0.5).sum()) + 1
    k[3].metric("Needed to reach half of emissions", f"{half} of {len(ranked)}")

    left, right = st.columns(2)
    with left:
        fig = go.Figure(go.Bar(
            x=shown["t_co2e"], y=shown[by], orientation="h", marker_color=GREEN, name="t CO2e",
            error_x=dict(type="data", symmetric=False, array=shown["t_co2e_high"] - shown["t_co2e"],
                         arrayminus=shown["t_co2e"] - shown["t_co2e_low"], color=DARK, thickness=1)))
        fig.update_yaxes(categoryorder="array", categoryarray=list(shown[by])[::-1])
        fig.update_xaxes(title_text="t CO2e, with the low to high range")
        show(fig, 420)
    with right:
        fig = px.scatter(ranked, x="tonne_km", y="g_per_tkm", size=ranked["t_co2e"].clip(lower=0.01), hover_name=by, color="share_on_defaults",
                         color_continuous_scale=[GREEN, AMBER, RED], range_color=(0, 1), log_x=True,
                         labels={"tonne_km": "Tonne-km (log scale)", "g_per_tkm": "g CO2e per tonne-km", "share_on_defaults": "On defaults"})
        fig.update_layout(coloraxis_colorbar=dict(tickformat=".0%"))
        show(fig, 420)
    st.caption("Right: every value as a bubble sized by its emissions. High on the chart means carbon-intensive freight (air, light "
               "truckloads); far right means a lot of freight. Red bubbles rest largely on filled-in data.")
    st.dataframe(shown[["rank", by, "shipments", "tonne_km", "t_co2e", "t_co2e_low", "t_co2e_high", "share", "cumulative_share", "g_per_tkm",
                        "share_on_defaults", "freight_cost_usd"]], hide_index=True, column_config=TABLE)

    st.subheader("Look inside one")
    pick = st.selectbox(f"{by.capitalize()}", list(ranked[by]))
    inside = result[result[by] == pick]
    left, right = st.columns(2)
    with left:
        st.dataframe(label_modes(fe.summarise(inside, "mode"))[["mode", "shipments", "tonne_km", "t_co2e", "share", "g_per_tkm", "share_on_defaults"]],
                     hide_index=True, column_config=TABLE)
    with right:
        other = "carrier" if by != "carrier" else "lane"
        st.dataframe(fe.hotspots(inside, other, 8)[[other, "shipments", "t_co2e", "share", "g_per_tkm"]], hide_index=True, column_config=TABLE)
    months = label_modes(fe.summarise(inside, ["month", "mode"]))
    fig = px.bar(months, x="month", y="t_co2e", color="mode", color_discrete_map=MODE_COLORS, labels={"month": "", "t_co2e": "t CO2e"})
    fig.update_layout(legend=dict(orientation="h", y=-0.25))
    show(fig, 280)

# ================================================== SHIPMENTS & DATA QUALITY
elif page == "Shipments & data quality":
    st.title("Shipments and data quality")
    st.info(f"{share['graded_a']:.0%} of emissions come from shipments with a reported weight and distance. "
            f"{share['estimated_distance']:.0%} rest on a distance estimated from the great-circle distance, {share['filled_weight']:.0%} "
            f"on a filled-in weight and {share['default_distance']:.0%} on a default distance. "
            f"{share['reference_load_factor_truckload']:.0%} of truckload emissions were calculated without a reported load factor."
            + (f" {SIMULATED}" if is_sample else ""))
    quality = fe.data_quality(result)
    k = st.columns(4)
    for i, row in quality.iterrows():
        k[i].metric(f"Grade {row['data_quality']}", f"{row['share']:.0%} of emissions", f"{row['shipments']:,} shipments", delta_color="off",
                    help=row["meaning"])
    left, right = st.columns(2)
    with left:
        mix = label_modes(fe.summarise(result, ["mode", "data_quality"]))
        fig = px.bar(mix, x="t_co2e", y="mode", color="data_quality", orientation="h", color_discrete_map=GRADE_COLORS,
                     category_orders={"data_quality": list(fe.GRADES)}, labels={"t_co2e": "t CO2e", "mode": ""})
        fig.update_yaxes(categoryorder="total ascending")
        fig.update_layout(legend=dict(orientation="h", y=-0.2))
        show(fig)
    with right:
        counts = label_modes(fe.summarise(result, ["mode", "data_quality"]))
        fig = px.bar(counts, x="shipments", y="mode", color="data_quality", orientation="h", color_discrete_map=GRADE_COLORS,
                     category_orders={"data_quality": list(fe.GRADES)}, labels={"shipments": "Shipments", "mode": ""})
        fig.update_yaxes(categoryorder="total ascending")
        fig.update_layout(legend=dict(orientation="h", y=-0.2))
        show(fig)
    st.caption("Left: emissions by mode and grade. Right: shipments by mode and grade. Many poorly recorded shipments can matter little "
               "if they are small, and a few can matter a lot.")
    st.dataframe(quality, hide_index=True, column_config={
        **TABLE, "data_quality": "Grade", "meaning": "Meaning", "share_of_shipments": st.column_config.NumberColumn("Share of shipments", format="percent")})

    st.subheader("Where better data would matter most")
    st.caption("Lanes ranked by the emissions that rest on a filled-in weight or a default distance.")
    lanes = fe.summarise(result, "lane")
    lanes["t_on_defaults"] = lanes["t_co2e"] * lanes["share_on_defaults"]
    lanes = lanes.sort_values("t_on_defaults", ascending=False).head(10)
    st.dataframe(lanes[["lane", "shipments", "t_co2e", "t_on_defaults", "share_on_defaults", "g_per_tkm"]], hide_index=True,
                 column_config={**TABLE, "t_on_defaults": st.column_config.NumberColumn("t CO2e on defaults", format="%.1f")})

    st.subheader("Shipments")
    c = st.columns(3)
    grades = c[0].multiselect("Grade", list(fe.GRADES), default=list(fe.GRADES))
    lane = c[1].selectbox("Lane", ["All lanes"] + sorted(result["lane"].unique()))
    view = result[result["data_quality"].isin(grades)] if grades else result
    if lane != "All lanes":
        view = view[view["lane"] == lane]
    view = view.sort_values("kg_co2e", ascending=False)
    st.caption(f"{len(view):,} shipments, largest emissions first" + (" (the first 1,000 are shown)." if len(view) > 1000 else "."))
    st.dataframe(
        label_modes(view.head(1000))[["shipment_id", "ship_date", "mode", "lane", "carrier", "customer", "data_quality", "weight_kg_used",
                                      "weight_source", "distance_km_used", "distance_source", "tonne_km", "kg_co2e", "kg_co2e_low", "kg_co2e_high"]],
        hide_index=True, height=320,
        column_config={"ship_date": st.column_config.DateColumn("Ship date", format="YYYY-MM-DD"), "data_quality": "Grade",
                       "weight_kg_used": st.column_config.NumberColumn("Weight, kg", format="%.1f"),
                       "distance_km_used": st.column_config.NumberColumn("Distance, km", format="%.0f"),
                       "tonne_km": st.column_config.NumberColumn("Tonne-km", format="%.1f"),
                       "kg_co2e": st.column_config.NumberColumn("kg CO2e", format="%.1f"),
                       "kg_co2e_low": st.column_config.NumberColumn("Low", format="%.1f"),
                       "kg_co2e_high": st.column_config.NumberColumn("High", format="%.1f")})
    if len(view):
        one = st.selectbox("Explain one shipment", list(view["shipment_id"].head(1000)))
        st.markdown(fe.explain_shipment(result, one))
    st.download_button("Shipment-level results (CSV)", result.assign(month=result["month"].dt.strftime("%Y-%m")).to_csv(index=False),
                       "freight_emissions_by_shipment.csv", "text/csv")

# ========================================================= WHAT-IF SCENARIOS
elif page == "What-if scenarios":
    st.title("What-if scenarios")
    st.caption("Emissions saved next to the change in freight cost and transit time. The cost and transit assumptions are yours to set; "
               "the defaults are illustrative." + (f" {SIMULATED}" if is_sample else ""))
    tabs = st.tabs(["Mode shift", "LTL consolidation", "Fuller trucks"])
    scenarios = []
    with tabs[0]:
        c = st.columns(3)
        others = [m for m in fe.MODES if m in factors.index]
        from_mode = c[0].selectbox("From", [m for m in others if m in present] or others, format_func=fe.MODE_LABELS.get)
        targets = [m for m in others if m != from_mode]
        to_mode = c[1].selectbox("To", targets, index=targets.index("intermodal") if "intermodal" in targets else 0, format_func=fe.MODE_LABELS.get)
        min_km = c[2].slider("Shortest distance that qualifies, km", 0, 4000, 1200, 100)
        c = st.columns(3)
        moved = c[0].slider("Share of qualifying shipments that move", 0, 100, 50, 5, format="%d%%") / 100
        cost_change = c[1].slider("Freight cost change per shifted shipment", -50, 100, -10, 5, format="%d%%") / 100
        extra_days = c[2].slider("Added transit days", -3.0, 10.0, 2.0, 0.5)
        scenarios.append(fe.mode_shift(result, factors, from_mode, to_mode, min_km, moved, cost_change, extra_days))
    with tabs[1]:
        c = st.columns(4)
        window = c[0].slider("Pooling window, days", 1, 28, 7)
        min_fill = c[1].slider("Least fill of a truck for a pool to go", 10, 100, 50, 5, format="%d%%") / 100
        payload = c[2].number_input("Truck payload, kg", 5000, 30000, 20000, 1000)
        observed = fe.scenarios.observed_truck_rate(result)
        rate = c[3].number_input("Truckload cost per km, $", 0.0, 10.0, float(round(observed, 2)) if pd.notna(observed) else 1.5, 0.05,
                                 help="Starts at the median truckload cost per km in the data when there is one")
        scenarios.append(fe.consolidate_ltl(result, factors, window, min_fill, float(payload), rate))
        st.caption(f"{scenarios[-1].notes['pools']} pools qualify, moving in {scenarios[-1].notes['trucks']} trucks.")
    with tabs[2]:
        c = st.columns(3)
        target_fill = c[0].slider("Load factor to reach", 50, 100, 75, 5, format="%d%%") / 100
        hold = c[1].slider("Days of waiting to build a fuller load", 0.0, 5.0, 1.0, 0.5)
        scenarios.append(fe.improve_load_factor(result, factors, target_fill, hold_days=hold))
        st.caption("Only truckload shipments with a reported load factor below the target are touched. Nothing checks that the freight can "
                   "in fact be combined: a truck may be full by volume before it is full by weight.")

    table = fe.compare(scenarios)
    st.subheader("Side by side")
    k = st.columns(3)
    for i, s in enumerate(scenarios):
        k[i].metric(s.name, f"{s.t_saved:,.0f} t CO2e saved", f"{s.share_of_total:.1%} of the total", delta_color="off")
        k[i].caption(f"Cost {signed_money(s.cost_change)}; transit {s.transit_change:+.1f} days" if s.shipments and pd.notna(s.transit_change)
                     else (f"Cost {signed_money(s.cost_change)}" if s.shipments else "No shipments qualify"))
    left, right = st.columns(2)
    with left:
        fig = go.Figure(go.Bar(
            x=table["t_saved"], y=table["scenario"], orientation="h", marker_color=GREEN,
            error_x=dict(type="data", symmetric=False, array=table["t_saved_high"] - table["t_saved"],
                         arrayminus=table["t_saved"] - table["t_saved_low"], color=DARK, thickness=1.2)))
        fig.update_xaxes(title_text="t CO2e saved, least to most favourable factors")
        fig.update_yaxes(autorange="reversed")
        show(fig, 300)
    with right:
        fig = px.scatter(table, x="cost_change", y="t_saved", size=table["shipments"].clip(lower=1), text="scenario", color_discrete_sequence=[BLUE],
                         labels={"cost_change": "Freight cost change, $", "t_saved": "t CO2e saved"})
        fig.update_traces(textposition="top center")
        fig.add_vline(x=0, line_color=GREY)
        show(fig, 300)
    st.caption("Right: up and to the left is better, more saved for less money. Bubbles are sized by the number of shipments touched. "
               "Each scenario is a separate what-if; do not add them up.")
    st.dataframe(fe.scenario_text(table), hide_index=True,
                 column_config={"scenario": "Scenario", "shipments": "Shipments", "t_co2e_saved": "t CO2e saved (range)",
                                "share_of_total": "Share of total", "cost_change": "Cost change", "transit_days": "Average transit, days",
                                "usd_per_t_saved": "$ per t saved"})
    for s in scenarios:
        with st.expander(s.name):
            st.markdown(f"{s.description}\n\n{s.sentence()}")
            if len(s.detail):
                st.dataframe(s.detail.head(15), hide_index=True, column_config={
                    "shipments": ONE, "t_before": ONE, "t_after": ONE, "t_saved": ONE, "cost_before": USD, "cost_after": USD, "cost_change": USD})

# ============================================================ METHOD & LIMITS
else:
    st.title("Method and limits")
    st.markdown(
        """
**The calculation.** For each shipment: weight in tonnes x distance in km gives tonne-km, and tonne-km x the emission factor of the
mode (grams of CO2e per tonne-km) gives the emissions. This is the common activity-based approach. A factor is taken to describe a
vehicle at a reference load factor with a reference share of empty running. Where a shipment reports its own load factor or empty
running, the result is scaled by *reference load factor / load factor* and by *(1 - reference empty) / (1 - empty)*.

**Gaps.** A missing weight takes the average reported weight of the mode. A missing distance is estimated from the great-circle
distance between origin and destination (from coordinate columns, or a built-in table of 36 US metros) times a circuity for the mode.
When neither works, a default from the factor table is used.

**Data-quality grade.** A: weight and distance both reported. B: weight reported, distance estimated. C: weight filled with the
mode average. D: a weight or distance from the default table. A shipment takes the grade of its weaker input.

**Range.** The low and high values use the low and high factor. A filled-in weight or distance widens them further (by 10% for an
estimated distance, 30% for an averaged weight, 50% for a table default; these margins are settings). The range on a total adds up
the shipment ranges, which assumes that every error falls the same way. It is an outer range, not a confidence interval.

**What-ifs.** Mode shift recalculates qualifying shipments at the other mode's factor and route length. LTL consolidation pools
LTL shipments on a lane within a time window into as few trucks as carry the weight, at the truckload factor for trucks that full.
Fuller trucks scales emissions and cost by *load factor / target*. Cost and transit changes follow from the assumptions you set.

**Target.** The baseline is the first three months; the trend is a least-squares line through the monthly values, extended to the
target month (a year after the last month in the data).

**Limits.**
- The default emission factors are illustrative placeholders. They are not the published values of any agency, standard or
  reporting programme, and they must be replaced before the figures are used for anything.
- The output is an estimate from shipment records. It is not a certified or audited emissions inventory.
- One factor per mode: no vehicle type, fuel, refrigeration or carrier-specific factors unless you fold them into your own table.
- The load-factor adjustment is a plain proportion. It ignores that a lighter vehicle burns somewhat less fuel, and an empty
  kilometre is charged like a loaded one.
- Great-circle distance times a circuity is a rough stand-in for a routed distance, and the table defaults can be far off.
- A mode average says little about one shipment. Filled-in weights are reasonable in total and poor shipment by shipment.
- What-ifs do not check capacity, service commitments, equipment or whether freight can physically be combined.
"""
    )
    st.subheader("Factors in use")
    st.caption("Your own table." if own_factors else fe.FACTOR_NOTE)
    st.dataframe(factors.reset_index(), hide_index=True, column_config={"reference_load_factor": PCT, "reference_empty_running": PCT})
    st.download_button("Factor table template (CSV)", fe.default_factors().reset_index().to_csv(index=False), "factors.csv", "text/csv")

    st.subheader("Shipment columns")
    st.dataframe(pd.DataFrame([
        ("shipment_id", "yes", "Unique identifier"),
        ("ship_date", "yes", "Date the shipment left"),
        ("mode", "yes", "truckload, ltl, intermodal, air, ocean or parcel (TL, FTL, rail, sea and similar are understood)"),
        ("origin, destination", "yes", "Place names, for example 'Columbus, OH'; they define the lane"),
        ("weight_kg (or weight_lb)", "no", "Shipment weight; filled with the mode average when blank"),
        ("distance_km (or distance_miles)", "no", "Distance travelled; estimated when blank"),
        ("carrier, customer", "no", "For the hotspot rankings"),
        ("freight_cost_usd, transit_days", "no", "For the cost and transit side of the what-ifs"),
        ("load_factor", "no", "Share of the vehicle's capacity used, above 0 and up to 1"),
        ("empty_running", "no", "Share of the vehicle's distance run empty, from 0 to below 1"),
        ("origin_lat, origin_lon, dest_lat, dest_lon", "no", "Coordinates in degrees, for places outside the built-in metro table"),
    ], columns=["column", "required", "meaning"]), hide_index=True)
    st.download_button("Current shipments (CSV)", shipments.assign(ship_date=shipments["ship_date"].dt.strftime("%Y-%m-%d")).to_csv(index=False),
                       "shipments.csv", "text/csv")

    if truth is not None:
        st.subheader("Check against the simulated truth")
        st.caption("Only possible because the shipments are simulated: the simulation also drew each shipment's true weight, distance and "
                   "emissions. Error is the estimated total over the true total, less one.")
        check = ev.accuracy(everything, truth)
        st.dataframe(check, hide_index=True, column_config={
            "group": "Group", "shipments": WHOLE, "t_estimated": st.column_config.NumberColumn("Estimated, t", format="%.1f"),
            "t_true": st.column_config.NumberColumn("True, t", format="%.1f"), "error": st.column_config.NumberColumn("Error", format="percent"),
            "tonne_km_error": st.column_config.NumberColumn("Tonne-km error", format="percent"),
            "median_abs_error": st.column_config.NumberColumn("Typical shipment error", format="percent"),
            "in_range": st.column_config.NumberColumn("Shipments in range", format="percent")})
        cover = ev.coverage(everything, truth)
        st.caption(f"The low/high range contains the truth for {cover['shipments']:.0%} of shipments and {cover['mode_months']:.0%} of "
                   f"mode-months. The true factors were drawn close to the defaults, so this says the arithmetic and the gap-filling "
                   "behave, not that the defaults are right.")
