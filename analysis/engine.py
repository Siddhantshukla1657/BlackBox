from datetime import datetime, timedelta

from .gate import apply_evidence_gate
from .narrative import render_finding_text, render_report_summary
from .types import (
    AnalysisConfig,
    ChannelSeries,
    FindingResult,
    InvestigationResult,
    Verdict,
)
from .windows import extract_baseline_samples, normalize_utc, summarize_channel_window


class InsufficientHistoryError(ValueError):
    """Raised when a marker is placed inside the first 72 hours of recorded data."""


def investigate(
    channels: list[ChannelSeries],
    marker_at: datetime,
    *,
    other_markers: list[datetime] | None = None,
    config: AnalysisConfig | None = None,
) -> InvestigationResult:
    """Compare the 72h window ending at marker_at against the user's prior baseline."""
    cfg = config or AnalysisConfig()
    m_at = normalize_utc(marker_at)
    win_delta = timedelta(hours=cfg.window_hours)
    window_start = m_at - win_delta
    window_end = m_at

    prior_timestamps = [
        normalize_utc(ts)
        for ch in channels
        for ts, _ in ch.events
        if normalize_utc(ts) <= m_at
    ]
    if not prior_timestamps:
        raise InsufficientHistoryError(
            "No events exist before this marker. Record at least 72 hours of data first."
        )

    earliest = min(prior_timestamps)
    if (m_at - earliest) < win_delta:
        raise InsufficientHistoryError(
            "Marker is in the first 72 hours of recorded data; wait until 72 hours exist."
        )

    baseline_days = max(0, int((window_start - earliest).total_seconds() // 86400))
    sufficient_history = baseline_days >= cfg.min_baseline_days

    other_list = [normalize_utc(dt) for dt in (other_markers or []) if normalize_utc(dt) != m_at]
    excluded_windows = [(dt - win_delta, dt) for dt in other_list]

    overlap_notes: list[str] = []
    for dt in other_list:
        if abs((m_at - dt).total_seconds()) <= 3600:
            overlap_notes.append(
                f"Another marker exists within 1 hour ({dt.strftime('%Y-%m-%d %H:%M UTC')})."
            )

    comparable = [ch for ch in channels if ch.kind != "note"]
    candidates: list[dict] = []
    for ch in comparable:
        win_val, _, active_days = summarize_channel_window(
            ch, window_start, window_end, window_hours=cfg.window_hours
        )
        baseline_samples = extract_baseline_samples(
            ch,
            earliest,
            window_start,
            excluded_windows,
            window_hours=cfg.window_hours,
            max_baseline_days=cfg.max_baseline_days,
            baseline_mode=cfg.baseline_mode,
        )
        prior_ev_count = sum(
            1 for ts, _ in ch.events if normalize_utc(ts) < window_start
        )
        candidates.append(
            {
                "channel": ch,
                "window_value": win_val,
                "active_days": active_days,
                "baseline": baseline_samples,
                "total_baseline_events": prior_ev_count,
            }
        )

    evaluations = apply_evidence_gate(
        candidates,
        sufficient_history=sufficient_history,
        min_baseline_n=cfg.min_baseline_n,
        min_channel_events=cfg.min_channel_events,
        z_threshold=cfg.z_threshold,
        fdr_alpha=cfg.fdr_alpha,
    )

    findings: list[FindingResult] = []
    for cand, ev in zip(candidates, evaluations, strict=True):
        ch: ChannelSeries = cand["channel"]
        text = render_finding_text(
            channel_name=ch.name,
            channel_kind=ch.kind,
            channel_unit=ch.unit,
            verdict=ev.verdict,
            direction=ev.direction,
            window_value=cand["window_value"],
            baseline_value=ev.baseline_median,
            baseline_n=ev.baseline_n,
            total_baseline_events=cand["total_baseline_events"],
            min_channel_events=cfg.min_channel_events,
            sufficient_history=sufficient_history,
        )
        findings.append(
            FindingResult(
                channel_slug=ch.slug,
                channel_name=ch.name,
                channel_unit=ch.unit,
                channel_kind=ch.kind,
                verdict=ev.verdict,
                direction=ev.direction,
                window_value=(
                    round(cand["window_value"], 3) if cand["window_value"] is not None else None
                ),
                baseline_value=ev.baseline_median,
                score=ev.score,
                p_value=ev.p_value,
                p_adjusted=ev.p_adjusted,
                baseline_n=ev.baseline_n,
                active_days_in_window=cand["active_days"],
                text=text,
            )
        )

    outside_count = sum(1 for f in findings if f.verdict == Verdict.OUTSIDE_USUAL)
    summary_text = render_report_summary(
        sufficient_data=sufficient_history,
        baseline_days=baseline_days,
        min_baseline_days=cfg.min_baseline_days,
        outside_count=outside_count,
    )
    return InvestigationResult(
        marker_at=m_at,
        window_start=window_start,
        window_end=window_end,
        baseline_days=baseline_days,
        sufficient_data=sufficient_history,
        overlap_notes=overlap_notes,
        findings=findings,
        summary_text=summary_text,
    )
