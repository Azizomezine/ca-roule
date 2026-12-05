"""Forecast and decision statistics added after the pre-registered run (PROTOCOL.md appendix).

`pinball`, `wql` and `coverage` are copied from guillaumevele/ahead-of-time-demo (MIT),
aot/metrics.py:18-36. The paired bootstrap over origins is adapted from the same repo,
aot/backtest.py:45-53 (`relative_mae_ci`): resample whole origins with replacement, keep the
methods paired, take the 2.5 and 97.5 percentiles.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261205


def pinball(y: np.ndarray, q: np.ndarray, level: float) -> np.ndarray:
    diff = y - q
    return np.maximum(level * diff, (level - 1) * diff)


def wql(y: np.ndarray, quantiles: np.ndarray, levels: np.ndarray) -> float:
    """Weighted quantile loss: 2 * sum of pinball losses / sum |y|, averaged over levels.

    `quantiles` has shape (N, Q). For a point forecast repeated at every level this equals
    sum|y - yhat| / sum|y|. Cells where y is NaN are skipped."""
    ok = ~np.isnan(y)
    y = y[ok]
    losses = [2 * pinball(y, quantiles[ok, i], lv).sum() / np.abs(y).sum() for i, lv in enumerate(levels)]
    return float(np.mean(losses))


def pinball_sums(y: np.ndarray, quantiles: np.ndarray, levels: np.ndarray) -> dict:
    """The pieces of `wql` for one origin, so origins can be pooled without keeping every cell.

    `y` is (N,), `quantiles` (N, Q). Cells where y or any quantile is NaN are skipped."""
    y = np.asarray(y, dtype=float).ravel()
    quantiles = np.asarray(quantiles, dtype=float).reshape(len(y), -1)
    ok = ~np.isnan(y) & ~np.isnan(quantiles).any(axis=1)
    return {"pinball": [float(pinball(y[ok], quantiles[ok, i], lv).sum()) for i, lv in enumerate(levels)],
            "abs_y": float(np.abs(y[ok]).sum()), "cells": int(ok.sum())}


def wql_from_sums(parts: list[dict]) -> float:
    """WQL pooled over origins from `pinball_sums` pieces; equals `wql` on the stacked cells."""
    pin = np.sum([p["pinball"] for p in parts], axis=0)
    return float(np.mean(2 * pin / sum(p["abs_y"] for p in parts)))


def coverage(y: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> float:
    ok = ~np.isnan(y)
    return float(np.mean((y[ok] >= lower[ok]) & (y[ok] <= upper[ok])))


def _resample(n: int, resamples: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, n, size=(resamples, n))


def precision_diff_ci(hits_a: np.ndarray, hits_b: np.ndarray, k: int,
                      resamples: int = BOOTSTRAP_RESAMPLES, seed: int = BOOTSTRAP_SEED) -> dict:
    """Top-k precision of A minus B, with a paired bootstrap 95% interval over origins.

    `hits_a[i]` and `hits_b[i]` are the hits of each method among its k flags at origin i."""
    a, b = np.asarray(hits_a, dtype=float), np.asarray(hits_b, dtype=float)
    idx = _resample(len(a), resamples, seed)
    diffs = (a[idx].sum(axis=1) - b[idx].sum(axis=1)) / (k * len(a))
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return {"point": float((a.sum() - b.sum()) / (k * len(a))), "ci95": [float(lo), float(hi)],
            "share_above_zero": float((diffs > 0).mean()), "origins": len(a),
            "resamples": resamples, "seed": seed}


def ratio_ci(num: np.ndarray, den: np.ndarray,
             resamples: int = BOOTSTRAP_RESAMPLES, seed: int = BOOTSTRAP_SEED) -> dict:
    """mean(num) / mean(den) with a paired bootstrap 95% interval over origins.

    For the MAE@60 ratio, `num[i]` and `den[i]` are the two methods' MAE at 60 minutes at
    origin i: the same per-origin means the pre-registered ratio averages."""
    a, b = np.asarray(num, dtype=float), np.asarray(den, dtype=float)
    idx = _resample(len(a), resamples, seed)
    ratios = a[idx].mean(axis=1) / b[idx].mean(axis=1)
    lo, hi = np.percentile(ratios, [2.5, 97.5])
    return {"point": float(a.mean() / b.mean()), "ci95": [float(lo), float(hi)],
            "share_below_0_9": float((ratios <= 0.9).mean()), "origins": len(a),
            "resamples": resamples, "seed": seed}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def input_hashes(data: Path) -> dict:
    """SHA-256 of every input file under `data` (stations.csv and snapshots/*.parquet), keyed by
    path relative to `data`, plus one digest over the sorted (path, hash) list."""
    files = sorted([data / "stations.csv", *(data / "snapshots").glob("*.parquet")])
    files = [f for f in files if f.is_file()]
    per = {str(f.relative_to(data)): sha256_file(f) for f in files}
    combined = hashlib.sha256("".join(f"{k}\t{v}\n" for k, v in per.items()).encode()).hexdigest()
    return {"files": per, "combined": combined, "count": len(per)}
