"""Calibration of P(empty within 60 min), fitted on the week before the held-out week.

    uv run python -m videplein.calibrate            # forecasts 28 calibration origins (~17 min), then fits
    uv run python -m videplein.calibrate --refit    # refits from results/calibration_rows.parquet

Fit period: 2026-11-21 00:00 to 2026-11-28 00:00 Paris time, the same four times a day as the
backtest (28 origins), each forecast reading only slots before its origin. Scored on the
held-out week's stored risk tables (vp.risk_60, split "holdout", written by the backtest).
Only eligible stations count (at least one bike at the origin, a reading in the next hour),
the population the pre-registered decision metric scores. Reported separately: this does not
change the pre-registered pass line, which ranks raw P(empty).

Calibrate on one period, score on the next: FlightRisk (AngadKumar16/reverie-hacks, MIT),
src/evaluate.py:501-562 (isotonic fitted on validation, Brier and mean prediction vs actual
rate on test) and :354-375 (fit only on outcomes already known). Isotonic regression is
rewritten in numpy (pool adjacent violators) instead of scikit-learn, which this project does
not depend on; prediction interpolates linearly and clips at the ends, as sklearn's
IsotonicRegression(out_of_bounds="clip") does.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

import numpy as np
import pandas as pd

from . import backtest
from . import config as C
from .store import Store

FIT_START = pd.Timestamp("2026-11-21 00:00", tz=C.TZ)
FIT_END = pd.Timestamp("2026-11-28 00:00", tz=C.TZ)  # exclusive, = HOLDOUT_START
BINS = 10
ROWS_FILE = "calibration_rows.parquet"
OUT_FILE = "calibration.json"


def origins() -> list[pd.Timestamp]:
    days = pd.date_range(FIT_START, FIT_END - pd.Timedelta(days=1), freq="D")
    return [pd.Timestamp(f"{d:%Y-%m-%d} {t}", tz=C.TZ) for d in days for t in backtest.TIMES]


# --- calibrators ----------------------------------------------------------------------


class Isotonic:
    """Non-decreasing step fit by pool adjacent violators, weighted by repeated x values."""

    def fit(self, x: np.ndarray, y: np.ndarray) -> Isotonic:
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        ux, inv = np.unique(x, return_inverse=True)
        w = np.bincount(inv).astype(float)
        v = np.bincount(inv, weights=y) / w
        vals, wts, sizes = [], [], []
        for vi, wi in zip(v, w):
            vals.append(vi)
            wts.append(wi)
            sizes.append(1)
            while len(vals) > 1 and vals[-2] > vals[-1]:
                wsum = wts[-2] + wts[-1]
                merged = (vals[-2] * wts[-2] + vals[-1] * wts[-1]) / wsum
                size = sizes[-2] + sizes[-1]
                del vals[-1], wts[-1], sizes[-1]
                vals[-1], wts[-1], sizes[-1] = merged, wsum, size
        self.x_, self.y_ = ux, np.repeat(vals, sizes)
        return self

    def predict(self, x: np.ndarray) -> np.ndarray:
        return np.interp(np.asarray(x, dtype=float), self.x_, self.y_)


class Platt:
    """Logistic regression on logit(p): sigmoid(a * logit(p) + b), fitted by Newton steps."""

    EPS = 1e-6

    def _z(self, p: np.ndarray) -> np.ndarray:
        p = np.clip(np.asarray(p, dtype=float), self.EPS, 1 - self.EPS)
        return np.log(p / (1 - p))

    def fit(self, p: np.ndarray, y: np.ndarray, iters: int = 100) -> Platt:
        X = np.column_stack([self._z(p), np.ones(len(p))])
        y = np.asarray(y, dtype=float)
        beta = np.array([1.0, 0.0])
        for _ in range(iters):
            m = 1 / (1 + np.exp(-(X @ beta)))
            hess = X.T @ (X * (m * (1 - m))[:, None]) + 1e-9 * np.eye(2)
            step = np.linalg.solve(hess, X.T @ (y - m))
            beta += step
            if np.abs(step).max() < 1e-10:
                break
        self.a_, self.b_ = float(beta[0]), float(beta[1])
        return self

    def predict(self, p: np.ndarray) -> np.ndarray:
        return 1 / (1 + np.exp(-(self.a_ * self._z(p) + self.b_)))


# --- scores ---------------------------------------------------------------------------


def brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((np.asarray(p, dtype=float) - np.asarray(y, dtype=float)) ** 2))


def log_loss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(np.asarray(p, dtype=float), 1e-7, 1 - 1e-7)
    y = np.asarray(y, dtype=float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def reliability(p: np.ndarray, y: np.ndarray, bins: int = BINS) -> dict:
    """Equal-width bins on [0, 1]: rows, mean prediction and observed rate per bin, and the
    expected calibration error (row-weighted mean gap)."""
    p, y = np.asarray(p, dtype=float), np.asarray(y, dtype=float)
    edges = np.linspace(0, 1, bins + 1)
    b = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    out, ece = [], 0.0
    for i in range(bins):
        m = b == i
        n = int(m.sum())
        row = {"lo": round(float(edges[i]), 2), "hi": round(float(edges[i + 1]), 2), "n": n,
               "mean_pred": None, "observed": None}
        if n:
            row["mean_pred"], row["observed"] = float(p[m].mean()), float(y[m].mean())
            ece += n / len(p) * abs(row["mean_pred"] - row["observed"])
        out.append(row)
    return {"bins": out, "ece": float(ece)}


def scores(p: np.ndarray, y: np.ndarray) -> dict:
    return {"brier": brier(p, y), "log_loss": log_loss(p, y), "mean_pred": float(np.mean(p)),
            **reliability(p, y)}


def evaluate(fit_rows: pd.DataFrame, test_rows: pd.DataFrame) -> dict:
    """Fit both calibrators on `fit_rows`, score raw and calibrated P(empty) on `test_rows`.

    Both frames have the replay.parquet columns; only eligible rows are used."""
    f = fit_rows[fit_rows.eligible.astype(bool)]
    t = test_rows[test_rows.eligible.astype(bool)]
    pf, yf = f.p_empty_60.to_numpy(float), f.went_empty_60.to_numpy(float)
    pt, yt = t.p_empty_60.to_numpy(float), t.went_empty_60.to_numpy(float)
    iso, platt = Isotonic().fit(pf, yf), Platt().fit(pf, yf)
    return {
        "fit": {"origins": int(f.origin.nunique()), "rows": len(f), "positive_rate": float(yf.mean()),
                "brier_raw_in_sample": brier(pf, yf)},
        "test": {"origins": int(t.origin.nunique()), "rows": len(t), "positive_rate": float(yt.mean()),
                 "raw": scores(pt, yt), "isotonic": scores(iso.predict(pt), yt),
                 "platt": scores(platt.predict(pt), yt)},
        "platt_params": {"a": platt.a_, "b": platt.b_},
    }


# --- run ------------------------------------------------------------------------------


def holdout_rows(store: Store) -> pd.DataFrame:
    frames = [store.risk_at(o) for o in backtest.origins()]
    frames = [f for f in frames if len(f)]
    if len(frames) != len(backtest.origins()):
        raise RuntimeError("held-out risk tables missing from vp.risk_60: run the backtest first")
    return pd.concat(frames, ignore_index=True)


def forecast_fit_week(store: Store, log=print) -> tuple[str, pd.DataFrame]:
    grid, stations = store.matrix(), store.stations()
    run_id = backtest.new_run_id("cal-")
    rng = np.random.default_rng(backtest.RANDOM_SEED)  # only the unused random baseline reads it
    rows, t0 = [], time.time()
    for i, o in enumerate(origins()):
        p = backtest.run_origin(grid, stations, o, rng, hist=backtest.checked_history(store, grid, o))
        rows.append(p["_rows"])
        log(f"[{i + 1:2d}/{len(origins())}] {o:%a %d %H:%M}  positives={p['positives']:3d}  ({time.time() - t0:.0f}s)")
    out = pd.concat(rows, ignore_index=True)
    store.write_risk(run_id, "calibration", out)
    return run_id, out


def run(refit: bool = False, log=print) -> dict:
    store = Store.configured()
    try:
        if store.df("SELECT count() AS n FROM vp.status_15m").n[0] == 0:
            store.load()
        path = C.RESULTS / ROWS_FILE
        if refit:
            fit_rows = pd.read_parquet(path)
            run_id = json.loads((C.RESULTS / OUT_FILE).read_text())["run_id"]
        else:
            run_id, fit_rows = forecast_fit_week(store, log)
            C.RESULTS.mkdir(exist_ok=True)
            fit_rows.to_parquet(path, index=False)
        out = {
            "run_id": run_id,
            "model": C.MODEL_ID, "model_revision": C.MODEL_REVISION,
            "fit_period": [str(FIT_START), str(FIT_END)],
            "test_period": [str(C.HOLDOUT_START), str(C.HOLDOUT_END)],
            "note": "Reported separately; does not change the pre-registered pass line.",
            **evaluate(fit_rows, holdout_rows(store)),
        }
        if not refit:
            store.write_run(run_id, "calibration", out)
    finally:
        store.close()
    (C.RESULTS / OUT_FILE).write_text(json.dumps(out, indent=2))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m videplein.calibrate")
    ap.add_argument("--refit", action="store_true", help=f"reuse results/{ROWS_FILE} instead of forecasting")
    out = run(refit=ap.parse_args().refit)
    t = out["test"]
    for k in ("raw", "isotonic", "platt"):
        print(f"{k:9s} brier={t[k]['brier']:.4f}  log_loss={t[k]['log_loss']:.4f}  ece={t[k]['ece']:.4f}  "
              f"mean_pred={t[k]['mean_pred']:.3f}  (observed {t['positive_rate']:.3f}, {t['rows']} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
