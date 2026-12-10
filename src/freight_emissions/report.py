"""The freight emissions report: a single HTML file with no external resources."""

from __future__ import annotations

from html import escape
from pathlib import Path

import pandas as pd

from .aggregate import data_quality, defaults_share, headline, hotspots, monthly, summarise, target_progress, target_sentence, totals
from .calculate import Rules, ensure_result
from .data import MODE_LABELS
from .factors import FACTOR_NOTE, NOT_CERTIFIED, validate_factors
from .scenarios import Scenario, compare, default_scenarios


def money(x) -> str:
    """Dollars with thousands separators: -$1,234."""
    return "n/a" if x is None or pd.isna(x) else f"{'-' if x < 0 else ''}${abs(x):,.0f}"


def signed_money(x) -> str:
    """Dollars with an explicit sign, for changes: +$1,234."""
    return "n/a" if x is None or pd.isna(x) else f"{'-' if x < 0 else '+'}${abs(x):,.0f}"


def pct(x, digits: int = 0) -> str:
    """A share as a percentage."""
    return "n/a" if x is None or pd.isna(x) else f"{x:.{digits}%}"


def num(x, digits: int = 0) -> str:
    """A number with thousands separators."""
    return "n/a" if x is None or pd.isna(x) else f"{x:,.{digits}f}"


def _one(x) -> str:
    return num(x, 1)


def _month(x) -> str:
    return "" if x is None or pd.isna(x) else f"{pd.Timestamp(x):%b %Y}"


def _mode(x) -> str:
    return MODE_LABELS.get(x, str(x))


_CSS = """
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:#f6f7f9;color:#1c2430}
main{max-width:1040px;margin:0 auto;padding:32px 16px 64px}
h1{margin:0 0 4px;font-size:26px} h2{margin:34px 0 8px;font-size:19px} p,li{line-height:1.5}
p.note{color:#56627a;font-size:14px;margin:0 0 12px}
.lead{font-size:16px;background:#fff;border:1px solid #dfe3ea;border-left:5px solid #2a9d8f;border-radius:8px;padding:14px 16px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0}
.kpi{background:#fff;border:1px solid #dfe3ea;border-radius:8px;padding:14px}
.kpi b{display:block;font-size:21px} .kpi span{font-size:13px;color:#56627a}
.scroll{overflow-x:auto;background:#fff;border:1px solid #dfe3ea;border-radius:8px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:7px 10px;text-align:left;border-bottom:1px solid #edf0f4;vertical-align:top}
th{background:#eef1f6;font-weight:600;white-space:nowrap} td.num{text-align:right;white-space:nowrap}
.caveat{background:#fff8e6;border:1px solid #f0d58a;border-radius:8px;padding:12px 14px;font-size:14px}
.chart{background:#fff;border:1px solid #dfe3ea;border-radius:8px;padding:10px;margin-bottom:12px}
@media print{body{background:#fff}}
"""
_TEXT_COLUMNS = {"mode": _mode, "month": _month}
_HEADERS = {"t_co2e": "t CO2e", "t_co2e_low": "low", "t_co2e_high": "high", "g_per_tkm": "g per tonne-km", "tonne_km": "tonne-km",
            "share_on_defaults": "on defaults", "freight_cost_usd": "freight cost", "share_of_shipments": "share of shipments",
            "data_quality": "grade", "t_saved": "t CO2e saved", "t_saved_low": "low", "t_saved_high": "high",
            "share_of_total": "share of total", "cost_change": "cost change", "transit_change": "transit change, days",
            "usd_per_tonne_saved": "$ per t saved", "g_per_tkm_low": "low", "g_per_tkm_high": "high",
            "cumulative_share": "cumulative share"}
_SUMMARY_FORMATS = {"shipments": num, "tonne_km": num, "t_co2e": _one, "t_co2e_low": _one, "t_co2e_high": _one, "share": lambda v: pct(v, 1),
                    "g_per_tkm": _one, "share_on_defaults": pct, "freight_cost_usd": money, "cumulative_share": pct, "rank": num}


