"""
scoreboard.py — the FIRST 2026 broadcast overlay as a timeline.

Read twice a second (master_pipeline.read_scoreboard) and cleaned here:

  clock        match clock (see telemetry_clean.fit_clock)
  red/blue score         alliance score
  red/blue fuel          the counter beside each alliance's flag: FUEL scored.
                         It equals the score during AUTO; later the score runs
                         above it by the non-FUEL points (fouls, the tower).
  red/blue active        the yellow arrow beside a counter: that alliance's
                         hub is active. Both show in AUTO, TRANSITION and END
                         GAME; one during the shifts (Table 6-3).

Scores and counters only rise, so a reading that breaks that is a misread.
Pure functions, tested in tests/test_scoreboard.py.
"""

from __future__ import annotations

import re
from typing import Optional

import numpy as np

# Crops as fractions of the frame: (y0, y1, x0, x1).
FIELDS = {
    "red_score": (0.062, 0.12, 0.415, 0.465),
    "blue_score": (0.062, 0.12, 0.542, 0.585),
    "red_fuel": (0.066, 0.103, 0.05, 0.16),     # wide enough for "39 / 100" (FUEL / the next goal), as some events show it
    "blue_fuel": (0.066, 0.103, 0.88, 0.99),
}
ARROWS = {"red": (0.06, 0.105, 0.152, 0.188), "blue": (0.06, 0.105, 0.812, 0.848)}
ARROW_ON = 0.2              # share of yellow pixels in the arrow box
MAX_RISE_PER_SEC = 40       # FUEL per alliance per second, far above any real rate
SERIES = ("red_score", "blue_score", "red_fuel", "blue_fuel")


def parse_int(texts) -> Optional[int]:
    """The number read; of "39/100" (FUEL / the next goal, as some events show the counter) the part before the slash."""
    s = "".join(texts).split("/")[0]
    s = re.sub(r"\D", "", s)
    return int(s) if s and len(s) <= 3 else None


def yellow_share(hsv_crop: np.ndarray) -> float:
    h, s, v = hsv_crop[..., 0], hsv_crop[..., 1], hsv_crop[..., 2]
    return float(((h > 20) & (h < 35) & (s > 120) & (v > 150)).mean())


def clean_series(t: np.ndarray, v: list) -> np.ndarray:
    """Misreads out, then a non-decreasing series (NaN before the first good value).

    A reading is kept when it is no lower than the last kept value and no
    higher than the median of the next few readings (a misread is a single
    outlier, a real rise persists) and the rise is physically possible.
    """
    vals = np.array([np.nan if x is None else float(x) for x in v])
    out = np.full(len(vals), np.nan)
    last, last_t = None, None
    for i, x in enumerate(vals):
        if np.isnan(x):
            continue
        ahead = vals[i + 1:i + 6]
        ahead = ahead[~np.isnan(ahead)]
        if len(ahead) >= 2 and x > np.median(ahead) + 0.5:
            continue                                   # a spike the next readings do not confirm
        if last is not None:
            if x < last:
                continue
            if x - last > MAX_RISE_PER_SEC * max(t[i] - last_t, 0.5):
                continue
        out[i] = x
        last, last_t = x, t[i]
    # carry the last good value forward
    cur = np.nan
    for i in range(len(out)):
        if np.isnan(out[i]):
            out[i] = cur
        else:
            cur = out[i]
    return out


def smooth_flags(flags: list, n: int = 3) -> list:
    """Majority over n neighbours: a flicker of one reading is ignored."""
    a = np.array([1 if f else 0 for f in flags])
    k = n // 2
    return [bool(a[max(0, i - k):i + k + 1].mean() > 0.5) for i in range(len(a))]


def build_timeline(readings: list[dict], match_time) -> dict:
    """readings: [{"t": video s, "red_score": int|None, ..., "red_arrow": share, ...}]."""
    readings = sorted(readings, key=lambda r: r["t"])
    tv = np.array([r["t"] for r in readings])
    tm = np.array([match_time(x) for x in tv])
    keep = (tm >= 0) & (tm <= 166)
    out = {"t": [round(float(x), 2) for x in tm[keep]]}
    for k in SERIES:
        s = clean_series(tv, [r.get(k) for r in readings])[keep]
        out[k] = [None if np.isnan(x) else int(x) for x in s]
    for a in ("red", "blue"):
        flags = smooth_flags([(r.get(f"{a}_arrow") or 0) > ARROW_ON for r in readings])
        out[f"{a}_active"] = [f for f, k in zip(flags, keep) if k]
    return out


def fuel_events(tl: dict) -> list[dict]:
    """Every rise of a FUEL counter: {t, alliance, delta, active}."""
    ev = []
    for a in ("red", "blue"):
        prev = 0                      # counters start the match at 0
        for t, v, act in zip(tl["t"], tl[f"{a}_fuel"], tl[f"{a}_active"]):
            if v is None:
                continue
            if v > prev:
                ev.append({"t": t, "alliance": a, "delta": v - prev, "active": act})
            prev = v
    return sorted(ev, key=lambda e: e["t"])


def summary(tl: dict) -> dict:
    last = lambda k: next((v for v in reversed(tl[k]) if v is not None), None)
    return {k: last(k) for k in SERIES}
