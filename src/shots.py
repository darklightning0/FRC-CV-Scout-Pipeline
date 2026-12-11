"""
shots.py — which robot scored the FUEL the counter saw (an estimate).

The broadcast counts FUEL per alliance, not per robot. A counter rise at
time t is credited to the alliance's robots that were in a shooting state
shortly before it:

  * within RANGE_M of their own hub's centre (the team's robot can "shoot
    half a field", most shots are nearer),
  * slow (speed <= MAX_SPEED: a fixed shooter aims while nearly still;
    shooting on the move at higher speed is not counted),
  * during WINDOW before t (flight time plus the counter's delay).

Several robots in that state share the rise by how much of the window each
spent in it. A robot has to have FUEL to shoot: it starts loaded (the
preload) and stays loaded while it keeps shooting (credits less than
BURST_GAP apart); after a longer pause it must have been RELOAD_M or more
from where it last scored for RELOAD_SEC (out collecting) before it is
credited again. It
starts with PRELOAD at most, and is credited HOPPER at most between reloads (a robot parked all match is not credited for its partners'
FUEL). A rise with no robot in that state stays "unattributed" rather
than being guessed (a robot the camera lost, or a shot from further out).
Pure functions, tested in tests/test_shots.py.
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np

WINDOW = (-3.0, -0.3)       # seconds relative to the counter rise
RANGE_M = 7.0
MAX_SPEED = 0.8             # tuned on hand marks (2026-12-11): 1.5 credited robots driving past the hub
SAMPLE_DT = 0.1             # resample tracks to 10 Hz
BURST_GAP = 8.0             # s between credits that still count as one burst of shooting (a turret pauses and starts again
                            # without moving: 4 s lost it; tuned on hand marks, 2026-12-11)
RELOAD_M = 1.0              # how far from where it last scored a robot must go to have FUEL again
RELOAD_SEC = 2.0            # ... and for how long (a short blip is a tracking mistake, not a trip)
PRELOAD = 8                 # FUEL a robot may start with (game manual)
HOPPER = 50                 # the most one robot is credited between reloads (a generous hopper)
OWN_ZONE_M = 0.5            # a robot shoots from its own alliance zone (the hub's net stops shots from the neutral zone's side):
                            # credited only up to this far past its zone line; None: anywhere within RANGE_M


def hub_centres(field) -> dict:
    y = field.h / 2
    return {"blue": (field.hub_x[0], y), "red": (field.hub_x[1], y)}


def _resample(records: list[dict]):
    t = np.array([r["time_sec"] for r in records])
    if len(t) == 0:
        return t, t, t, t
    grid = np.arange(np.floor(t[0] * 10) / 10, t[-1], SAMPLE_DT)
    idx = np.clip(np.searchsorted(t, grid), 0, len(t) - 1)
    ok = np.abs(t[idx] - grid) <= 0.06            # no sample near this instant: a gap
    pick = lambda k: np.array([records[i][k] for i in idx])
    return grid[ok], pick("x_m")[ok], pick("y_m")[ok], pick("speed_mps")[ok]


def attribute(events: list[dict], teams: dict, alliance_of: dict, field) -> dict:
    """events: [{t, alliance, delta}]; teams: team -> clean telemetry records."""
    hubs = hub_centres(field)
    tracks = {team: _resample(sorted(recs, key=lambda r: r["time_sec"]))
              for team, recs in teams.items()}
    n_window = int(round((WINDOW[1] - WINDOW[0]) / SAMPLE_DT))
    last_credit = {}            # team -> (time, path length then)
    used = defaultdict(float)   # credited since the last reload
    cap = defaultdict(lambda: float(PRELOAD))

    def pos_at(team, t_now):
        tt, xx, yy, _ = tracks[team]
        k = int(np.clip(np.searchsorted(tt, t_now), 0, len(tt) - 1))
        return xx[k], yy[k]

    def went_out(team, t0, t1, p0):
        tt, xx, yy, _ = tracks[team]
        m = (tt > t0) & (tt <= t1)
        return int((np.hypot(xx[m] - p0[0], yy[m] - p0[1]) >= RELOAD_M).sum()) * SAMPLE_DT >= RELOAD_SEC

    def loaded(team, t_now):
        if team not in last_credit:
            return used[team] < cap[team]
        t0, p0 = last_credit[team]
        if went_out(team, t0, t_now, p0):               # it went somewhere: it could have collected
            used[team], cap[team] = 0.0, float(HOPPER)
        return used[team] < cap[team] and (t_now - t0 <= BURST_GAP or used[team] == 0.0)
    credit = defaultdict(float)
    spots = defaultdict(list)
    shot_events = []
    unattributed = defaultdict(int)
    for ev in events:
        a = ev["alliance"]
        hx, hy = hubs[a]
        weights = {}
        for team, (t, x, y, s) in tracks.items():
            if alliance_of.get(team) != a or len(t) == 0 or not loaded(team, ev["t"]):
                continue
            m = (t >= ev["t"] + WINDOW[0]) & (t <= ev["t"] + WINDOW[1])
            shooting = m & (np.hypot(x - hx, y - hy) <= RANGE_M) & (s <= MAX_SPEED)
            if OWN_ZONE_M is not None:
                shooting &= (x <= field.blue_zone_x + OWN_ZONE_M) if a == "blue" else (x >= field.red_zone_x - OWN_ZONE_M)
            k = int(shooting.sum())
            if k:
                weights[team] = k / n_window
                spots[team].append((float(np.median(x[shooting])), float(np.median(y[shooting]))))
        total = sum(weights.values())
        if total == 0:
            unattributed[a] += ev["delta"]
            shot_events.append({**ev, "credit": {}})
            continue
        share = {team: min(ev["delta"] * w / total, cap[team] - used[team]) for team, w in weights.items()}
        for team, c in share.items():
            credit[team] += c
            used[team] += c
            last_credit[team] = (ev["t"], pos_at(team, ev["t"]))
        left = ev["delta"] - sum(share.values())
        if left > 1e-6:
            unattributed[a] += left
        shot_events.append({**ev, "credit": {k: round(v, 2) for k, v in share.items()}})

    per_team = {}
    for team in teams:
        pts = spots.get(team, [])
        per_team[team] = {
            "fuel_est": round(credit.get(team, 0.0), 1),
            "scoring_windows": len(pts),
            "median_spot_m": [round(float(np.median([p[0] for p in pts])), 2),
                              round(float(np.median([p[1] for p in pts])), 2)] if pts else None,
            "median_distance_to_hub_m": round(float(np.median(
                [np.hypot(p[0] - hubs[alliance_of[team]][0], p[1] - hubs[alliance_of[team]][1]) for p in pts])), 2)
            if pts and team in alliance_of else None,
        }
    totals = {a: sum(e["delta"] for e in events if e["alliance"] == a) for a in ("red", "blue")}
    return {
        "method": {"window_s": list(WINDOW), "range_m": RANGE_M, "max_speed_mps": MAX_SPEED,
                   "burst_gap_s": BURST_GAP, "reload_m": RELOAD_M, "reload_s": RELOAD_SEC, "preload": PRELOAD, "hopper": HOPPER,
                   "own_zone_m": OWN_ZONE_M},
        "per_team": per_team,
        "fuel_total": totals,
        "unattributed": {k: round(v, 1) for k, v in unattributed.items() if v > 0.05},
        "events": shot_events,
    }