def _table(df: pd.DataFrame, formats: dict | None = None, empty: str = "Nothing to show.") -> str:
    """An HTML table; columns in ``formats`` are right-aligned numbers, everything is escaped."""
    if df is None or df.empty:
        return f'<p class="note">{escape(empty)}</p>'
    formats = formats or {}
    head = "".join(f"<th>{escape(_HEADERS.get(str(c), str(c).replace('_', ' ')))}</th>" for c in df.columns)
    body = []
    for _, row in df.iterrows():
        cells = []
        for c, v in row.items():
            if c in formats:
                cells.append(f'<td class="num">{escape(formats[c](v))}</td>')
            else:
                cells.append(f"<td>{escape(_TEXT_COLUMNS.get(c, str)(v))}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def _kpis(items) -> str:
    return '<div class="kpis">' + "".join(f'<div class="kpi"><b>{escape(v)}</b><span>{escape(k)}</span></div>' for k, v in items) + "</div>"


def _page(title: str, subtitle: str, body: str) -> str:
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{escape(title)}</title><style>{_CSS}</style></head><body><main><h1>{escape(title)}</h1>"
            f'<p class="note">{escape(subtitle)}</p>{body}</main></body></html>')


def _bar_chart(labels, values, lows, highs, unit: str = "t CO2e", width: int = 980) -> str:
    """Inline SVG: one horizontal bar per label, with a thin line from the low to the high value."""
    labels, values, lows, highs = list(labels), [float(v) for v in values], [float(v) for v in lows], [float(v) for v in highs]
    if not values or max(highs) <= 0:
        return ""
    left, right, row = 190, 90, 26
    height = row * len(values) + 12
    scale = (width - left - right) / max(highs)
    parts = []
    for i, (label, v, lo, hi) in enumerate(zip(labels, values, lows, highs)):
        y = 6 + i * row
        parts.append(f'<text x="{left - 8}" y="{y + 15}" font-size="12" text-anchor="end" fill="#1c2430">{escape(str(label)[:30])}</text>'
                     f'<rect x="{left}" y="{y + 3}" width="{max(v * scale, 1):.1f}" height="16" fill="#2a9d8f" rx="2"/>'
                     f'<line x1="{left + lo * scale:.1f}" x2="{left + hi * scale:.1f}" y1="{y + 11}" y2="{y + 11}" stroke="#1c2430" stroke-width="1.5"/>'
                     f'<text x="{left + hi * scale + 6:.1f}" y="{y + 15}" font-size="11" fill="#56627a">{v:,.0f}</text>')
    return (f'<div class="chart"><svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="{escape(unit)} with low and high range">'
            f'{"".join(parts)}</svg></div>')


