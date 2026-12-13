"""track_credit.py — which robot shot each tracked ball, and the alliance's FUEL split by it (2026-12-14).

The alliance's FUEL comes from the score board's counter (exact; scoreboard.py). Vision only splits it: every ball the air-ball tracker
saw go into a hub (air_balls.hub_entries, with its track on screen) is traced back to the robot it came from, and the counter's FUEL is
shared by those credits.

Tracing back: the ball's track on screen is extended backwards in time for up to BACK_S, and compared with each robot of the hub's
alliance, its field position (telemetry) projected into the picture at a shooter's height. Only the position across the screen is
compared (MODE "u"): a track's sideways motion is nearly steady, but its fall, fitted from a few points (most tracks are only the drop
into the hub), runs away when extended a second back (median miss 192 px with both). The robot whose screen x the line passes within
MAX_PX gets the ball; else it stays unknown.

Checked against the hand marks (2026-12-14), the share of FUEL each robot gets compared with the marks' (per-team totals):
Qualification 30 84 % (the guess, shots.py) -> 91 %, Final 1 81 % -> 86 %; rise by rise about the same as the guess (68 / 65 % against
69 / 69 %).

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

SHOOTER_Z = 0.5     # m: where a robot's shot leaves it
BACK_S = 1.5        # s: how far back a track is extended
MAX_PX = 30.0       # the path must pass this close to the robot across the screen (30, 60, 100 tried: 30 best on the marks)
STEP = 1 / 30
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


def credit(entry, cam, paths, teams):
    """(team, distance px) of the robot the ball came from, or (None, best distance)."""
    pts = backwards(entry["track"])
    best = (None, math.inf)
    for team in teams:
        if team not in paths:
            continue
        d = math.inf
        for t, u, v in pts:
            p = screen_at(cam, paths[team], t)
            if p is not None:
                d = min(d, abs(u - p[0]) if MODE == "u" else math.hypot(u - p[0], v - p[1]))
        if d < best[1]:
            best = (team, d)
    return best if best[1] <= MAX_PX else (None, best[1])


def video_to_match(tel):
    """video seconds -> match seconds, from the telemetry's own samples."""
    pairs = sorted({(r["video_sec"], r["time_sec"]) for recs in tel["teams"].values() for r in recs})
    vs, ms = np.array([p[0] for p in pairs]), np.array([p[1] for p in pairs])
    return lambda v: float(np.interp(v, vs, ms))


def split(tel, entries, cam):
    alli = {**{t: "red" for t in tel["red_teams"]}, **{t: "blue" for t in tel["blue_teams"]}}
    paths = robot_paths(tel)
    to_match = video_to_match(tel)
    credited = []
    for e in entries:
        if e.get("active") is False:
            continue
        team, d = credit(e, cam, paths, [t for t, a in alli.items() if a == e["hub"]])
        credited.append({"t": to_match(e["t"]), "hub": e["hub"], "team": team, "px": round(d, 1)})
    final = tel["scoreboard_final"]
    # the match split
    by_match = {}
    for al in ("red", "blue"):
        c = defaultdict(int)
        for x in credited:
            if x["hub"] == al and x["team"]:
                c[x["team"]] += 1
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
        c = defaultdict(int)
        for x in credited:
            if x["hub"] == al and x["team"] and t0 + w0 <= x["t"] <= t0 + w1:
                c[x["team"]] += 1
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
    if a.out:
        json.dump({"credited": credited, "by_match": by_match, "by_rise": by_rise}, open(a.out, "w"))


if __name__ == "__main__":
    main()
