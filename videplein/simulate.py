"""What-if replay: the same real two hours, with and without the approved moves.

Both arms read one recorded tape (the real 15-minute bike counts after the origin),
so neither can change what riders did: the idea of GreenWave's shared-input paired
simulation and BrowserDelta's paired report (ideas only, no code copied).

Approximation, stated in the UI: a truck stop shifts the receiver's whole recorded
curve up by the bikes delivered (capped at capacity) and the donor's down (floored
at 0), from the slot after the origin. It ignores riders who would have taken the
extra bikes, so it counts slots where a rider would have found zero bikes, not trips.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C
from .store import Grid


def replay(grid: Grid, origin: pd.Timestamp, moves: list[dict], cap: np.ndarray,
           steps: int = C.HORIZON, arrive_after: int = 1) -> dict:
    actual, docks = grid.window(origin, steps)
    actual = actual.copy()
    after = actual.copy()
    row = {sid: i for i, sid in enumerate(grid.station_ids)}
    for m in moves:
        r, d = row.get(m["to_id"]), row.get(m["from_id"])
        if r is not None:
            after[r, arrive_after:] = np.minimum(after[r, arrive_after:] + m["bikes"], cap[r])
        if d is not None:
            after[d, arrive_after:] = np.maximum(after[d, arrive_after:] - m["bikes"], 0)
    touched = sorted({row[m["to_id"]] for m in moves if m["to_id"] in row}
                     | {row[m["from_id"]] for m in moves if m["from_id"] in row})
    empty = lambda x: int(np.nansum(x == 0))  # noqa: E731
    # Plein: a slot is full when no dock is free. Delivered bikes take docks, removed bikes free them.
    docks_after = np.maximum(docks - (after - actual), 0)
    full_without, full_with = empty(docks[touched]) * 15, empty(docks_after[touched]) * 15

    per_station = pd.DataFrame({
        "station_id": grid.station_ids[touched],
        "empty_min_without": [empty(actual[i]) * 15 for i in touched],
        "empty_min_with": [empty(after[i]) * 15 for i in touched],
    })
    return {
        "origin": str(origin),
        "minutes": steps * 15,
        "empty_min_without": empty(actual[touched]) * 15,
        "empty_min_with": empty(after[touched]) * 15,
        "donors_emptied_min": int(sum(empty(after[row[m["from_id"]]]) - empty(actual[row[m["from_id"]]])
                                      for m in moves if m["from_id"] in row) * 15),
        "full_min_without": full_without,
        "full_min_with": full_with,
        # Network-wide (every station on the grid), so plans that touch different stations
        # compare on one denominator. Slots with no reading (NaN) count as neither.
        "empty_min_all_without": empty(actual) * 15,
        "empty_min_all_with": empty(after) * 15,
        "full_min_all_without": empty(docks) * 15,
        "full_min_all_with": empty(docks_after) * 15,
        "per_station": per_station,
        "actual": actual,
        "after": after,
    }
