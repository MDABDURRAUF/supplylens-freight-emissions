"""Command line.

    freight-emissions sample --out shipments.csv
    freight-emissions factors --out my_factors.csv
    freight-emissions calculate --data shipments.csv --out emissions.csv
    freight-emissions summary --data shipments.csv --by mode --out by_mode.csv
    freight-emissions hotspots --data shipments.csv --by lane --top 10
    freight-emissions quality --data shipments.csv
    freight-emissions whatif --data shipments.csv --scenario mode-shift --share 0.5
    freight-emissions target --data shipments.csv --reduction 0.10
    freight-emissions report --data shipments.csv --out report.html
    freight-emissions evaluate --seeds 20
"""

from __future__ import annotations

import argparse
import sys

import pandas as pd

from . import __version__, evaluate
from .aggregate import DIMENSIONS, data_quality, defaults_share, headline, hotspots, summarise, target_progress, target_sentence
from .calculate import GRADES, KEY_COLUMNS, calculate_emissions, explain_shipment
from .data import MODES, SchemaError, load_shipments, save_shipments
from .factors import FACTOR_NOTE, NOT_CERTIFIED, default_factors, load_factors, save_factors
from .report import build_report, scenario_text, write_html
from .scenarios import compare, consolidate_ltl, improve_load_factor, mode_shift
from .simulate import generate_sample_data

SCENARIOS = ["mode-shift", "consolidate", "load-factor", "all"]
_ONE, _INT, _PCT = "{:,.1f}".format, "{:,.0f}".format, "{:.1%}".format
_FORMATS = {"shipments": _INT, "tonne_km": _INT, "t_co2e": _ONE, "t_co2e_low": _ONE, "t_co2e_high": _ONE, "share": _PCT, "g_per_tkm": _ONE,
            "share_on_defaults": _PCT, "freight_cost_usd": _INT, "cumulative_share": _PCT, "share_of_shipments": _PCT,
            "t_before": _ONE, "t_after": _ONE, "t_saved": _ONE, "cost_before": _INT, "cost_after": _INT, "cost_change": _INT}


def _show(df: pd.DataFrame, formatters: dict | None = None) -> None:
    """Print a table without its index, months as YYYY-MM."""
    formatters = _FORMATS if formatters is None else formatters
    if "month" in df.columns:
        df = df.assign(month=pd.to_datetime(df["month"]).dt.strftime("%Y-%m"))
    with pd.option_context("display.width", 250, "display.max_columns", None, "display.max_colwidth", 60):
        print(df.to_string(index=False, formatters={c: f for c, f in formatters.items() if c in df.columns}))


def _write(df: pd.DataFrame, path: str | None) -> None:
    """Write a table as CSV when a path was given, dates as text and numbers to three decimals."""
    if not path:
        return
    if "month" in df.columns:
        df = df.assign(month=pd.to_datetime(df["month"]).dt.strftime("%Y-%m"))
    if "ship_date" in df.columns:
        df = df.assign(ship_date=pd.to_datetime(df["ship_date"]).dt.strftime("%Y-%m-%d"))
    df.round(3).to_csv(path, index=False)
    print(f"\nWrote {path}")


