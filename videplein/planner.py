"""Deterministic tools for the agent: candidate truck moves and a greedy baseline plan.

The language model never computes a number. Code lists every move that is physically
possible (donor has spare bikes, receiver has free docks, both within a truck radius)
with its maximum size; the model only chooses among them and explains. The same
split as Nerve's validated query plan (idea only, no code copied).
"""

from __future__ import annotations

from itertools import permutations, product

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
    alert = risk.empty_alert if "empty_alert" in risk else risk.p_empty_60 >= min_p
    r = risk[alert & (risk.bikes_now > 0) & (risk.docks_now > 0)]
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
    full = don.full_alert.to_numpy() if "full_alert" in don else don.p_full_60.to_numpy() >= min_p_full
    out = []
    for _, r in rec.iterrows():
        dist = haversine_m(r.lat, r.lon, don.lat.to_numpy(), don.lon.to_numpy())
        order = np.argsort(dist)
        near = list(order[:per_receiver])
        extra = [j for j in order[per_receiver:] if full[j] and dist[j] <= C.DONOR_RADIUS_M][:full_per_receiver]
        need = max(1, int(np.ceil(C.TARGET_BIKES - max(r.q50_60, 0))))
        # The range next to the decision: bikes to stay at TARGET_BIKES in 60 min at the median
        # forecast, and in the low case (q10: 1 chance in 10 the station drains faster).
        need_low = max(need, int(np.ceil(C.TARGET_BIKES - max(r.q10_60, 0))))
        band = {"to_q10_60": round(float(r.q10_60), 1), "to_q50_60": round(float(r.q50_60), 1),
                "to_q90_60": round(float(r.q90_60), 1), "bikes_for_median": need, "bikes_for_q10": need_low}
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
                "distance_m": int(dist[j]), "max_bikes": max_bikes, **band,
                # Coordinates for truck routing (assign_trucks). Not shown to the model.
                "from_lat": float(d.lat), "from_lon": float(d.lon),
                "to_lat": float(r.lat), "to_lon": float(r.lon),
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


# --- truck routes (after validation; deterministic, never the model) ------------------
#
# Own code. The "leave by" idea is Grid Green's best window over a forecast curve
# (datahacks-2026/grid-green, backend/app/services/forecaster.py:177-203), turned around:
# instead of the best start inside a window, the latest start that still reaches every
# receiver before its forecast empty time.

COORD_KEYS = ("from_lat", "from_lon", "to_lat", "to_lon")


def _road_m(lat1, lon1, lat2, lon2) -> float:
    return float(haversine_m(lat1, lon1, lat2, lon2)) * C.ROAD_FACTOR


def _drive_min(road_m: float) -> float:
    return road_m / (C.TRUCK_SPEED_KMH * 1000 / 60)


def _deadline(m: dict) -> int:
    """Minutes until the receiver is forecast to run empty; the horizon end if not forecast."""
    t = m.get("to_minutes_to_empty")
    return int(t) if t is not None else C.HORIZON * 15


def _route(moves: list[dict]) -> dict:
    """One truck doing its moves in this order: pickup at the donor, drop at the receiver,
    then on to the next donor. The clock starts when the truck reaches its first donor
    (the depot is not modelled). Returns the timing and the lateness against deadlines."""
    t, road, stops, slack = 0.0, 0.0, [], []
    prev = None
    for m in moves:
        if prev is not None:
            leg = _road_m(prev["to_lat"], prev["to_lon"], m["from_lat"], m["from_lon"])
            road, t = road + leg, t + _drive_min(leg)
        t += C.STOP_MINUTES
        stops.append({"action": "pickup", "move_id": m["move_id"], "station_id": m["from_id"],
                      "name": m["from_name"], "bikes": m["bikes"], "eta_min": round(t)})
        leg = _road_m(m["from_lat"], m["from_lon"], m["to_lat"], m["to_lon"])
        road, t = road + leg, t + _drive_min(leg) + C.STOP_MINUTES
        stops.append({"action": "drop", "move_id": m["move_id"], "station_id": m["to_id"],
                      "name": m["to_name"], "bikes": m["bikes"], "eta_min": round(t),
                      "deadline_min": _deadline(m)})
        slack.append(_deadline(m) - t)
        prev = m
    late = sum(max(0.0, -s) for s in slack)
    return {"stops": stops, "road_m": road, "minutes": t, "slack": min(slack), "late": late}


def assign_trucks(moves: list[dict], origin: pd.Timestamp, trucks: int = C.TRUCKS,
                  stops_per_truck: int = C.STOPS_PER_TRUCK) -> list[dict]:
    """Split validated moves over the trucks and order each truck's stops.

    Exhaustive search (at most trucks ** moves assignments times the orderings of at most
    `stops_per_truck` moves each, about 2,300 routes for 2 trucks x 3 stops). Objective,
    in order: total minutes late against the receivers' forecast empty times (so the most
    urgent receivers are served first), then total road distance. Ties keep the input order.

    Each move needs from/to coordinates (planner.candidates adds them)."""
    if not moves:
        return []
    if len(moves) > trucks * stops_per_truck:
        raise ValueError(f"{len(moves)} moves exceed {trucks} trucks x {stops_per_truck} stops")
    n = len(moves)
    best_order: dict[tuple[int, ...], tuple[float, float, tuple[int, ...]]] = {}

    def best_for(group: tuple[int, ...]) -> tuple[float, float, tuple[int, ...]]:
        if group not in best_order:
            cands = []
            for perm in permutations(group):
                r = _route([moves[i] for i in perm])
                cands.append((round(r["late"], 6), round(r["road_m"], 3), perm))
            best_order[group] = min(cands)
        return best_order[group]

    best = None
    for assign in product(range(trucks), repeat=n):
        groups = [tuple(i for i in range(n) if assign[i] == k) for k in range(trucks)]
        if any(len(g) > stops_per_truck for g in groups):
            continue
        parts = [best_for(g) if g else (0.0, 0.0, ()) for g in groups]
        key = (round(sum(p[0] for p in parts), 6), round(sum(p[1] for p in parts), 3))
        if best is None or key < best[0]:
            best = (key, [p[2] for p in parts])

    out = []
    for perm in best[1]:
        if not perm:
            continue
        r = _route([moves[i] for i in perm])
        leave = max(0.0, r["slack"])
        for k, s in enumerate(r["stops"], 1):
            s["seq"] = k
        out.append({
            "truck": len(out) + 1,
            "stops": r["stops"],
            "road_km": round(r["road_m"] / 1000, 2),
            "drive_and_handling_min": round(r["minutes"]),
            # Latest departure from the first donor that still beats every forecast empty time.
            "leave_by_min": round(leave),
            "leave_by": (origin + pd.Timedelta(minutes=round(leave))).isoformat(),
            "late_min": round(max(0.0, -r["slack"])),  # > 0: even leaving now, a receiver empties first
            "bikes": int(sum(moves[i]["bikes"] for i in perm)),
        })
    return out


def truck_assumptions() -> dict:
    return {"road_factor": C.ROAD_FACTOR, "speed_kmh": C.TRUCK_SPEED_KMH, "stop_minutes": C.STOP_MINUTES,
            "clock": "starts at each truck's first donor; the depot is not modelled",
            "deadline": "receiver's forecast minutes to empty, else the 2 h horizon"}
