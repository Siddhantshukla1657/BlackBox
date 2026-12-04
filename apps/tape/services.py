from collections import defaultdict
from datetime import UTC, datetime, timedelta
from statistics import median

from django.db.models import Q

from apps.recorder.models import Channel, Event

from .models import Marker

MIN_GAP_SECONDS = 6 * 3600


def _to_float(val) -> float | None:
    if val is None:
        return None
    return float(val)


def _compute_channel_usual(channel: Channel, events_in_range: list[Event]) -> float | None:
    """Estimate a channel's usual baseline value for the strip's etched reference line."""
    if channel.kind == Channel.Kind.NOTE:
        return None
    if channel.kind == Channel.Kind.TAP:
        return 1.0
    nums = [float(ev.value) for ev in events_in_range if ev.value is not None]
    if not nums:
        return None
    return round(median(nums), 3)


def _compute_gaps(
    events: list[Event],
    start: datetime,
    end: datetime,
    gap_threshold_s: float,
) -> list[dict]:
    """Return missing-signal intervals inside [start, end] longer than gap_threshold_s."""
    gaps: list[dict] = []
    if not events:
        duration_h = round((end - start).total_seconds() / 3600, 1)
        return [{"from": start.isoformat(), "to": end.isoformat(), "hours": duration_h}]

    cursor = start
    for ev in events:
        delta = (ev.occurred_at - cursor).total_seconds()
        if delta > gap_threshold_s:
            gaps.append(
                {
                    "from": cursor.isoformat(),
                    "to": ev.occurred_at.isoformat(),
                    "hours": round(delta / 3600, 1),
                }
            )
        if ev.occurred_at > cursor:
            cursor = ev.occurred_at

    tail_delta = (end - cursor).total_seconds()
    if tail_delta > gap_threshold_s:
        gaps.append(
            {
                "from": cursor.isoformat(),
                "to": end.isoformat(),
                "hours": round(tail_delta / 3600, 1),
            }
        )
    return gaps


def build_tape_window(user, *, start: datetime, end: datetime, px: int = 800) -> dict:
    """Return pixel-bucketed channel series, gaps, and markers for [start, end]."""
    start_utc = start.astimezone(UTC)
    end_utc = end.astimezone(UTC)
    px = max(100, min(4000, int(px)))

    total_seconds = max(1.0, (end_utc - start_utc).total_seconds())
    bucket_seconds = total_seconds / px
    gap_threshold = max(MIN_GAP_SECONDS, bucket_seconds * 2.0)

    events = list(
        Event.objects.select_related("channel")
        .filter(
            user=user,
            voided_at__isnull=True,
            occurred_at__gte=start_utc,
            occurred_at__lte=end_utc,
        )
        .order_by("occurred_at", "id")
    )

    events_by_channel: dict[int, list[Event]] = defaultdict(list)
    for ev in events:
        events_by_channel[ev.channel_id].append(ev)

    channel_ids_with_events = list(events_by_channel.keys())
    channels = list(
        Channel.objects.filter(user=user)
        .filter(Q(archived_at__isnull=True) | Q(id__in=channel_ids_with_events))
        .order_by("sort_order", "id")
    )

    # Pull up to 90 days prior per channel to compute a stable etched baseline
    baseline_start = end_utc - timedelta(days=90)
    baseline_events_by_ch: dict[int, list[Event]] = defaultdict(list)
    baseline_qs = (
        Event.objects.filter(
            user=user,
            voided_at__isnull=True,
            occurred_at__gte=baseline_start,
            occurred_at__lte=end_utc,
        )
        .only("channel_id", "value")
        .order_by("occurred_at")
    )
    for bev in baseline_qs:
        baseline_events_by_ch[bev.channel_id].append(bev)

    channel_payloads: list[dict] = []
    for ch in channels:
        ch_events = events_by_channel.get(ch.pk, [])
        buckets_map: dict[int, list[Event]] = defaultdict(list)
        for ev in ch_events:
            offset = (ev.occurred_at - start_utc).total_seconds()
            idx = min(px - 1, max(0, int(offset / bucket_seconds)))
            buckets_map[idx].append(ev)

        buckets: list[dict] = []
        observed_vals: list[float] = []
        for idx in sorted(buckets_map.keys()):
            b_events = buckets_map[idx]
            b_start = start_utc + timedelta(seconds=idx * bucket_seconds)
            b_end = start_utc + timedelta(seconds=(idx + 1) * bucket_seconds)
            mid_ts = b_start + (b_end - b_start) / 2
            skew = any(ev.has_clock_skew for ev in b_events)
            last_ev = b_events[-1]

            if ch.kind == Channel.Kind.TAP:
                total_tap = sum(float(ev.value or 1) for ev in b_events)
                b_min = b_max = b_med = total_tap
                observed_vals.append(total_tap)
            elif ch.kind == Channel.Kind.NOTE:
                b_min = b_max = b_med = float(len(b_events))
            else:
                vals = [float(ev.value) for ev in b_events if ev.value is not None]
                if vals:
                    b_min = min(vals)
                    b_max = max(vals)
                    b_med = round(median(vals), 3)
                    observed_vals.extend(vals)
                else:
                    b_min = b_max = b_med = 0.0

            buckets.append(
                {
                    "idx": idx,
                    "t": mid_ts.isoformat(),
                    "t_start": b_start.isoformat(),
                    "t_end": b_end.isoformat(),
                    "min": b_min,
                    "max": b_max,
                    "val": b_med,
                    "count": len(b_events),
                    "skew": skew,
                    "sample": {
                        "id": last_ev.pk,
                        "occurred_at": last_ev.occurred_at.isoformat(),
                        "value": _to_float(last_ev.value),
                        "note": last_ev.note,
                        "source": last_ev.source,
                        "has_clock_skew": last_ev.has_clock_skew,
                    },
                }
            )

        usual = _compute_channel_usual(ch, baseline_events_by_ch.get(ch.pk, ch_events))
        data_min = _to_float(ch.min_val)
        data_max = _to_float(ch.max_val)
        if data_min is None and observed_vals:
            data_min = (
                0.0
                if ch.kind in {Channel.Kind.AMOUNT, Channel.Kind.TAP}
                else min(observed_vals)
            )
        if data_max is None and observed_vals:
            data_max = max(observed_vals)

        channel_payloads.append(
            {
                "id": ch.pk,
                "slug": ch.slug,
                "name": ch.name,
                "kind": ch.kind,
                "unit": ch.unit,
                "line_style": ch.line_style,
                "archived": ch.is_archived,
                "min_val": data_min,
                "max_val": data_max,
                "usual": usual,
                "total_events": len(ch_events),
                "buckets": buckets,
                "gaps": _compute_gaps(ch_events, start_utc, end_utc, gap_threshold),
            }
        )

    markers = [
        {
            "id": m.pk,
            "at": m.at.isoformat(),
            "title": m.title,
            "severity": m.severity,
        }
        for m in Marker.objects.filter(
            user=user, at__gte=start_utc, at__lte=end_utc
        ).order_by("at", "id")
    ]

    return {
        "from": start_utc.isoformat(),
        "to": end_utc.isoformat(),
        "px": px,
        "bucket_seconds": bucket_seconds,
        "has_any_events": bool(events),
        "channels": channel_payloads,
        "markers": markers,
    }
