from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class Verdict(StrEnum):
    OUTSIDE_USUAL = "outside_usual"
    WITHIN_USUAL = "within_usual"
    INSUFFICIENT_DATA = "insufficient_data"


class Direction(StrEnum):
    HIGHER = "higher"
    LOWER = "lower"
    NONE = "none"


@dataclass(frozen=True)
class AnalysisConfig:
    window_hours: int = 72
    bin_hours: int = 6
    min_baseline_days: int = 28
    max_baseline_days: int = 90
    min_baseline_n: int = 20
    min_channel_events: int = 10
    z_threshold: float = 2.5
    fdr_alpha: float = 0.05
    baseline_mode: str = "rolling_72h"  # rolling_72h | hour_of_day | weekday_weekend
    permutation_shuffles: int = 1000
    pattern_z_threshold: float = 2.0


@dataclass(frozen=True)
class ChannelSeries:
    slug: str
    name: str
    kind: str  # tap | scale | amount | duration | note
    unit: str
    events: list[tuple[datetime, float | None]]


@dataclass(frozen=True)
class FindingResult:
    channel_slug: str
    channel_name: str
    channel_unit: str
    channel_kind: str
    verdict: Verdict
    direction: Direction
    window_value: float | None
    baseline_value: float | None
    score: float | None
    p_value: float | None
    p_adjusted: float | None
    baseline_n: int
    active_days_in_window: int
    text: str


@dataclass(frozen=True)
class InvestigationResult:
    marker_at: datetime
    window_start: datetime
    window_end: datetime
    baseline_days: int
    sufficient_data: bool
    overlap_notes: list[str] = field(default_factory=list)
    findings: list[FindingResult] = field(default_factory=list)
    summary_text: str = ""


@dataclass(frozen=True)
class PatternResult:
    channel_slug: str
    channel_name: str
    direction: Direction
    hits: int
    total_incidents: int
    ordinary_rate: float
    p_value: float
    p_adjusted: float
    text: str


@dataclass(frozen=True)
class PatternRunResult:
    unlocked: bool
    incidents_count: int
    baseline_days: int
    incidents_needed: int
    days_needed: int
    patterns: list[PatternResult] = field(default_factory=list)
    message: str = ""
