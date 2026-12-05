"""Deterministic tools for the agent: candidate truck moves and a greedy baseline plan.

The language model never computes a number. Code lists every move that is physically
possible (donor has spare bikes, receiver has free docks, both within a truck radius)
with its maximum size; the model only chooses among them and explains. The same
split as Nerve's validated query plan (idea only, no code copied).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C


def haversine_m(lat1, lon1, lat2, lon2) -> np.ndarray:
    r = 6_371_000.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dphi, dl = p2 - p1, np.radians(lon2 - lon1)
    a = np.sin(dphi / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


def receivers(risk: pd.DataFrame, k: int = C.ALERT_BUDGET, min_p: float = 0.3) -> pd.DataFrame:
    """The k stations most likely to run empty within the hour (not already empty)."""
    r = risk[(risk.p_empty_60 >= min_p) & (risk.bikes_now > 0) & (risk.docks_now > 0)]
    return r.sort_values(["p_empty_60", "bikes_now"], ascending=[False, True]).head(k)


def donors(risk: pd.DataFrame) -> pd.DataFrame:
    """Stations that keep spare bikes for the next 2 h even at their low (q10) forecast."""
    d = risk.copy()
    d["spare"] = np.floor(np.minimum(d.min_q10_2h, d.bikes_now)) - C.DONOR_KEEP
    return d[(d.spare >= 2) & (d.p_empty_60 < 0.05)]


def candidates(risk: pd.DataFrame, per_receiver: int = 3, full_per_receiver: int = 2,
               min_p_full: float = 0.3) -> list[dict]:
    """Every allowed move: receiver at risk of going empty <- a donor with spare bikes.

    Two kinds, both within the truck radius:
    - "nearest": the receiver's `per_receiver` nearest donors (the greedy baseline uses only these,
      so the pre-registered backtest stays reproducible);
    - "relieves_full": up to `full_per_receiver` more donors that are themselves likely to fill up
      within the hour, so one stop fixes an empty station and frees docks at a full one (Plein)."""
    rec, don = receivers(risk), donors(risk)
    if rec.empty or don.empty:
        return []
    full = don.p_full_60.to_numpy() >= min_p_full
    out = []
    for _, r in rec.iterrows():
        dist = haversine_m(r.lat, r.lon, don.lat.to_numpy(), don.lon.to_numpy())
        order = np.argsort(dist)
        near = list(order[:per_receiver])
        extra = [j for j in order[per_receiver:] if full[j] and dist[j] <= C.DONOR_RADIUS_M][:full_per_receiver]
        need = max(1, int(np.ceil(C.TARGET_BIKES - max(r.q50_60, 0))))
        for j in near + extra:
            if dist[j] > C.DONOR_RADIUS_M:
                continue
            d = don.iloc[j]
            max_bikes = int(min(C.TRUCK_CAPACITY, d.spare, need, r.docks_now))
            if max_bikes < 1:
                continue
            out.append({
                "move_id": f"m{len(out) + 1:02d}",
                "from_id": int(d.station_id), "from_name": d["name"],
                "from_bikes_now": int(d.bikes_now), "from_spare": int(d.spare),
                "from_p_full_60": round(float(d.p_full_60), 2),
                "kind": "nearest" if j in near else "relieves_full",
                "to_id": int(r.station_id), "to_name": r["name"],
                "to_bikes_now": int(r.bikes_now), "to_p_empty_60": round(float(r.p_empty_60), 2),
                "to_minutes_to_empty": None if np.isnan(r.minutes_to_empty) else int(r.minutes_to_empty),
                "distance_m": int(dist[j]), "max_bikes": max_bikes,
            })
    return out


def greedy(cands: list[dict], budget: int = C.TRUCKS * C.STOPS_PER_TRUCK) -> list[dict]:
    """Baseline plan without any language model: highest risk first, nearest donor,
    each receiver served once, donors never drawn below their spare."""
    used_spare: dict[int, int] = {}
    served: set[int] = set()
    plan = []
    nearest = [c for c in cands if c.get("kind", "nearest") == "nearest"]
    for c in sorted(nearest, key=lambda c: (-c["to_p_empty_60"], c["distance_m"])):
        if len(plan) >= budget or c["to_id"] in served:
            continue
        left = c["from_spare"] - used_spare.get(c["from_id"], 0)
        bikes = min(c["max_bikes"], left)
        if bikes < 1:
            continue
        used_spare[c["from_id"]] = used_spare.get(c["from_id"], 0) + bikes
        served.add(c["to_id"])
        plan.append({"move_id": c["move_id"], "bikes": bikes})
    return plan
