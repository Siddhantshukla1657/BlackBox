import random
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from analysis import (
    AnalysisConfig,
    ChannelSeries,
    InsufficientHistoryError,
    Verdict,
    find_patterns,
    investigate,
)
from analysis.narrative import assert_non_causal


def _make_synthetic_channels(
    *,
    mode: str,
    days: int = 90,
    seed: int = 42,
    n_incidents: int = 3,
) -> tuple[list[ChannelSeries], list[datetime]]:
    rng = random.Random(seed)
    start = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    now = start + timedelta(days=days)
    # Place incidents after at least 32 days of warmup when days >= 45
    if days >= 45:
        step = max(7, int((days - 34) / max(1, n_incidents)))
        incidents = [
            (start + timedelta(days=32 + i * step)).replace(hour=14)
            for i in range(n_incidents)
            if 32 + i * step < days
        ]
    else:
        incidents = [(now - timedelta(hours=1))]

    def in_leadup(dt: datetime) -> bool:
        if mode != "planted":
            return False
        return any(timedelta(0) < (inc - dt) <= timedelta(hours=72) for inc in incidents)

    sleep_ev: list[tuple[datetime, float | None]] = []
    caff_ev: list[tuple[datetime, float | None]] = []
    mood_ev: list[tuple[datetime, float | None]] = []
    spend_ev: list[tuple[datetime, float | None]] = []
    commits_ev: list[tuple[datetime, float | None]] = []

    for d in range(days):
        day_dt = start + timedelta(days=d)
        is_weekend = day_dt.weekday() >= 5

        s_dt = day_dt.replace(hour=7, minute=30)
        s_val = max(3.0, min(11.0, round(rng.gauss(5.1 if in_leadup(s_dt) else 7.2, 0.55), 2)))
        sleep_ev.append((s_dt, s_val))

        base_cups = 4 if in_leadup(day_dt.replace(hour=10)) else 2
        cups = max(0, min(7, int(round(rng.gauss(base_cups, 0.7)))))
        for c in range(cups):
            caff_ev.append((day_dt.replace(hour=min(20, 8 + c * 3)), 1.0))

        for h in (9, 21):
            m_dt = day_dt.replace(hour=h)
            mean_m = 2.1 if in_leadup(m_dt) else 3.6
            m_val = max(1.0, min(5.0, round(rng.gauss(mean_m, 0.5) * 2) / 2))
            mood_ev.append((m_dt, m_val))

        if rng.random() < (0.85 if is_weekend else 0.55):
            mean_sp = 950 if is_weekend else 320
            amt = max(20, round(rng.gauss(mean_sp, mean_sp * 0.35)))
            spend_ev.append((day_dt.replace(hour=15), float(amt)))

        if rng.random() < (0.25 if is_weekend else 0.75):
            for k in range(rng.randint(1, 4)):
                commits_ev.append((day_dt.replace(hour=10 + k * 2), 1.0))

    series = [
        ChannelSeries("sleep", "Sleep", "duration", "h", sleep_ev),
        ChannelSeries("caffeine", "Caffeine", "tap", "cup", caff_ev),
        ChannelSeries("mood", "Mood", "scale", "", mood_ev),
        ChannelSeries("spend", "Spend", "amount", "INR", spend_ev),
        ChannelSeries("commits", "Commits", "tap", "commit", commits_ev),
    ]
    return series, incidents


def test_analysis_has_zero_django_imports():
    code = (
        "import sys, analysis; "
        "assert not any(m.startswith('django') for m in sys.modules), "
        "'analysis imported Django!'"
    )
    proc = subprocess.run([sys.executable, "-c", code], check=True)
    assert proc.returncode == 0


def test_null_dataset_false_positive_rate_under_5_percent():
    total_checks = 0
    flagged = 0
    for seed in (11, 22, 33, 44):
        channels, incidents = _make_synthetic_channels(mode="null", days=90, seed=seed)
        for inc in incidents:
            res = investigate(channels, inc, other_markers=incidents)
            for f in res.findings:
                total_checks += 1
                assert_non_causal(f.text)
                if f.verdict == Verdict.OUTSIDE_USUAL:
                    flagged += 1
    assert total_checks >= 50
    assert (flagged / total_checks) <= 0.05


def test_planted_dataset_recovers_at_least_80_percent_drivers():
    channels, incidents = _make_synthetic_channels(mode="planted", days=90, seed=42)
    expected = {
        ("sleep", "lower"),
        ("caffeine", "higher"),
        ("mood", "lower"),
    }
    hits = 0
    total = 0
    for inc in incidents:
        res = investigate(channels, inc, other_markers=incidents)
        by_slug = {f.channel_slug: f for f in res.findings}
        for slug, direction in expected:
            total += 1
            f = by_slug[slug]
            assert_non_causal(f.text)
            if f.verdict == Verdict.OUTSIDE_USUAL and f.direction == direction:
                hits += 1
    assert (hits / total) >= 0.80


def test_under_28_days_yields_all_insufficient_data():
    channels, incidents = _make_synthetic_channels(mode="planted", days=20, seed=5)
    res = investigate(channels, incidents[0])
    assert res.sufficient_data is False
    assert all(f.verdict == Verdict.INSUFFICIENT_DATA for f in res.findings)


def test_marker_inside_first_72_hours_refused():
    channels, _ = _make_synthetic_channels(mode="null", days=5, seed=1)
    too_early = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
    with pytest.raises(InsufficientHistoryError):
        investigate(channels, too_early)


def test_causal_guardrail_rejects_causal_verbs():
    with pytest.raises(ValueError):
        assert_non_causal("Low sleep caused your bad day.")


def test_pattern_sheet_locked_and_null_and_planted():
    channels_null, inc_null = _make_synthetic_channels(mode="null", days=90, seed=7, n_incidents=5)
    locked = find_patterns(channels_null, inc_null[:3])
    assert locked.unlocked is False
    assert "2 more incidents" in locked.message

    null_res = find_patterns(channels_null, inc_null)
    assert null_res.unlocked is True
    assert null_res.patterns == []
    assert "No consistent pattern" in null_res.message

    channels_pl, inc_pl = _make_synthetic_channels(mode="planted", days=90, seed=7, n_incidents=6)
    pl_res = find_patterns(channels_pl, inc_pl, config=AnalysisConfig(permutation_shuffles=400))
    assert pl_res.unlocked is True
    assert any(p.channel_slug == "sleep" for p in pl_res.patterns)
