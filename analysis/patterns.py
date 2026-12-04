from datetime import datetime, timedelta

import numpy as np

from .gate import benjamini_hochberg, robust_z_and_p
from .narrative import assert_non_causal
from .types import AnalysisConfig, ChannelSeries, Direction, PatternResult, PatternRunResult
from .windows import normalize_utc, overlaps_any, summarize_channel_window

MIN_INCIDENTS_FOR_PATTERNS = 5


def find_patterns(
    channels: list[ChannelSeries],
    incidents: list[datetime],
    *,
    config: AnalysisConfig | None = None,
    seed: int = 42,
) -> PatternRunResult:
    """Test whether lead-up deviations recur across >= 5 incidents vs ordinary windows."""
    cfg = config or AnalysisConfig()
    inc_times = sorted(normalize_utc(dt) for dt in incidents)
    all_ts = [normalize_utc(ts) for ch in channels for ts, _ in ch.events]

    baseline_days = 0
    if all_ts:
        baseline_days = max(0, int((max(all_ts) - min(all_ts)).total_seconds() // 86400))

    incidents_needed = max(0, MIN_INCIDENTS_FOR_PATTERNS - len(inc_times))
    days_needed = max(0, cfg.min_baseline_days - baseline_days)

    if incidents_needed > 0 or days_needed > 0:
        parts: list[str] = []
        if incidents_needed > 0:
            noun = "incident" if incidents_needed == 1 else "incidents"
            parts.append(f"{incidents_needed} more {noun}")
        if days_needed > 0:
            noun = "day" if days_needed == 1 else "days"
            parts.append(f"{days_needed} more {noun}")
        return PatternRunResult(
            unlocked=False,
            incidents_count=len(inc_times),
            baseline_days=baseline_days,
            incidents_needed=incidents_needed,
            days_needed=days_needed,
            message=f"Needs {' and '.join(parts)}.",
        )

    win_delta = timedelta(hours=cfg.window_hours)
    earliest = min(all_ts)
    latest = max(all_ts)
    excluded = [(dt - win_delta, dt) for dt in inc_times]

    # Build ordinary non-incident 72h background windows stepped every 24h
    ordinary_windows: list[tuple[datetime, datetime]] = []
    cursor = earliest
    while cursor + win_delta <= latest:
        w_end = cursor + win_delta
        if not overlaps_any(cursor, w_end, excluded):
            ordinary_windows.append((cursor, w_end))
        cursor += timedelta(days=1)

    if len(ordinary_windows) < cfg.min_baseline_n:
        return PatternRunResult(
            unlocked=True,
            incidents_count=len(inc_times),
            baseline_days=baseline_days,
            incidents_needed=0,
            days_needed=0,
            message="No consistent pattern yet. Not enough non-incident windows to compare.",
        )

    rng = np.random.default_rng(seed)
    k = len(inc_times)
    hypotheses: list[dict] = []

    for ch in channels:
        if ch.kind == "note":
            continue
        bg_vals: list[float] = []
        for w_s, w_e in ordinary_windows:
            val, count, _ = summarize_channel_window(ch, w_s, w_e, window_hours=cfg.window_hours)
            if val is not None and (ch.kind in {"tap", "amount"} or count > 0):
                bg_vals.append(val)

        if len(bg_vals) < cfg.min_baseline_n:
            continue

        bg_z = np.array([robust_z_and_p(v, bg_vals)[0] for v in bg_vals], dtype=float)

        inc_vals: list[float] = []
        for inc in inc_times:
            val, count, _ = summarize_channel_window(
                ch, inc - win_delta, inc, window_hours=cfg.window_hours
            )
            if val is not None and (ch.kind in {"tap", "amount"} or count > 0):
                inc_vals.append(val)

        if len(inc_vals) < MIN_INCIDENTS_FOR_PATTERNS:
            continue

        inc_z = np.array([robust_z_and_p(v, bg_vals)[0] for v in inc_vals], dtype=float)

        for direction, mask_fn in (
            (Direction.HIGHER, lambda z: z >= cfg.pattern_z_threshold),
            (Direction.LOWER, lambda z: z <= -cfg.pattern_z_threshold),
        ):
            bg_flags = mask_fn(bg_z).astype(int)
            inc_flags = mask_fn(inc_z).astype(int)
            hits = int(inc_flags.sum())
            if hits < 3:
                continue

            ordinary_rate = float(bg_flags.mean())
            # Permutation test: draw k windows from ordinary windows shuffles times
            n_bg = len(bg_flags)
            exceed = 0
            for _ in range(cfg.permutation_shuffles):
                sample_idx = rng.choice(n_bg, size=min(k, n_bg), replace=False)
                if int(bg_flags[sample_idx].sum()) >= hits:
                    exceed += 1
            p_val = (1.0 + exceed) / (cfg.permutation_shuffles + 1.0)
            hypotheses.append(
                {
                    "channel": ch,
                    "direction": direction,
                    "hits": hits,
                    "total": len(inc_vals),
                    "ordinary_rate": ordinary_rate,
                    "p_value": p_val,
                }
            )

    if not hypotheses:
        return PatternRunResult(
            unlocked=True,
            incidents_count=len(inc_times),
            baseline_days=baseline_days,
            incidents_needed=0,
            days_needed=0,
            message="No consistent pattern yet.",
        )

    adj_ps = benjamini_hochberg([h["p_value"] for h in hypotheses])
    surviving: list[PatternResult] = []
    for hyp, p_adj in zip(hypotheses, adj_ps, strict=True):
        if p_adj <= cfg.fdr_alpha and (hyp["hits"] / hyp["total"]) > hyp["ordinary_rate"]:
            ch = hyp["channel"]
            dir_word = "higher" if hyp["direction"] == Direction.HIGHER else "lower"
            pct = round(hyp["ordinary_rate"] * 100)
            text = (
                f"{dir_word.capitalize()} {ch.name.lower()} appeared before "
                f"{hyp['hits']} of {hyp['total']} incidents ({pct}% of ordinary windows)."
            )
            assert_non_causal(text)
            surviving.append(
                PatternResult(
                    channel_slug=ch.slug,
                    channel_name=ch.name,
                    direction=hyp["direction"],
                    hits=hyp["hits"],
                    total_incidents=hyp["total"],
                    ordinary_rate=round(hyp["ordinary_rate"], 4),
                    p_value=hyp["p_value"],
                    p_adjusted=p_adj,
                    text=text,
                )
            )

    surviving.sort(key=lambda r: (r.p_adjusted, -r.hits))
    msg = (
        ""
        if surviving
        else "No consistent pattern yet."
    )
    return PatternRunResult(
        unlocked=True,
        incidents_count=len(inc_times),
        baseline_days=baseline_days,
        incidents_needed=0,
        days_needed=0,
        patterns=surviving,
        message=msg,
    )