def build_parser() -> argparse.ArgumentParser:
    """The argument parser with one subcommand per task."""
    p = argparse.ArgumentParser(prog="freight-emissions", description="Shipment-level freight emissions accounting.")
    p.add_argument("--version", action="version", version=f"freight-emissions {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("sample", help="write a simulated year of shipments to a CSV file")
    s.add_argument("--out", default="shipments.csv")
    s.add_argument("--truth", help="also write the simulated true weight, distance and emissions per shipment to this CSV file")
    s.add_argument("--seed", type=int, default=9)
    s.add_argument("--shipments", type=int, default=4000, help="number of shipments to simulate")

    fa = sub.add_parser("factors", help="print the illustrative factor table, or write it to a CSV file to edit")
    fa.add_argument("--out", help="write the table to this CSV file")

    def common(parser, out: str | None = None):
        parser.add_argument("--data", required=True, help="shipment CSV file")
        parser.add_argument("--factors", help="your own factor table (CSV); without it the illustrative placeholders are used")
        if out:
            parser.add_argument("--out", help=out)

    c = sub.add_parser("calculate", help="emissions, low/high range and data-quality grade for every shipment")
    common(c, "write the shipment-level results to this CSV file")
    c.add_argument("--results-only", action="store_true", help="write only shipment_id and the main calculated columns")
    c.add_argument("--shipment", help="explain the calculation of this shipment_id in a sentence")

    su = sub.add_parser("summary", help="totals and intensity by mode, lane, carrier, customer or month")
    common(su, "write the table to this CSV file")
    su.add_argument("--by", default="mode", choices=DIMENSIONS)

    h = sub.add_parser("hotspots", help="the lanes, carriers, customers or modes that drive the total")
    common(h, "write the table to this CSV file")
    h.add_argument("--by", default="lane", choices=DIMENSIONS)
    h.add_argument("--top", type=int, default=10)

    q = sub.add_parser("quality", help="shipments and emissions by data-quality grade, and how much rests on defaults")
    common(q, "write the table to this CSV file")

    w = sub.add_parser("whatif", help="mode shift, LTL consolidation and fuller trucks: emissions saved against cost and transit time")
    common(w, "write the scenario comparison to this CSV file")
    w.add_argument("--scenario", default="all", choices=SCENARIOS)
    w.add_argument("--lanes-out", help="write the lane-by-lane detail of a single scenario to this CSV file")
    w.add_argument("--from-mode", default="truckload", choices=MODES, help="mode-shift: the mode to move away from")
    w.add_argument("--to-mode", default="intermodal", choices=MODES, help="mode-shift: the mode to move to")
    w.add_argument("--min-km", type=float, default=1200.0, help="mode-shift: shortest distance that qualifies")
    w.add_argument("--share", type=float, default=0.5, help="mode-shift: share of qualifying shipments that move")
    w.add_argument("--cost-change", type=float, default=-0.10, help="mode-shift: relative freight cost change, for example -0.10")
    w.add_argument("--extra-days", type=float, default=2.0, help="mode-shift: added transit days")
    w.add_argument("--window-days", type=int, default=7, help="consolidate: days over which LTL shipments on a lane are pooled")
    w.add_argument("--min-fill", type=float, default=0.5, help="consolidate: least share of a truck's payload a pool must fill")
    w.add_argument("--truck-payload-kg", type=float, default=20000.0, help="consolidate: payload of one truck")
    w.add_argument("--truck-cost-per-km", type=float, help="consolidate: truckload cost per km (default: the median in the data)")
    w.add_argument("--target-load-factor", type=float, default=0.75, help="load-factor: the load factor to reach")
    w.add_argument("--hold-days", type=float, default=1.0, help="load-factor: days of waiting to build a fuller load")

    t = sub.add_parser("target", help="progress against a reduction target, with a straight-line trend")
    common(t, "write the monthly table to this CSV file")
    t.add_argument("--reduction", type=float, default=0.10, help="the reduction against the baseline, for example 0.10")
    t.add_argument("--metric", default="intensity", choices=["intensity", "total"])
    t.add_argument("--baseline-months", type=int, default=3)
    t.add_argument("--due", help="month by which the target is due, YYYY-MM (default: a year after the last month)")

    r = sub.add_parser("report", help="write the freight emissions report as an HTML page")
    common(r)
    r.add_argument("--out", default="report.html")
    r.add_argument("--reduction", type=float, default=0.10)
    r.add_argument("--note", default="", help="a line to print under the title, for example 'Simulated data'")

    e = sub.add_parser("evaluate", help="simulated data only: how far the estimate lands from the simulated truth")
    e.add_argument("--seed", type=int, default=9, help="the simulated year to report on in detail")
    e.add_argument("--seeds", type=int, default=0, help="also repeat on this many simulated years (seeds 1 to N)")
    e.add_argument("--out", help="write the per-seed table to this CSV file")
    return p


def _scenarios(args, result: pd.DataFrame, factors: pd.DataFrame) -> list:
    """The scenarios asked for on the command line, built with its options."""
    made = []
    if args.scenario in ("mode-shift", "all"):
        made.append(mode_shift(result, factors, args.from_mode, args.to_mode, args.min_km, args.share, args.cost_change, args.extra_days))
    if args.scenario in ("consolidate", "all"):
        made.append(consolidate_ltl(result, factors, args.window_days, args.min_fill, args.truck_payload_kg, args.truck_cost_per_km))
    if args.scenario in ("load-factor", "all"):
        made.append(improve_load_factor(result, factors, args.target_load_factor, hold_days=args.hold_days))
    return made


def _evaluate(args) -> None:
    """Print the estimate against the simulated truth for one seed, and optionally a seed check."""
    shipments, truth = generate_sample_data(seed=args.seed, with_truth=True)
    result = calculate_emissions(shipments)
    s, cover = evaluate.summary(args.seed), evaluate.coverage(result, truth)
    print(f"Simulated year, seed {args.seed}: {s['shipments']:,} shipments. Estimated {s['t_estimated']:,.0f} t CO2e "
          f"(range {s['t_low']:,.0f} to {s['t_high']:,.0f}) against a simulated truth of {s['t_true']:,.0f} t: {s['total_error']:+.1%}. "
          f"Tonne-km: {s['tonne_km_error']:+.1%}.\n")
    table = evaluate.accuracy(result, truth)
    signed = "{:+.1%}".format
    _show(table, {"t_estimated": _ONE, "t_true": _ONE, "error": signed, "tonne_km_error": signed, "median_abs_error": _PCT, "in_range": _PCT})
    print("\n".join(f"Grade {g}: {meaning}." for g, meaning in GRADES.items()) + "\n")
    _show(evaluate.by_mode(result, truth), {"t_estimated": _ONE, "t_low": _ONE, "t_high": _ONE, "t_true": _ONE, "error": signed})
    print(f"\nThe low/high range contains the truth for {cover['shipments']:.1%} of shipments, {cover['mode_months']:.1%} of mode-months, "
          f"{cover['lanes']:.1%} of lanes, and the total: {'yes' if cover['total'] else 'no'}.")
    if args.seeds:
        checks = evaluate.seed_check(range(1, args.seeds + 1))
        print("\n" + evaluate.seed_check_text(checks))
        _write(checks, args.out)
    print("\nThis compares the calculation with a simulation's own truth. It says nothing about real shipments.")


def main(argv: list[str] | None = None) -> int:
    """Run one subcommand. Returns 0, or 1 after printing a data or usage problem to stderr."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "sample":
            shipments, truth = generate_sample_data(seed=args.seed, n_shipments=args.shipments, with_truth=True)
            save_shipments(shipments, args.out)
            print(f"Wrote {len(shipments):,} simulated shipments to {args.out}. Not real data.")
            if args.truth:
                truth.round(3).to_csv(args.truth, index=False)
                print(f"Wrote the simulated truth to {args.truth}.")
            return 0
        if args.command == "factors":
            print(FACTOR_NOTE + "\n")
            _show(default_factors().reset_index(), {})
            if args.out:
                print(f"\nWrote {save_factors(default_factors(), args.out)}")
            return 0
        if args.command == "evaluate":
            _evaluate(args)
            return 0
        factors = load_factors(args.factors) if args.factors else default_factors()
        if args.command == "report":
            html = build_report(load_shipments(args.data), factors, note=args.note, reduction=args.reduction)
            print(f"Wrote {write_html(html, args.out)}")
            return 0
        result = calculate_emissions(load_shipments(args.data), factors)
        if args.command == "calculate":
            print(headline(result))
            print(NOT_CERTIFIED + ("" if args.factors else " " + FACTOR_NOTE))
            if args.shipment:
                print("\n" + explain_shipment(result, args.shipment))
            _write(result[KEY_COLUMNS] if args.results_only else result, args.out)
        elif args.command == "summary":
            table = summarise(result, args.by)
            _show(table.head(25))
            if len(table) > 25:
                print(f"... {len(table) - 25} more rows")
            _write(table, args.out)
        elif args.command == "hotspots":
            table = hotspots(result, args.by, args.top)
            print(f"The top {len(table)} by {args.by} account for {table['cumulative_share'].iloc[-1]:.0%} of all emissions.\n")
            _show(table.drop(columns=["t_co2e_low", "t_co2e_high", "freight_cost_usd"]))
            _write(table, args.out)
        elif args.command == "quality":
            share = defaults_share(result)
            print(f"{share['graded_a']:.0%} of emissions come from shipments with a reported weight and distance. "
                  f"{share['estimated_distance']:.0%} rest on an estimated distance, {share['filled_weight']:.0%} on a filled-in weight and "
                  f"{share['default_distance']:.0%} on a default distance. {share['reference_load_factor_truckload']:.0%} of truckload "
                  "emissions were calculated without a reported load factor.\n")
            table = data_quality(result)
            _show(table)
            _write(table, args.out)
        elif args.command == "whatif":
            made = _scenarios(args, result, factors)
            for scenario in made:
                print(scenario.description)
                print(scenario.sentence() + "\n")
            _show(scenario_text(compare(made)), {})
            if len(made) > 1:
                print("\nEach row is a separate what-if; do not add them up.")
            _write(compare(made), args.out)
            if args.lanes_out:
                if len(made) != 1:
                    raise ValueError("--lanes-out needs a single scenario: choose one with --scenario")
                _write(made[0].detail, args.lanes_out)
        elif args.command == "target":
            progress = target_progress(result, args.reduction, args.metric, args.baseline_months, args.due)
            print(target_sentence(progress) + "\n")
            table = progress["monthly"][["month", "shipments", "tonne_km", "t_co2e", "g_per_tkm"]]
            _show(table)
            _write(table, args.out)
    except (SchemaError, ValueError, KeyError, FileNotFoundError, pd.errors.ParserError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
