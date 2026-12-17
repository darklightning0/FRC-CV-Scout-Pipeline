"""track_credit.py — which robot shot each tracked ball, and the alliance's FUEL split by it (2026-12-14).

The alliance's FUEL comes from the score board's counter (exact; scoreboard.py). Vision only splits it: every ball the air-ball tracker
saw go into a hub (air_balls.hub_entries, with its track on screen) is traced back to the robot it came from, and the counter's FUEL is
shared by those credits.

Tracing back: the ball's track on screen is extended backwards in time for up to BACK_S, and compared with each robot of the hub's
alliance, its field position (telemetry) projected into the picture at a shooter's height. Only the position across the screen is
compared (MODE "u"): a track's sideways motion is nearly steady, but its fall, fitted from a few points (most tracks are only the drop
into the hub), runs away when extended a second back (median miss 192 px with both). The robot whose screen x the line passes within
MAX_PX gets the ball; else it stays unknown.

A robot past its own hub on the neutral zone's side (BEHIND_M) when the ball was shot is not a candidate: the hub's net stops shots
from behind (2026-12-16; Qualification 30 per rise 78 -> 80 %, Final 1 the same).

In a tie, a robot that had no ball of its own all match (MIN_ALONE) is dropped when another in the tie had one (2026-12-17; Final 1 per
rise 75 -> 77 %, Qualification 30 and the totals unchanged).

Checked against the hand marks (2026-12-14). About half the balls have two or more robots in the same screen column; sharing such a
ball among those at shooting speed (TIE "share") was best of: the closest column, the slowest robot, sharing, a 3D launch fit, and
dropping robots ahead of the ball.
                         guess (shots.py)   closest column   share (default)
  Qualification 30 totals      84 %             91 %             92 %
  Final 1 totals               81 %             86 %             85 %
  Qualification 30 per rise    69 %             68 %             78 %
  Final 1 per rise             69 %             65 %             66 %

Two splits:
  * match: each robot gets the alliance's final FUEL times its share of the credited balls;
  * per rise: each counter rise is shared by the robots credited for balls that ended in the window before it (shots.WINDOW); a rise
    with no credited ball falls back to shots.attribute's guess for that alliance's FUEL, in proportion.

    python src/track_credit.py outputs/<key>/telemetry_<key>.json ENTRIES.json [--marks data/marks/marks_<key>.json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camera3d as C3  # noqa: E402

FIT_M = 0.15        # m: the most a launch from the robot may miss the track's rays (rms)
MIN_V, MAX_V = 3.0, 16.0  # m/s: a robot's launch speeds
TIE_RATIO = 1.25    # robots that fit within 25 % of the best share the ball
METHOD = "column"   # "column": the screen-x match (best); "3d": launch_fit, worse (a 3-5 point track fits a launch from almost any robot)
SHOOTER_Z = 0.5     # m: where a robot's shot leaves it
BACK_S = 1.5        # s: how far back a track is extended
MAX_PX = 30.0       # the path must pass this close to the robot across the screen (30, 60, 100 tried: 30 best on the marks)
STEP = 1 / 30
TIE = "share"      # among robots in the same column: see credit()
UNDER = False      # drop robots ahead of the ball (credit()); off: it made Final 1 worse (85 -> 81 %)
UNDER_PX = 10.0    # a margin past the track's start
MIN_SIDEWAYS = 15.0  # px a track must move across the screen for its direction to count
SHOOT_MPS = 0.8    # shots.py's shooting speed
BEHIND_M = 0.5     # a robot more than this past its own hub's centre, on the neutral zone's side, cannot have scored it (the net stops
LEAD_S = 0.5       # shots from behind; game manual 5.4): where it was this long before the track starts. 2026-12-16: qm30 78 -> 80 %
MIN_ALONE = 1      # in a tie, a robot with fewer balls of its own (no other robot in the column) over the whole match is dropped if
                   # another in the tie has this many: a robot that never shoots (defence, parked) sits in shooters' columns. 2026-12-17:
                   # f1 per rise 75 -> 77 %, the rest unchanged. 2 also raised qm30 per rise 80 -> 81 % but lowered its totals 91 -> 89 %
                   # (what the scout files use); weighting the share by the count was worse (a second marked robot loses its half)
MODE = "u"         # "u": only across the screen (a track's sideways motion is nearly steady; its fall is not, from a few points)


def robot_paths(tel):
    """team -> (video seconds, x, y) sorted."""
    out = {}
    for team, recs in tel["teams"].items():
        r = sorted(recs, key=lambda r: r["video_sec"])
        out[team] = (np.array([q["video_sec"] for q in r]), np.array([q["x_m"] for q in r]), np.array([q["y_m"] for q in r]))
    return out


def screen_at(cam, path, t):
    tt, xx, yy = path
    k = int(np.searchsorted(tt, t))
    if k <= 0 or k >= len(tt) or tt[k] - tt[k - 1] > 0.5:     # no sample around t (the robot was lost)
        return None
    w = (t - tt[k - 1]) / max(1e-6, tt[k] - tt[k - 1])
    x, y = xx[k - 1] + w * (xx[k] - xx[k - 1]), yy[k - 1] + w * (yy[k] - yy[k - 1])
    p = cam.project(np.array([[x, y, SHOOTER_Z]]))[0]
    return p if np.all(np.isfinite(p)) else None


def backwards(track):
    """The track extended back BACK_S: [(t, u, v)] from its start backwards (its own first points included)."""
    a = np.array(track, dtype=float)
    t, u, v = a[:, 0], a[:, 1], a[:, 2]
    du = np.polyfit(t, u, 1)
    dv = np.polyfit(t, v, 2 if len(t) >= 5 else 1)
    ts = np.arange(t[0], t[0] - BACK_S, -STEP)
    return list(zip(ts, np.polyval(du, ts), np.polyval(dv, ts)))


def speed_at(path, t):
    tt, xx, yy = path
    k = int(np.clip(np.searchsorted(tt, t), 1, len(tt) - 1))
    return math.hypot(xx[k] - xx[k - 1], yy[k] - yy[k - 1]) / max(tt[k] - tt[k - 1], 1e-3)


def skew(d):
    return np.array([[0, -d[2], d[1]], [d[2], 0, -d[0]], [-d[1], d[0], 0]])


def launch_fit(cam, track, R, tau):
    """A ball launched from R (field, m) at time tau under gravity, through the rays of the track's points: the launch velocity that fits
    best (linear least squares: a point on a ray is a linear condition on it) and the rms miss from the rays in metres."""
    a = np.array(track, dtype=float)
    M, b = [], []
    g = np.array([0.0, 0.0, -9.81])
    for t, u, v in a:
        C, d = cam.ray(u, v)
        S = skew(d)
        dt = t - tau
        M.append(S * dt)
        b.append(-S @ (R - C + 0.5 * g * dt * dt))
    M, b = np.vstack(M), np.concatenate(b)
    vel, *_ = np.linalg.lstsq(M, b, rcond=None)
    res = M @ vel - b
    return vel, float(np.sqrt(np.mean(res ** 2) * 3))


def credit_3d(entry, cam, paths, teams):
    """{team: 1} for the robot a ball fits best as launched from (gravity, from its position at a shooter's height, a launch time up to
    BACK_S before the track), with a robot's launch speed; {} when none fits within FIT_M. Second value: the best miss in m."""
    a = np.array(entry["track"], dtype=float)
    t0 = a[0, 0]
    best = {}
    for team in teams:
        if team not in paths:
            continue
        tt, xx, yy = paths[team]
        for tau in np.arange(t0 - 0.12, t0 - BACK_S, -STEP):
            k = int(np.searchsorted(tt, tau))
            if k <= 0 or k >= len(tt) or tt[k] - tt[k - 1] > 0.5:
                continue
            R = np.array([np.interp(tau, tt, xx), np.interp(tau, tt, yy), SHOOTER_Z])
            vel, miss = launch_fit(cam, entry["track"], R, tau)
            if not (MIN_V <= np.linalg.norm(vel) <= MAX_V) or vel[2] < 0:
                continue
            if miss < best.get(team, (math.inf,))[0]:
                best[team] = (miss, tau)
    if not best:
        return {}, math.inf
    team = min(best, key=lambda t: best[t][0])
    miss = best[team][0]
    if miss > FIT_M:
        return {}, miss
    close = [t for t in best if best[t][0] <= miss * TIE_RATIO]
    return {t: 1.0 / len(close) for t in close}, miss


