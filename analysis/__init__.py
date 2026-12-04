"""Pure-Python statistical analysis engine for Black Box (no Django imports)."""

from .engine import InsufficientHistoryError, investigate
from .patterns import find_patterns
from .types import (
    AnalysisConfig,
    ChannelSeries,
    FindingResult,
    InvestigationResult,
    PatternResult,
    PatternRunResult,
    Verdict,
)

__all__ = [
    "AnalysisConfig",
    "ChannelSeries",
    "FindingResult",
    "InsufficientHistoryError",
    "InvestigationResult",
    "PatternResult",
    "PatternRunResult",
    "Verdict",
    "find_patterns",
    "investigate",
]
