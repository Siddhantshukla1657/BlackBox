import re

from .types import Direction, Verdict

FORBIDDEN_CAUSAL_PATTERNS = (
    r"\bcaused\b",
    r"\bcause\b",
    r"\bcauses\b",
    r"\bbecause of\b",
    r"\bled to\b",
    r"\bleads to\b",
    r"\btriggered\b",
    r"\btrigger\b",
    r"\bresulted in\b",
    r"\bproduced\b",
    r"\bdue to\b",
)


def assert_non_causal(text: str) -> None:
    """Guardrail verifying rendered prose never implies causality."""
    lower = text.lower()
    for pat in FORBIDDEN_CAUSAL_PATTERNS:
        if re.search(pat, lower):
            raise ValueError(f"Causal phrasing detected in analysis text: {pat!r} in {text!r}")


def format_metric(val: float | None, kind: str, unit: str) -> str:
    if val is None:
        return "—"
    if kind in {"tap", "amount"}:
        unit_part = f" {unit}" if unit else ""
        return f"{val:.1f}{unit_part}/day"
    unit_part = f" {unit}" if unit else ""
    return f"{val:.1f}{unit_part}"


def render_finding_text(
    *,
    channel_name: str,
    channel_kind: str,
    channel_unit: str,
    verdict: Verdict,
    direction: Direction,
    window_value: float | None,
    baseline_value: float | None,
    baseline_n: int,
    total_baseline_events: int,
    min_channel_events: int,
    sufficient_history: bool,
) -> str:
    if verdict == Verdict.INSUFFICIENT_DATA:
        if not sufficient_history:
            text = (
                f"{channel_name} was not compared because fewer than 28 days "
                "of baseline data exist."
            )
        elif total_baseline_events < min_channel_events:
            text = (
                f"{channel_name} was too sparse to compare "
                f"({total_baseline_events} prior entries; at least {min_channel_events} needed)."
            )
        else:
            text = (
                f"{channel_name} had too few baseline windows to compare "
                f"(n = {baseline_n}; at least 20 needed)."
            )
        assert_non_causal(text)
        return text

    before_str = format_metric(window_value, channel_kind, channel_unit)
    usual_str = format_metric(baseline_value, channel_kind, channel_unit)

    if verdict == Verdict.OUTSIDE_USUAL:
        comp = "higher" if direction == Direction.HIGHER else "lower"
        text = (
            f"{channel_name} was {comp} than your usual in the 72 hours before this marker "
            f"({before_str} vs usual {usual_str}, n = {baseline_n})."
        )
    else:
        text = (
            f"{channel_name} stayed within your usual range before this marker "
            f"({before_str} vs usual {usual_str}, n = {baseline_n})."
        )

    assert_non_causal(text)
    return text


def render_report_summary(
    *,
    sufficient_data: bool,
    baseline_days: int,
    min_baseline_days: int,
    outside_count: int,
) -> str:
    if not sufficient_data:
        text = (
            f"Insufficient baseline history ({baseline_days} of {min_baseline_days} days needed). "
            "All channels are held as insufficient data until more days are recorded."
        )
    elif outside_count == 0:
        text = "Nothing in the 72 hours before this marker stood out from your usual pattern."
    elif outside_count == 1:
        text = "1 channel sat outside your usual range in the 72 hours before this marker."
    else:
        text = (
            f"{outside_count} channels sat outside your usual range "
            "in the 72 hours before this marker."
        )
    assert_non_causal(text)
    return text