def credit(entry, cam, paths, teams):
    """{team: share} of the ball (empty: no robot close enough), and the closest miss in px.

    Every robot whose screen x the traced-back line passes within MAX_PX is a candidate (about half the balls have two or more: robots
    in the same screen column, one behind the other). Among several, TIE decides: "u" the closest column, "slow" the robot slowest when
    the line passed it (a robot shooting is nearly still), "share" split among those at shooting speed (SHOOT_MPS), all if none is."""
    pts = backwards(entry["track"])
    near = {}
    best = math.inf
    for team in teams:
        if team not in paths:
            continue
        d, at = math.inf, None
        for t, u, v in pts:
            p = screen_at(cam, paths[team], t)
            if p is not None:
                e = abs(u - p[0]) if MODE == "u" else math.hypot(u - p[0], v - p[1])
                if e < d:
                    d, at = e, t
        best = min(best, d)
        if d <= MAX_PX:
            near[team] = (d, speed_at(paths[team], at))
    if not near:
        return {}, best
    if UNDER:
        # a robot ahead of the track's start in the way the ball was going (under the flight seen, or at the hub's end) is not the
        # shooter: the ball came from behind the track's start. 2026-12-14: 11166 parked behind the red hub in auto (Final 1) sat in
        # the hub's column, under every ball's final drop, and was credited 43-48 FUEL against 10.5 marked.
        a = np.array(entry["track"], dtype=float)
        u0, u1 = a[0, 1], a[-1, 1]
        def under(team):
            # on the hub's side of the track's start (the way the ball was going): it cannot have come from there
            p = screen_at(cam, paths[team], a[0, 0])
            return p is not None and abs(u1 - u0) >= MIN_SIDEWAYS and (p[0] - u0) * (u1 - u0) > 0 and abs(p[0] - u0) > UNDER_PX
        near = {t: v for t, v in near.items() if not under(t)}
        if not near:      # every robot in the column is ahead of the ball: none of them shot it (unknown; the guess covers its rise)
            return {}, best
    if len(near) == 1 or TIE == "u":
        return {min(near, key=lambda t: near[t][0]): 1.0}, best
    if TIE == "slow":
        return {min(near, key=lambda t: near[t][1]): 1.0}, best
    slow = [t for t in near if near[t][1] <= SHOOT_MPS] or list(near)
    return {t: 1.0 / len(slow) for t in slow}, best


