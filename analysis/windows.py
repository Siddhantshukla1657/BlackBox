from datetime import UTC, datetime, timedelta
from statistics import median

from .types import ChannelSeries


def normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def overlaps_any(
    start: datetime,
    end: datetime,
    excluded_windows: list[tuple[datetime, datetime]],
) -> bool:
    for ex_start, ex_end in excluded_windows:
        if start < ex_end and end > ex_start:
            return True
    return False


def summarize_channel_window(
    series: ChannelSeries,
    start: datetime,
    end: datetime,
    *,
    window_hours: int = 72,
) -> tuple[float | None, int, int]:
    """Summarize events for one channel inside [start, end).

    Returns (metric_value, event_count, distinct_days_with_events).
    - tap: daily rate (total count / days in window)
    - amount: daily rate (total amount / days in window)
    - scale / duration: median of observed values inside the window
    """
    in_win = [
        (normalize_utc(ts), val)
        for ts, val in series.events
        if start <= normalize_utc(ts) < end
    ]
    if not in_win:
        if series.kind in {"tap", "amount"}:
            return 0.0, 0, 0
        return None, 0, 0

    days_set = {ts.date() for ts, _ in in_win}
    window_days = max(1.0, window_hours / 24.0)

    if series.kind == "tap":
        total = sum(val if val is not None else 1.0 for _, val in in_win)
        return total / window_days, len(in_win), len(days_set)

    if series.kind == "amount":
        vals = [val for _, val in in_win if val is not None]
        if not vals:
            return 0.0, len(in_win), len(days_set)
        return sum(vals) / window_days, len(in_win), len(days_set)

    # scale, duration
    vals = [val for _, val in in_win if val is not None]
    if not vals:
        return None, len(in_win), len(days_set)
    return float(median(vals)), len(in_win), len(days_set)


def build_bin_values(
    series: ChannelSeries,
    start: datetime,
    end: datetime,
    bin_hours: int = 6,
) -> list[tuple[datetime, float | None]]:
    """Slice [start, end) into fixed bin_hours buckets."""
    n_bins = max(1, int((end - start).total_seconds() // (bin_hours * 3600)))
    buckets: list[list[float]] = [[] for _ in range(n_bins)]
    step = bin_hours * 3600

    for ts, val in series.events:
        t = normalize_utc(ts)
        if start <= t < end:
            idx = min(n_bins - 1, max(0, int((t - start).total_seconds() // step)))
            if series.kind == "tap":
                buckets[idx].append(val if val is not None else 1.0)
            elif val is not None:
                buckets[idx].append(val)

    out: list[tuple[datetime, float | None]] = []
    for i, vals in enumerate(buckets):
        b_start = start + timedelta(hours=i * bin_hours)
        if series.kind in {"tap", "amount"}:
            out.append((b_start, float(sum(vals))))
        else:
            out.append((b_start, float(median(vals)) if vals else None))
    return out


def extract_baseline_samples(
    series: ChannelSeries,
    earliest_event: datetime,
    window_start: datetime,
    excluded_windows: list[tuple[datetime, datetime]],
    *,
    window_hours: int = 72,
    max_baseline_days: int = 90,
    baseline_mode: str = "rolling_72h",
) -> list[float]:
    """Collect non-incident baseline observations before window_start."""
    span_start = max(earliest_event, window_start - timedelta(days=max_baseline_days))
    if span_start >= window_start:
        return []

    if baseline_mode == "hour_of_day":
        bins = build_bin_values(series, span_start, window_start, bin_hours=6)
        samples: list[float] = []
        for b_start, val in bins:
            b_end = b_start + timedelta(hours=6)
            if val is None:
                continue
            if not overlaps_any(b_start, b_end, excluded_windows):
                samples.append(val)
        return samples

    # Default: rolling window_hours windows stepped by 24h across non-incident history
    samples = []
    win_delta = timedelta(hours=window_hours)
    cursor = span_start
    while cursor + win_delta <= window_start:
        w_end = cursor + win_delta
        if not overlaps_any(cursor, w_end, excluded_windows):
            val, count, _ = summarize_channel_window(
                series, cursor, w_end, window_hours=window_hours
            )
            # Only include tap/amount windows if the user had logged at all prior/around
            if val is not None and (series.kind in {"tap", "amount"} or count > 0):
                samples.append(val)
        cursor += timedelta(days=1)
    return samples
