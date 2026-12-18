"""
scout_profile.py — what a real robot did in a match, and which role that looks like.

From one team's clean telemetry (telemetry_clean.py, the field file's frame)
and the scoreboard timeline (scoreboard.py):

  profile   top speed and acceleration (the twin's maxSpeed / maxAccel),
            how much it moves, time per zone (its own alliance zone, the
            neutral zone, the opponent's) split by whether its own hub was
            active, its route past the hubs (trench or bump), its cycles
            (back home after a trip out) and its scoring (shots.py);
  role      robot_gym's roles: cycler, passer, stealer, defender, idle, by
            written rules on that profile (classify), with the reason.

The rules are a first, hand-written classifier: thresholds are named below
and should be tuned on hand-labelled matches (the ground-truth step).
Pure functions, tested in tests/test_scout.py.
"""

from __future__ import annotations

import math
from typing import Optional

import numpy as np

STILL_MPS = 0.15
TOP_SPEED_PCT = 95
ACCEL_PCT = 95
MIN_TRIP_SEC = 2.0            # a trip out must last this long to count as a cycle

# classify(): the thresholds
IDLE_MOVING_PCT = 25.0
STEAL_PCT = 20.0              # time in the opponent's zone while their hub is inactive
DEFEND_PCT = 20.0             # time in the opponent's zone (or at their lanes) while their hub is active
PASSER_NEUTRAL_PCT = 55.0
SCORER_FUEL_SHARE = 0.2       # share of its alliance's FUEL (estimate)


def _zone(field, alliance: str, x: float) -> str:
    z = field.zone(x)
    if z == "neutral":
        return "neutral"
    return "own" if z == alliance else "opp"


def _active_at(timeline: Optional[dict], alliance: str):
    """match time -> was that alliance's hub active (from the scoreboard arrows)."""
    if not timeline or not timeline.get("t"):
        return lambda t: True
    ts = np.array(timeline["t"])
    act = timeline[f"{alliance}_active"]

    def f(t):
        i = int(np.clip(np.searchsorted(ts, t), 0, len(ts) - 1))
        return bool(act[i])
    return f


def profile(records: list[dict], alliance: str, field, timeline: Optional[dict] = None,
            shots: Optional[dict] = None, alliance_fuel: Optional[int] = None) -> dict:
    """records: one team's clean samples (time_sec, x_m, y_m, speed_mps, vx_mps, vy_mps, seg)."""
    if not records:
        return {"samples": 0}
    recs = sorted(records, key=lambda r: r["time_sec"])
    t = np.array([r["time_sec"] for r in recs])
    x = np.array([r["x_m"] for r in recs])
    y = np.array([r["y_m"] for r in recs])
    s = np.array([r["speed_mps"] for r in recs])
    vx = np.array([r.get("vx_mps", 0.0) for r in recs])
    vy = np.array([r.get("vy_mps", 0.0) for r in recs])
    seg = np.array([r.get("seg", 0) for r in recs])
    dt = np.diff(t, append=t[-1])
    dt[np.diff(seg, append=seg[-1]) != 0] = 0.0
    dt = np.clip(dt, 0, 0.5)                      # a gap is not time spent anywhere
    total = float(dt.sum()) or 1.0

    # acceleration: change of the fitted velocity over >= 0.1 s inside a segment
    acc = []
    j = 0
    for i in range(len(t)):
        while j < len(t) and (t[j] - t[i] < 0.1):
            j += 1
        if j < len(t) and seg[j] == seg[i] and t[j] - t[i] <= 0.3:
            acc.append(math.hypot(vx[j] - vx[i], vy[j] - vy[i]) / (t[j] - t[i]))
    moving = s > STILL_MPS

    own_active = _active_at(timeline, alliance)
    them = "red" if alliance == "blue" else "blue"
    their_active = _active_at(timeline, them)
    zones = [_zone(field, alliance, xi) for xi in x]
    zt = {"own": 0.0, "neutral": 0.0, "opp": 0.0}
    zt_on = {"own": 0.0, "neutral": 0.0, "opp": 0.0}       # while its own hub is active
    opp_their_on = opp_their_off = 0.0
    on_time = 0.0
    for zi, ti, di in zip(zones, t, dt):
        zt[zi] += di
        if own_active(ti):
            zt_on[zi] += di
            on_time += di
        if zi == "opp":
            if their_active(ti):
                opp_their_on += di
            else:
                opp_their_off += di

    # routes past the hub lines (blue's hub line and red's)
    routes = {"trench": 0, "bump": 0, "other": 0}
    for hx in field.hub_x:
        side = np.sign(x - hx)
        for i in range(1, len(x)):
            if seg[i] == seg[i - 1] and side[i] != side[i - 1] and side[i] != 0 and side[i - 1] != 0:
                routes[field.lane((y[i] + y[i - 1]) / 2)] += 1

    # cycles: back in its own zone after at least MIN_TRIP_SEC out of it
    returns = []
    out_since = None
    for zi, ti in zip(zones, t):
        if zi != "own" and out_since is None:
            out_since = ti
        elif zi == "own" and out_since is not None:
            if ti - out_since >= MIN_TRIP_SEC:
                returns.append(ti)
            out_since = None
    cycle_times = np.diff(returns) if len(returns) > 1 else np.array([])

    pct = lambda v, tot: round(100.0 * float(v) / float(tot), 1) if tot > 0 else 0.0
    prof = {
        "samples": len(recs),
        "observed_sec": round(total, 1),
        "top_speed_mps": round(float(np.percentile(s, TOP_SPEED_PCT)), 2),
        "accel_mps2": round(float(np.percentile(acc, ACCEL_PCT)), 2) if acc else None,
        "moving_pct": round(100.0 * float(moving.mean()), 1),
        "zone_pct": {k: pct(v, total) for k, v in zt.items()},
        "zone_pct_own_hub_active": {k: pct(v, on_time) for k, v in zt_on.items()},
        "opp_zone_pct_their_hub_active": pct(opp_their_on, total),
        "opp_zone_pct_their_hub_inactive": pct(opp_their_off, total),
        "routes": routes,
        "cycles": len(returns),
        "cycle_sec_median": round(float(np.median(cycle_times)), 1) if len(cycle_times) else None,
    }
    if shots:
        prof["fuel_est"] = shots.get("fuel_est")
        prof["shooting_spot_m"] = shots.get("median_spot_m")
        prof["shooting_distance_m"] = shots.get("median_distance_to_hub_m")
        if alliance_fuel:
            prof["fuel_share"] = round(float(shots.get("fuel_est") or 0) / alliance_fuel, 2)
    return prof