def video_to_match(tel):
    """video seconds -> match seconds, from the telemetry's own samples."""
    pairs = sorted({(r["video_sec"], r["time_sec"]) for recs in tel["teams"].values() for r in recs})
    vs, ms = np.array([p[0] for p in pairs]), np.array([p[1] for p in pairs])
    return lambda v: float(np.interp(v, vs, ms))


def hub_x(fld):
    """{alliance: its hub's centre x}: red's hub is on the red half (x above the middle), its robots score from beyond it."""
    out = {}
    for e in fld["elements"]:
        if e["name"] == "Hub":
            cx = (e["x0"] + e["x1"]) / 2
            out["red" if cx > fld["w"] / 2 else "blue"] = cx
    return out


def own_side(path, alliance, hubs, t):
    """True unless the robot was past its own hub on the neutral zone's side at t (no sample then: True)."""
    tt, xx, _ = path
    if not len(tt) or t < tt[0] - 0.5 or t > tt[-1] + 0.5:
        return True
    x = float(np.interp(t, tt, xx))
    return x >= hubs["red"] - BEHIND_M if alliance == "red" else x <= hubs["blue"] + BEHIND_M


def drop_never_alone(credited):
    """In place: a ball shared by robots in one column loses those with fewer than MIN_ALONE balls of their own over the match, when
    another of them has that many."""
    alone = defaultdict(int)
    for x in credited:
        if len(x["share"]) == 1:
            alone[x["team"]] += 1
    for x in credited:
        if len(x["share"]) > 1 and MIN_ALONE:
            keep = [t for t in x["share"] if alone[t] >= MIN_ALONE]
            if keep and len(keep) < len(x["share"]):
                x["share"] = {t: 1.0 / len(keep) for t in keep}
                x["team"] = keep[0]