def _line_chart(months, values, target: float | None = None, label: str = "", width: int = 980, height: int = 210) -> str:
    """Inline SVG: a monthly line, with an optional dashed target level."""
    months, values = list(months), [float(v) for v in values]
    if len(values) < 2:
        return ""
    left, right, top, bottom = 46, 12, 12, 24
    lowest = min(values + ([target] if target is not None else []))
    highest = max(values + ([target] if target is not None else []))
    pad = (highest - lowest) * 0.15 or 1.0
    lowest, highest = lowest - pad, highest + pad
    x = lambda i: left + (width - left - right) * i / (len(values) - 1)  # noqa: E731
    y = lambda v: top + (height - top - bottom) * (1 - (v - lowest) / (highest - lowest))  # noqa: E731
    ticks = [lowest + (highest - lowest) * k / 4 for k in range(5)]
    grid = "".join(f'<line x1="{left}" x2="{width - right}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#edf0f4"/>'
                   f'<text x="{left - 6}" y="{y(v) + 4:.1f}" font-size="11" text-anchor="end" fill="#56627a">{v:,.0f}</text>' for v in ticks)
    points = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(values))
    step = max(1, len(months) // 12)
    labels = "".join(f'<text x="{x(i):.1f}" y="{height - 6}" font-size="11" text-anchor="middle" fill="#56627a">{_month(m)}</text>'
                     for i, m in enumerate(months) if i % step == 0)
    goal = ""
    if target is not None:
        goal = (f'<line x1="{left}" x2="{width - right}" y1="{y(target):.1f}" y2="{y(target):.1f}" stroke="#d1495b" stroke-dasharray="6 4"/>'
                f'<text x="{width - right - 4}" y="{y(target) - 5:.1f}" font-size="11" text-anchor="end" fill="#d1495b">target {target:,.1f}</text>')
    return (f'<div class="chart"><svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="{escape(label)}">'
            f'{grid}{goal}<polyline points="{points}" fill="none" stroke="#3a6ea5" stroke-width="2"/>{labels}</svg></div>')


def scenario_text(table: pd.DataFrame) -> pd.DataFrame:
    """The scenario comparison with each figure written in its own unit (tonnes, dollars, days)."""
    out = pd.DataFrame({"scenario": table["scenario"], "shipments": table["shipments"].map(num)})
    out["t_co2e_saved"] = [f"{num(v)} ({num(lo)} to {num(hi)})" for v, lo, hi in zip(table["t_saved"], table["t_saved_low"], table["t_saved_high"])]
    out["share_of_total"] = table["share_of_total"].map(lambda v: pct(v, 1))
    out["cost_change"] = [f"{signed_money(c)} ({c / b:+.0%})" if pd.notna(c) and b else "n/a" for c, b in zip(table["cost_change"], table["cost_before"])]
    out["transit_days"] = [f"{a:.1f} to {b:.1f}" if pd.notna(a) and pd.notna(b) else "n/a" for a, b in zip(table["transit_before"], table["transit_after"])]
    out["usd_per_t_saved"] = table["usd_per_tonne_saved"].map(signed_money)
    return out


def build_report(shipments: pd.DataFrame, factors: pd.DataFrame | None = None, rules: Rules | None = None, note: str = "",
                 reduction: float = 0.10, scenarios: list[Scenario] | None = None, top: int = 10) -> str:
    """The freight emissions report as an HTML page.

    Headline and totals with the low/high range, emissions and intensity by mode and by month, progress
    against a ``reduction`` target, the lanes, carriers and customers that drive the total, data quality, the
    what-if scenarios (the three defaults unless ``scenarios`` is given), the factor table used and the method.
    ``shipments`` may be a plain shipment table or the output of ``calculate_emissions``.
    """
    f = validate_factors(factors)
    result = ensure_result(shipments, f, rules)
    t, share = totals(result), defaults_share(result)
    body = f'<p class="lead">{escape(headline(result))}</p>'
    body += _kpis([("t CO2e, estimated", num(t["t_co2e"])), ("low to high", f"{num(t['t_co2e_low'])} to {num(t['t_co2e_high'])}"),
                   ("g CO2e per tonne-km", _one(t["g_per_tkm"])), ("million tonne-km", _one(t["tonne_km"] / 1e6)),
                   ("shipments", num(t["shipments"])), ("of emissions on defaults", pct(share["graded_c_or_d"])),
                   ("freight cost", money(t["freight_cost_usd"]))])
    body += f'<p class="caveat">{escape(NOT_CERTIFIED)} {escape(FACTOR_NOTE)}</p>'

    by_mode = summarise(result, "mode")
    body += ("<h2>By mode</h2><p class=\"note\">Bars are the estimate; the thin line runs from the low to the high value. "
             "\"On defaults\" is the share of the mode's emissions from shipments with a filled-in weight or a default distance.</p>")
    body += _bar_chart(by_mode["mode"].map(_mode), by_mode["t_co2e"], by_mode["t_co2e_low"], by_mode["t_co2e_high"])
    body += _table(by_mode, _SUMMARY_FORMATS)

    months = monthly(result)
    body += "<h2>By month</h2><p class=\"note\">Grams of CO2e per tonne-km, month by month.</p>"
    try:
        progress = target_progress(result, reduction=reduction)
    except ValueError as exc:
        progress = None
        body += _line_chart(months["month"], months["g_per_tkm"], label="Intensity by month")
        body += f'<p class="note">No target position: {escape(str(exc))}.</p>'
    else:
        body += _line_chart(months["month"], months["g_per_tkm"], progress["target"], "Intensity by month against the target")
    body += _table(months[["month", "shipments", "tonne_km", "t_co2e", "t_co2e_low", "t_co2e_high", "g_per_tkm"]], _SUMMARY_FORMATS)
    if progress is not None:
        body += f"<h2>Progress against a {reduction:.0%} reduction target</h2><p>{escape(target_sentence(progress))}</p>"
        body += ('<p class="note">A straight line through a year of months is a rough guide. It does not know about seasons, '
                 "changes in what is shipped, or plans.</p>")

    columns = ["rank", "shipments", "tonne_km", "t_co2e", "share", "cumulative_share", "g_per_tkm", "share_on_defaults"]
    for by, title in (("lane", "lanes"), ("carrier", "carriers"), ("customer", "customers")):
        table = hotspots(result, by, top)
        body += (f"<h2>Hotspots: the {min(top, len(table))} {title} with the most emissions</h2>"
                 f'<p class="note">Together they account for {pct(table["cumulative_share"].iloc[-1])} of the total.</p>')
        body += _table(table[[columns[0], by] + columns[1:]], _SUMMARY_FORMATS)

    quality = data_quality(result)
    body += ("<h2>Data quality</h2>"
             f"<p>{pct(share['graded_a'])} of emissions come from shipments with a reported weight and distance (grade A). "
             f"{pct(share['estimated_distance'])} rest on a distance estimated from the great-circle distance, "
             f"{pct(share['filled_weight'])} on a filled-in weight and {pct(share['default_distance'])} on a default distance. "
             f"{pct(share['reference_load_factor_truckload'])} of truckload emissions were calculated without a reported load factor.</p>")
    body += _table(quality, {"shipments": num, "share_of_shipments": pct, "t_co2e": _one, "share": lambda v: pct(v, 1), "g_per_tkm": _one})

    scenarios = default_scenarios(result, f) if scenarios is None else scenarios
    body += ("<h2>What-if scenarios</h2><p class=\"note\">Each row is a separate what-if; do not add them up. The range on the saving "
             "takes the least and the most favourable combination of the low and high factors. Cost and transit changes follow "
             "from the stated assumptions.</p>")
    body += _table(scenario_text(compare(scenarios)), {c: str for c in ("shipments", "t_co2e_saved", "share_of_total", "cost_change",
                                                                         "transit_days", "usd_per_t_saved")})
    body += "<ul>" + "".join(f"<li>{escape(s.description)}</li>" for s in scenarios) + "</ul>"

    used = f.loc[[m for m in f.index if m in set(result["mode"])]].reset_index()
    body += f'<h2>Factors used</h2><p class="note">{escape(FACTOR_NOTE)}</p>'
    body += _table(used, {"g_per_tkm": _one, "g_per_tkm_low": _one, "g_per_tkm_high": _one, "reference_load_factor": pct,
                          "reference_empty_running": pct, "circuity": lambda v: num(v, 2), "default_weight_kg": num, "default_distance_km": num})
    body += ("<h2>Method</h2><p>Each shipment: weight in tonnes x distance in km x the factor of its mode in grams of CO2e per "
             "tonne-km. A reported load factor or empty-running share adjusts the result against what the factor assumes. A missing "
             "weight takes the average reported weight of the mode; a missing distance is estimated from the great-circle distance "
             "between origin and destination times a circuity; failing that, a table default is used. The low and high values use "
             "the low and high factor and are widened for filled-in inputs. The range on a total adds up the shipment ranges, which "
             "assumes that all errors fall the same way: it is an outer range, not a confidence interval.</p>")
    subtitle = (f"SupplyLens Freight Emissions. {t['shipments']:,} shipments, {t['first_date']:%d %B %Y} to {t['last_date']:%d %B %Y}."
                + (f" {note}" if note else ""))
    return _page("Freight emissions report", subtitle, body)


def write_html(html: str, path) -> Path:
    """Write a report to disk as UTF-8."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path