def classify(p: dict) -> dict:
    """A role (robot_gym's names) from a profile, with the rule that decided it."""
    if not p.get("samples"):
        return {"role": "unknown", "why": "no data"}
    if p["moving_pct"] < IDLE_MOVING_PCT:
        return {"role": "idle", "why": f"moving only {p['moving_pct']} % of the time"}
    if p["opp_zone_pct_their_hub_inactive"] >= STEAL_PCT:
        return {"role": "stealer", "why": f"{p['opp_zone_pct_their_hub_inactive']} % in the opponent's zone while their hub was off"}
    if p["opp_zone_pct_their_hub_active"] >= DEFEND_PCT:
        return {"role": "defender", "why": f"{p['opp_zone_pct_their_hub_active']} % in the opponent's zone while their hub was on"}
    share = p.get("fuel_share")
    if p["zone_pct"]["neutral"] >= PASSER_NEUTRAL_PCT and (share is None or share < SCORER_FUEL_SHARE):
        return {"role": "passer", "why": f"{p['zone_pct']['neutral']} % in the neutral zone, FUEL share {share}"}
    return {"role": "cycler", "why": f"{p['cycles']} trips home, FUEL share {share}"}


# Primary and secondary roles (the owner, 2026-12-11: "most of the matches it acts mostly defender ... but it also passes time to time").
# Every ROLE_WINDOW_SEC of the match gets one label from what the robot did in it. The primary role is classify()'s, from the whole match
# (defending comes in short bursts that a vote of stretches misses); the secondary is the commonest other label of the stretches, if it
# holds SECONDARY_MIN_SHARE of them. Checked on the owner's hand marks (data/marks): 9427 and 5883 pass at times, 11166 passes after 40 s,
# 11401 is idle from about 2:00.
ROLE_WINDOW_SEC = 10.0
SECONDARY_MIN_SHARE = 0.2
WINDOW_MIN_SEEN = 3.0            # a stretch seen for less than this is not labelled
PASSER_NO_HOME_SEC = 10.0        # a neutral-zone stretch is a passer's only if the robot is not home within this after it
IDLE_END_STRETCHES = 3           # this many idle stretches at the end: it stopped (idle_from)