def split(tel, entries, cam):
    alli = {**{t: "red" for t in tel["red_teams"]}, **{t: "blue" for t in tel["blue_teams"]}}
    paths = robot_paths(tel)
    hubs = hub_x(C3.field(tel.get("field_id") or "2026-welded"))
    to_match = video_to_match(tel)
    credited = []
    for e in entries:
        if e.get("active") is False:
            continue
        t0 = e["track"][0][0] - LEAD_S
        cand = [t for t, a in alli.items() if a == e["hub"] and (t not in paths or own_side(paths[t], a, hubs, t0))]
        share, d = credit_3d(e, cam, paths, cand) if METHOD == "3d" else credit(e, cam, paths, cand)
        credited.append({"t": to_match(e["t"]), "hub": e["hub"], "share": share, "team": max(share, key=share.get) if share else None,
                         "px": round(d, 1)})
    drop_never_alone(credited)
    final = tel["scoreboard_final"]
    # the match split
    by_match = {}
    for al in ("red", "blue"):
        c = defaultdict(float)
        for x in credited:
            if x["hub"] == al:
                for t, w in x["share"].items():
                    c[t] += w
        n = sum(c.values())
        for t in (t for t, a in alli.items() if a == al):
            by_match[t] = final[f"{al}_fuel"] * c[t] / n if n else None
    # per rise, the guess as the fallback
    guess = {t: v["fuel_est"] for t, v in tel["shots"]["per_team"].items()}
    w0, w1 = tel["shots"]["method"]["window_s"]
    by_rise = defaultdict(float)
    rises = []
    fell_back = 0
    for ev in tel["fuel_events"]:
        al, t0 = ev["alliance"], ev["t"]
        c = defaultdict(float)
        for x in credited:
            if x["hub"] == al and t0 + w0 <= x["t"] <= t0 + w1:
                for t, w in x["share"].items():
                    c[t] += w
        if not c:
            fell_back += ev["delta"]
            g = {t: guess.get(t, 0.0) for t, a in alli.items() if a == al}
            c = g if sum(g.values()) else {t: 1.0 for t in g}
        n = sum(c.values())
        rises.append({t: ev["delta"] * k / n for t, k in c.items()})
        for t, k in c.items():
            by_rise[t] += ev["delta"] * k / n
    return credited, by_match, dict(by_rise), fell_back, rises


