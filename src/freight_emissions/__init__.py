"""SupplyLens Freight Emissions: shipment-level freight emissions accounting."""

__version__ = "0.1.0"

from . import evaluate  # noqa: E402
from .aggregate import (DIMENSIONS, data_quality, defaults_share, headline, hotspots, monthly, summarise, target_progress,  # noqa: E402
                        target_sentence, totals)
from .calculate import GRADES, KEY_COLUMNS, RESULT_COLUMNS, Rules, calculate_emissions, explain_shipment  # noqa: E402
from .data import (METROS, MODE_LABELS, MODES, SchemaError, great_circle_km, load_shipments, save_shipments,  # noqa: E402
                   validate_shipments)
from .factors import (FACTOR_NOTE, ILLUSTRATIVE_FACTORS, NOT_CERTIFIED, default_factors, load_factors, save_factors,  # noqa: E402
                      validate_factors)
from .report import build_report, scenario_text, write_html  # noqa: E402
from .scenarios import Scenario, compare, consolidate_ltl, default_scenarios, improve_load_factor, mode_shift  # noqa: E402
from .simulate import generate_sample_data  # noqa: E402

__all__ = [
    "DIMENSIONS", "FACTOR_NOTE", "GRADES", "ILLUSTRATIVE_FACTORS", "KEY_COLUMNS", "METROS", "MODES", "MODE_LABELS", "NOT_CERTIFIED", "RESULT_COLUMNS",
    "Rules", "Scenario", "SchemaError", "build_report", "calculate_emissions", "compare", "consolidate_ltl", "data_quality",
    "default_factors", "default_scenarios", "defaults_share", "evaluate", "explain_shipment", "generate_sample_data",
    "great_circle_km", "headline", "hotspots", "improve_load_factor", "load_factors", "load_shipments", "mode_shift", "monthly",
    "save_factors", "save_shipments", "scenario_text", "summarise", "target_progress", "target_sentence", "totals",
    "validate_factors", "validate_shipments", "write_html",
]
