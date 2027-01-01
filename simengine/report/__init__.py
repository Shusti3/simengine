"""The report: one self-contained HTML file with tables, charts, checks and examples."""

from .html import build_report, outcome_to_dict
from .charts import chart_svg

__all__ = ["build_report", "outcome_to_dict", "chart_svg"]