def marks_truth(tel, marks_path):
    """compare_marks' truth: per counter rise, {team: FUEL} shared by the robots hand-marked as shooting in the window before it."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import compare_marks as CM
    from telemetry_clean import ClockSync
    marks = json.load(open(marks_path))
    alli = {str(t): "red" for t in tel["red_teams"]} | {str(t): "blue" for t in tel["blue_teams"]}
    c = tel.get("clock") or {}
    clock = ClockSync(c.get("auto_offset_sec"), c.get("teleop_offset_sec")) if c.get("source") == "scoreboard" else ClockSync(None, None)
    truth, _ = CM.truth_from_marks(tel["fuel_events"], marks.get("marks", []), alli, clock)
    return truth


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("telemetry"); ap.add_argument("entries"); ap.add_argument("--marks"); ap.add_argument("--event", default="youtube")
    ap.add_argument("--out")
    ap.add_argument("--apply", action="store_true", help="write the split into the telemetry file (the guess kept as credit_guess); "
                    "then src/export_scout.py makes the scout file robot_gym reads")
    a = ap.parse_args(argv)
    tel = json.load(open(a.telemetry))
    ent = json.load(open(a.entries))
    ent = ent["hub_entries"] if isinstance(ent, dict) else ent
    cam = C3.Camera.load(a.event)
    credited, by_match, by_rise, fell_back, rises = split(tel, ent, cam)
    n_ok = sum(1 for x in credited if x["team"])
    print(f"{tel['match_key']}: {len(credited)} tracked balls into an active hub, {n_ok} credited to a robot; "
          f"{fell_back} of {sum(e['delta'] for e in tel['fuel_events'])} FUEL had no credited ball near its rise (the guess used)")
    truth = marks_truth(tel, a.marks) if a.marks else None
    marks = defaultdict(float)
    for r in truth or []:
        for t, v in r.items():
            marks[t] += v
    marks = dict(marks)
    guess = {t: v["fuel_est"] for t, v in tel["shots"]["per_team"].items()}
    total = sum(marks.values()) if marks else None
    print(f"  {'team':>6} all.  {'marked':>7} {'guess':>7} {'match':>7} {'rise':>7}  balls")
    agree = defaultdict(float)
    for t in tel["red_teams"] + tel["blue_teams"]:
        al = "red" if t in tel["red_teams"] else "blue"
        m = marks.get(t)
        row = {"guess": guess.get(t), "match": by_match.get(t), "rise": by_rise.get(t)}
        if m is not None:
            for k, v in row.items():
                agree[k] += min(m, v or 0.0)
        f = lambda v: f"{v:7.1f}" if v is not None else "      -"
        print(f"  {t:>6} {al:4s} {f(m)} {f(row['guess'])} {f(row['match'])} {f(row['rise'])}  {sum(1 for x in credited if x['team'] == t)}")
    if total:
        print("  agreement with the marks, per-team totals: " + ", ".join(f"{k} {100 * v / total:.0f} %" for k, v in agree.items()))
        # per rise, as compare_marks: the FUEL each rise credits to the same robot as the marks
        gmap = defaultdict(dict)
        for e in tel["shots"].get("events", []):
            gmap[(round(e["t"], 2), e["alliance"])] = {str(k): v for k, v in (e.get("credit") or {}).items()}
        allfuel = sum(e["delta"] for e in tel["fuel_events"])
        same_g = same_r = 0.0
        for ev, tr, mine in zip(tel["fuel_events"], truth, rises):
            g = gmap.get((round(ev["t"], 2), ev["alliance"]), {})
            same_g += sum(min(tr.get(t, 0), g.get(t, 0)) for t in tr)
            same_r += sum(min(tr.get(t, 0), mine.get(t, 0)) for t in tr)
        print(f"  agreement with the marks, rise by rise (compare_marks): guess {100 * same_g / allfuel:.0f} %, rise {100 * same_r / allfuel:.0f} %")
        # the rest is of two kinds: given to a robot also marked in that rise (the marks share a rise evenly among those marked, the
        # balls may not), or to a robot not marked then (a wrong robot)
        wrong = sum(max(0.0, v - tr.get(t, 0)) for tr, mine in zip(truth, rises) if tr for t, v in mine.items() if t not in tr)
        print(f"  given to a robot not marked shooting then: {100 * wrong / allfuel:.0f} % of the FUEL")
    if a.out:
        json.dump({"credited": credited, "by_match": by_match, "by_rise": by_rise}, open(a.out, "w"))
    if a.apply:
        apply(a.telemetry, tel, rises, by_rise, n_ok, len(credited), fell_back)


def apply(path, tel, rises, by_rise, n_ok, n_balls, fell_back):
    """The tracked split into the telemetry: each FUEL event's credit (the guess kept as credit_guess, once) and each robot's fuel_est
    (the guess's kept as fuel_est_guess). Applying twice gives the same file."""
    sh = tel["shots"]
    ev = {(round(e["t"], 2), e["alliance"]): e for e in sh.get("events", [])}
    for fe, r in zip(tel["fuel_events"], rises):
        e = ev.get((round(fe["t"], 2), fe["alliance"]))
        if e is None:
            e = dict(fe); sh.setdefault("events", []).append(e); ev[(round(fe["t"], 2), fe["alliance"])] = e
        if "credit_guess" not in e:
            e["credit_guess"] = e.get("credit") or {}
        e["credit"] = {t: round(v, 3) for t, v in r.items()}
    for t, v in sh["per_team"].items():
        if "fuel_est_guess" not in v:
            v["fuel_est_guess"] = v.get("fuel_est")
        v["fuel_est"] = round(by_rise.get(t, 0.0), 1)
    sh["method"]["split"] = {"by": "tracked balls (src/track_credit.py)", "tie": TIE, "max_px": MAX_PX,
                             "balls": n_balls, "credited": n_ok, "fuel_by_guess": fell_back}
    with open(path, "w") as f:
        json.dump(tel, f)
    print(f"  written into {path}")


if __name__ == "__main__":
    main()