def role_timeline(records: list[dict], alliance: str, field, timeline: Optional[dict] = None,
                  credit_times: Optional[list] = None, match_len: float = 163.0) -> list[dict]:
    """[{t0, t1, role, why}] per ROLE_WINDOW_SEC stretch: idle (moving under IDLE_MOVING_PCT), stealer / defender (half of it in the
    opponent's zone while their hub is off / on), cycler (credited FUEL in it, or half of it in its own zone), passer (half of it in the
    neutral zone, no FUEL), else cycler."""
    if not records:
        return []
    recs = sorted(records, key=lambda r: r["time_sec"])
    t = np.array([r["time_sec"] for r in recs])
    x = np.array([r["x_m"] for r in recs])
    s = np.array([r["speed_mps"] for r in recs])
    dt = np.clip(np.diff(t, append=t[-1]), 0, 0.5)
    them = "red" if alliance == "blue" else "blue"
    their_active = _active_at(timeline, them)
    zones = np.array([_zone(field, alliance, xi) for xi in x])
    credits = np.array(sorted(credit_times or []))
    out = []
    t0 = 0.0
    while t0 < match_len - 1e-9:
        t1 = min(t0 + ROLE_WINDOW_SEC, match_len)
        m = (t >= t0) & (t < t1)
        seen = float(dt[m].sum())
        if seen >= WINDOW_MIN_SEEN:
            d = dt[m]
            share = lambda mask: float(d[mask].sum()) / seen
            moving = share(s[m] > STILL_MPS)
            opp = zones[m] == "opp"
            opp_on = share(opp & np.array([their_active(ti) for ti in t[m]]))
            n_credit = int(((credits >= t0) & (credits < t1 + 1.0)).sum()) if len(credits) else 0
            if moving * 100 < IDLE_MOVING_PCT and n_credit == 0:
                role, why = "idle", f"moving {moving:.0%}"
            elif share(opp) >= 0.5:
                role, why = ("defender", "in their zone, their hub on") if opp_on >= share(opp) / 2 else ("stealer", "in their zone, their hub off")
            elif n_credit:
                role, why = "cycler", "credited FUEL"
            elif share(zones[m] == "neutral") >= 0.5 and not ((t >= t1) & (t < t1 + PASSER_NO_HOME_SEC) & (zones == "own")).any():
                role, why = "passer", "neutral zone, no FUEL, not home soon after"   # a cycler collecting there goes home to shoot
            else:
                role, why = "cycler", "own zone"
            out.append({"t0": round(t0, 1), "t1": round(t1, 1), "role": role, "why": why})
        t0 = t1
    return out


def primary_secondary(primary: str, windows: list[dict]) -> dict:
    """{role, secondary, shares, why}: the primary role (classify's) and the commonest other label of role_timeline, if it holds
    SECONDARY_MIN_SHARE of the stretches."""
    from collections import Counter
    n = len(windows)
    ranked = Counter(w["role"] for w in windows).most_common()
    shares = {k: round(v / n, 2) for k, v in ranked}
    other = [(k, v) for k, v in ranked if k != primary]
    sec = other[0][0] if other and other[0][1] / n >= SECONDARY_MIN_SHARE else None
    why = f"{sec} in {other[0][1]} of {n} stretches of {ROLE_WINDOW_SEC:.0f} s" if sec else "no other role in a fifth of the match"
    # stopped for good (broken, stuck, out of battery): the last IDLE_END_STRETCHES or more stretches are all idle
    k = 0
    while k < n and windows[n - 1 - k]["role"] == "idle":
        k += 1
    idle_from = windows[n - k]["t0"] if k >= IDLE_END_STRETCHES else None
    return {"role": primary, "secondary": sec, "shares": shares, "why": why, "idle_from": idle_from}


AUTO_PATH_STEP = 0.5          # s between the auto path's points
AUTO_FUEL_UNTIL = 23.0        # FUEL counted for AUTO: counter rises until TELEOP starts (balls still flying at 0:00 land in the pause)
AUTO_START_WITHIN = 3.0       # the start spot is the first sample in this many seconds (else unknown)
HALF_ROBOT = 0.45             # m: a robot's centre behind its starting line when it starts touching it


def side_label(alliance: str, y: float, field_h: float) -> str:
    """Left, centre or right third of the field as that alliance's drivers see it (blue looks along +x, so left is high y)."""
    f = y / field_h if alliance == "blue" else 1.0 - y / field_h
    return "left" if f > 2 / 3 else ("right" if f < 1 / 3 else "centre")


