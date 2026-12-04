from collections import defaultdict
from datetime import UTC, timedelta

import numpy as np
import scipy
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from analysis import AnalysisConfig, ChannelSeries, find_patterns, investigate
from analysis.narrative import format_metric
from apps.recorder.models import Channel, Event, EventRevision
from apps.tape.models import Marker

from .models import Finding, PatternRun, Report
from .svg import render_72h_svg


def _next_report_code(year: int) -> str:
    prefix = f"BB-{year}-"
    existing = (
        Report.objects.filter(code__startswith=prefix)
        .order_by("-code")
        .values_list("code", flat=True)
        .first()
    )
    seq = 1
    if existing:
        try:
            seq = int(existing.split("-")[-1]) + 1
        except ValueError:
            seq = Report.objects.filter(code__startswith=prefix).count() + 1
    return f"{prefix}{seq:04d}"


def _load_channel_series(user, *, up_to=None) -> list[ChannelSeries]:
    ev_qs = Event.objects.filter(user=user, voided_at__isnull=True).select_related("channel")
    if up_to is not None:
        ev_qs = ev_qs.filter(occurred_at__lte=up_to)
    events_by_ch: dict[int, list[tuple]] = defaultdict(list)
    for ev in ev_qs.order_by("occurred_at"):
        val = float(ev.value) if ev.value is not None else None
        events_by_ch[ev.channel_id].append((ev.occurred_at.astimezone(UTC), val))

    ch_ids_with_events = list(events_by_ch.keys())
    channels = (
        Channel.objects.filter(user=user)
        .filter(Q(archived_at__isnull=True) | Q(id__in=ch_ids_with_events))
        .order_by("sort_order", "id")
    )
    return [
        ChannelSeries(
            slug=ch.slug,
            name=ch.name,
            kind=ch.kind,
            unit=ch.unit,
            events=events_by_ch.get(ch.pk, []),
        )
        for ch in channels
    ]


def _config_snapshot_dict(cfg: AnalysisConfig) -> dict:
    return {
        "window_hours": cfg.window_hours,
        "bin_hours": cfg.bin_hours,
        "min_baseline_days": cfg.min_baseline_days,
        "max_baseline_days": cfg.max_baseline_days,
        "min_baseline_n": cfg.min_baseline_n,
        "min_channel_events": cfg.min_channel_events,
        "z_threshold": cfg.z_threshold,
        "fdr_alpha": cfg.fdr_alpha,
        "baseline_mode": cfg.baseline_mode,
        "numpy_version": np.__version__,
        "scipy_version": scipy.__version__,
    }


def create_report(marker: Marker, *, config: AnalysisConfig | None = None) -> Report:
    """Run pure-Python investigation on marker and persist an immutable Report snapshot."""
    cfg = config or AnalysisConfig()
    series = _load_channel_series(marker.user, up_to=marker.at)
    other_markers = list(
        Marker.objects.filter(user=marker.user)
        .exclude(pk=marker.pk)
        .values_list("at", flat=True)
    )
    result = investigate(series, marker.at, other_markers=other_markers, config=cfg)

    window_series = [
        ChannelSeries(
            slug=ch.slug,
            name=ch.name,
            kind=ch.kind,
            unit=ch.unit,
            events=[
                (ts, v)
                for ts, v in ch.events
                if result.window_start <= ts <= result.window_end
            ],
        )
        for ch in series
    ]
    svg_strip = render_72h_svg(
        window_series, result.window_start, result.window_end, marker.title
    )

    with transaction.atomic():
        year = timezone.now().year
        code = _next_report_code(year)
        report = Report.objects.create(
            user=marker.user,
            marker=marker,
            code=code,
            marker_title=marker.title,
            marker_at=marker.at,
            window_start=result.window_start,
            window_end=result.window_end,
            baseline_days=result.baseline_days,
            sufficient_data=result.sufficient_data,
            summary_text=result.summary_text,
            overlap_notes=result.overlap_notes,
            svg_strip=svg_strip,
            config_snapshot=_config_snapshot_dict(cfg),
        )
        for idx, f in enumerate(result.findings):
            Finding.objects.create(
                report=report,
                channel_slug=f.channel_slug,
                channel_name=f.channel_name,
                channel_unit=f.channel_unit,
                channel_kind=f.channel_kind,
                verdict=f.verdict.value,
                direction=f.direction.value,
                window_value=f.window_value,
                baseline_value=f.baseline_value,
                window_display=format_metric(f.window_value, f.channel_kind, f.channel_unit),
                baseline_display=(
                    format_metric(f.baseline_value, f.channel_kind, f.channel_unit)
                    if result.sufficient_data and f.verdict.value != "insufficient_data"
                    else "—"
                ),
                score=f.score,
                p_value=f.p_value,
                p_adjusted=f.p_adjusted,
                baseline_n=f.baseline_n,
                text=f.text,
                sort_order=idx,
            )
    return report


def has_source_data_changed(report: Report) -> bool:
    """Detect whether events inside the report's 72h window were added, edited, or voided later."""
    in_window = Event.objects.filter(
        user=report.user,
        occurred_at__gte=report.window_start,
        occurred_at__lte=report.window_end,
    )
    latest_event_change = in_window.aggregate(
        max_recv=Max("received_at"),
        max_void=Max("voided_at"),
    )
    if (
        latest_event_change["max_recv"]
        and latest_event_change["max_recv"] > report.created_at
    ):
        return True
    if (
        latest_event_change["max_void"]
        and latest_event_change["max_void"] > report.created_at
    ):
        return True

    latest_rev = EventRevision.objects.filter(
        event__user=report.user,
    ).filter(
        Q(prev_occurred_at__gte=report.window_start, prev_occurred_at__lte=report.window_end)
        | Q(new_occurred_at__gte=report.window_start, new_occurred_at__lte=report.window_end)
    ).aggregate(max_edit=Max("edited_at"))
    if latest_rev["max_edit"] and latest_rev["max_edit"] > report.created_at:
        return True
    return False


def run_pattern_analysis(user, *, config: AnalysisConfig | None = None) -> PatternRun:
    """Execute cross-incident pattern analysis and persist a PatternRun cache."""
    cfg = config or AnalysisConfig()
    series = _load_channel_series(user)
    incidents = list(Marker.objects.filter(user=user).values_list("at", flat=True))
    res = find_patterns(series, incidents, config=cfg)

    patterns_data = [
        {
            "channel_slug": p.channel_slug,
            "channel_name": p.channel_name,
            "direction": p.direction.value,
            "hits": p.hits,
            "total_incidents": p.total_incidents,
            "ordinary_rate": p.ordinary_rate,
            "ordinary_pct": round(p.ordinary_rate * 100),
            "p_value": p.p_value,
            "p_adjusted": p.p_adjusted,
            "text": p.text,
        }
        for p in res.patterns
    ]
    return PatternRun.objects.create(
        user=user,
        unlocked=res.unlocked,
        incidents_count=res.incidents_count,
        baseline_days=res.baseline_days,
        incidents_needed=res.incidents_needed,
        days_needed=res.days_needed,
        patterns_json=patterns_data,
        message=res.message,
        config_snapshot=_config_snapshot_dict(cfg),
    )


def purge_old_demo_reports(user) -> int:
    """Keep demo reports bounded during live portfolio traffic."""
    cutoff = timezone.now() - timedelta(days=1)
    deleted, _ = Report.objects.filter(user=user, created_at__lt=cutoff).delete()
    return deleted
