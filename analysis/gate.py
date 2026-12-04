import math
from dataclasses import dataclass

import numpy as np
from scipy.stats import t as student_t

from .types import Direction, Verdict


@dataclass(frozen=True)
class GateEvaluation:
    verdict: Verdict
    direction: Direction
    score: float | None
    p_value: float | None
    p_adjusted: float | None
    baseline_median: float | None
    baseline_n: int


def robust_z_and_p(window_value: float, baseline: list[float]) -> tuple[float, float, float]:
    """Compute median-based z-score (using MAD) and two-sided Student-t p-value."""
    arr = np.asarray(baseline, dtype=float)
    n = len(arr)
    med = float(np.median(arr))
    mad = float(np.median(np.abs(arr - med)))
    sigma = 1.4826 * mad

    if sigma <= 1e-9:
        # Fallback if >50% of baseline values are identical (e.g., low integer counts)
        iqr = float(np.percentile(arr, 75) - np.percentile(arr, 25))
        std = float(np.std(arr, ddof=1)) if n > 1 else 0.0
        sigma = max(0.7413 * iqr, std)

    if sigma <= 1e-9:
        if math.isclose(window_value, med, rel_tol=1e-9, abs_tol=1e-9):
            return 0.0, 1.0, med
        # Truly constant baseline with a different value
        z = 4.0 if window_value > med else -4.0
    else:
        z = (window_value - med) / sigma

    df = max(1, n - 1)
    p_val = float(2.0 * (1.0 - student_t.cdf(abs(z), df=df)))
    return z, min(1.0, max(0.0, p_val)), med


def benjamini_hochberg(p_values: list[float]) -> list[float]:
    """Return Benjamini-Hochberg FDR-adjusted p-values preserving original order."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda pair: pair[1])
    adjusted = [1.0] * m
    prev = 1.0
    for rank_desc in range(m, 0, -1):
        orig_idx, p = indexed[rank_desc - 1]
        raw_adj = min(1.0, p * m / rank_desc)
        val = min(prev, raw_adj)
        adjusted[orig_idx] = val
        prev = val
    return adjusted


def apply_evidence_gate(
    candidates: list[dict],
    *,
    sufficient_history: bool,
    min_baseline_n: int,
    min_channel_events: int,
    z_threshold: float,
    fdr_alpha: float,
) -> list[GateEvaluation]:
    """Apply sample-size, sparsity, deviation, and BH correction gates."""
    testable_indices: list[int] = []
    raw_scores: dict[int, tuple[float, float, float]] = {}

    for idx, cand in enumerate(candidates):
        baseline: list[float] = cand["baseline"]
        win_val: float | None = cand["window_value"]
        total_events: int = cand["total_baseline_events"]

        if (
            not sufficient_history
            or win_val is None
            or len(baseline) < min_baseline_n
            or total_events < min_channel_events
        ):
            continue

        z, p_val, med = robust_z_and_p(win_val, baseline)
        raw_scores[idx] = (z, p_val, med)
        testable_indices.append(idx)

    p_list = [raw_scores[i][1] for i in testable_indices]
    adj_list = benjamini_hochberg(p_list)
    adj_map = {idx: adj for idx, adj in zip(testable_indices, adj_list, strict=True)}

    results: list[GateEvaluation] = []
    for idx, cand in enumerate(candidates):
        baseline = cand["baseline"]
        if idx not in raw_scores:
            results.append(
                GateEvaluation(
                    verdict=Verdict.INSUFFICIENT_DATA,
                    direction=Direction.NONE,
                    score=None,
                    p_value=None,
                    p_adjusted=None,
                    baseline_median=float(np.median(baseline)) if baseline else None,
                    baseline_n=len(baseline),
                )
            )
            continue

        z, p_val, med = raw_scores[idx]
        p_adj = adj_map[idx]
        if abs(z) >= z_threshold and p_adj <= fdr_alpha:
            verdict = Verdict.OUTSIDE_USUAL
            direction = Direction.HIGHER if z > 0 else Direction.LOWER
        else:
            verdict = Verdict.WITHIN_USUAL
            direction = Direction.NONE

        results.append(
            GateEvaluation(
                verdict=verdict,
                direction=direction,
                score=round(z, 3),
                p_value=p_val,
                p_adjusted=p_adj,
                baseline_median=round(med, 3),
                baseline_n=len(baseline),
            )
        )
    return results