def auto_summary(records: list[dict], alliance: str, field, events: Optional[list] = None, team: Optional[str] = None,
                 auto_len: float = 20.0) -> dict:
    """What a robot did in AUTO: where it started (and which third, from its drivers' side), its path every AUTO_PATH_STEP s, where it
    ended, how far it drove, the furthest zone it reached and the hub lines it crossed (trench or bump), and the FUEL credited to it from
    counter rises before TELEOP. coverage: share of AUTO's 0.1 s steps with a sample."""
    r = sorted((q for q in records if q["time_sec"] <= auto_len + 1e-6), key=lambda q: q["time_sec"])
    out = {"coverage": 0.0, "start": None, "start_side": None, "end": None, "path": [], "distance_m": 0.0,
           "furthest_zone": None, "crossings": {"trench": 0, "bump": 0, "other": 0}, "fuel": 0.0}
    for e in events or []:
        if e.get("t", 1e9) < AUTO_FUEL_UNTIL and team is not None:
            out["fuel"] += float((e.get("credit") or {}).get(str(team), 0.0))
    out["fuel"] = round(out["fuel"], 1)
    if not r:
        return out
    t = np.array([q["time_sec"] for q in r]); x = np.array([q["x_m"] for q in r]); y = np.array([q["y_m"] for q in r])
    steps = np.arange(0.0, auto_len + 1e-6, 0.1)
    near = np.abs(t[np.clip(np.searchsorted(t, steps), 0, len(t) - 1)] - steps) <= 0.1
    out["coverage"] = round(float(near.mean()), 3)
    if t[0] <= AUTO_START_WITHIN:
        out["start"] = [round(float(x[0]), 2), round(float(y[0]), 2)]
        out["start_side"] = side_label(alliance, float(y[0]), field.h)
        own_half = x[0] < field.w / 2 if alliance == "blue" else x[0] > field.w / 2
        if not own_half:        # robots start in their own alliance's half: this is another robot's track (a name swap early on)
            out["start_suspect"] = "starts on the other alliance's half: likely another robot's track"
    out["end"] = [round(float(x[-1]), 2), round(float(y[-1]), 2)]
    for ts in np.arange(0.0, auto_len + 1e-6, AUTO_PATH_STEP):
        k = int(np.argmin(np.abs(t - ts)))
        if abs(t[k] - ts) <= AUTO_PATH_STEP / 2:
            out["path"].append([round(float(ts), 1), round(float(x[k]), 2), round(float(y[k]), 2)])
    # A robot that starts under its trench is hidden from the camera: it is first seen after AUTO began, already past its starting
    # line (Bosphorus Final 1: two of six robots first seen at 0.2 s, about 1 m past the line). It started at the line, at the
    # same y: the start is put there and marked inferred (the first segment is drawn dashed), the first sighting kept.
    line = field.blue_zone_x if alliance == "blue" else field.red_zone_x
    sign = 1.0 if alliance == "blue" else -1.0
    if (out["start"] and not out.get("start_suspect") and t[0] > 0.05 and sign * (x[0] - line) > 0.3
            and field.lane(float(y[0])) == "trench"):
        inferred = [round(line - sign * HALF_ROBOT, 2), round(float(y[0]), 2)]
        out["start_seen"] = [round(float(t[0]), 2), round(float(x[0]), 2), round(float(y[0]), 2)]
        out["start"] = inferred
        out["start_hidden"] = "under the trench at the start: the start is its starting line at the y it came out at"
        if out["path"] and out["path"][0][0] == 0.0:
            out["path"][0] = [round(float(max(t[0], 0.1)), 1), out["path"][0][1], out["path"][0][2]]
        out["path"].insert(0, [0.0, *inferred])
        out["distance_m"] += round(float(np.hypot(x[0] - inferred[0], y[0] - inferred[1])), 1)
    gap = np.diff(t) <= 0.5
    out["distance_m"] = round(out["distance_m"] + float(np.sum(np.hypot(np.diff(x), np.diff(y))[gap])), 1)
    rank = {"own": 0, "neutral": 1, "opp": 2}
    out["furthest_zone"] = max((_zone(field, alliance, float(v)) for v in x), key=rank.get)
    for hx in field.hub_x:
        side = np.sign(x - hx)
        for i in range(1, len(x)):
            if gap[i - 1] and side[i] != side[i - 1] and side[i] != 0 and side[i - 1] != 0:
                out["crossings"][field.lane((y[i] + y[i - 1]) / 2)] += 1
    return out


def twin_drive(p: dict) -> dict:
    """The twin's drive numbers this robot showed (robot_gym profiles' "drive")."""
    out = {}
    if p.get("top_speed_mps"):
        out["maxSpeed"] = p["top_speed_mps"]
    if p.get("accel_mps2"):
        out["maxAccel"] = p["accel_mps2"]
    return out
