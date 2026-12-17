"""
export_scout.py — clean telemetry -> "ordinate2d-scout" v1, the file Ordinate 2D reads.

The Field tab's "Match replay" draws it (real robots on the 2026 field, the
score and the hubs from the broadcast), and robot_gym uses it for ghosts
(robots that drive a recorded path) and for calibrating profiles and roles.

  python src/export_scout.py outputs/<key>/telemetry_<key>.json [--out scout_<key>.json]

Format (all positions in the field file's frame, robot_gym's: blue wall at
x = 0; times are match seconds, AUTO 0-20, TELEOP from 23, end at 163):

  format "ordinate2d-scout", version 1, field, frame "wpilib", dt 0.1,
  match_key, event_key, time_base, source {...},
  teams [{team, alliance, quality {...}, profile {...}, role {role, why},
          drive {maxSpeed, maxAccel}, auto {...} (scout_profile.auto_summary)}],
  frames [{t, p (period), a [blue, red] hubs active, s [blue, red] score,
           f [blue, red] FUEL scored,
           r [per team, in teams' order: [x, y, course, q] or null]}],
  events [{t, kind "fuel", alliance, delta, credit {team: FUEL}}],
  result {blue, red, blue_fuel, red_fuel}

course: direction of travel in radians (counter-clockwise from +x), null when
slower than 0.3 m/s (a swerve's heading is not known). q: how the sample was
named: 0 bumper OCR, 1 the tracker slot of an OCR'd track, 2 the pigeonhole
rule, 3 the second camera view. null: no sample within 0.05 s.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from scout_profile import auto_summary, classify, primary_secondary, profile, role_timeline, twin_drive
from telemetry_clean import (AUTO_LEN, DEFAULT_FIELD_ID, END_GAME_START, MATCH_LEN, TELEOP_START,
                             load_field)

FORMAT, VERSION = "ordinate2d-scout", 1
DT = 0.1
Q = {"ocr": 0, "master": 1, "provisional": 2, "pigeonhole": 2, "view2": 3, "parked": 4}
SHIFT1 = TELEOP_START + 10.0
SHIFT_LEN = 25.0


def period(t: float) -> str:
    """robot_gym.game.match.period's names."""
    if t < AUTO_LEN:
        return "auto"
    if t < TELEOP_START:
        return "pause"
    if t < SHIFT1:
        return "transition"
    if t < END_GAME_START:
        return "shift%d" % (1 + int((t - SHIFT1) // SHIFT_LEN))
    if t < MATCH_LEN:
        return "endgame"
    return "over"


def _sampler(recs: list[dict]):
    ts = np.array([r["time_sec"] for r in recs])

    def at(t):
        if not len(ts):
            return None
        i = int(np.searchsorted(ts, t))
        best = None
        for k in (i - 1, i):
            if 0 <= k < len(ts) and abs(ts[k] - t) <= DT / 2 + 1e-9 and (best is None or abs(ts[k] - t) < abs(ts[best] - t)):
                best = k
        if best is None:
            return None
        r = recs[best]
        c = r.get("course_deg")
        return [round(r["x_m"], 3), round(r["y_m"], 3),
                None if c is None else round(math.radians(c), 3), Q.get(r.get("id"), 2)]
    return at


def _board_at(tl: dict):
    ts = np.array(tl.get("t") or [])

    def at(key, t, default=None):
        if not len(ts):
            return default
        i = int(np.searchsorted(ts, t, side="right")) - 1
        if i < 0:
            return default
        v = tl[key][i]
        return default if v is None else v
    return at


def build(tel: dict, shooters: dict | None = None) -> dict:
    """shooters: {team: "turret" | "fixed"}, the team's own marks (--turret/--fixed): written as the team's "shooter"."""
    field = load_field(tel.get("field_id", DEFAULT_FIELD_ID))
    if tel.get("frame") != "wpilib":
        raise ValueError("This telemetry has the old frame (near guardrail at y = 0): re-clean it first "
                         "(python src/telemetry_clean.py raw_tracks_<key>.json).")
    red = [str(t) for t in tel.get("red_teams", [])]
    blue = [str(t) for t in tel.get("blue_teams", [])]
    order = [t for t in blue + red if t in tel["teams"]]
    alliance = {t: ("blue" if t in blue else "red") for t in order}
    tl = tel.get("scoreboard") or {}
    final = tel.get("scoreboard_final") or {}
    shots = (tel.get("shots") or {}).get("per_team", {})
    credit_times = {}
    for ev in (tel.get("shots") or {}).get("events", []):
        for t, c in (ev.get("credit") or {}).items():
            if c >= 0.5:
                credit_times.setdefault(str(t), []).append(ev["t"])
    teams = []
    for t in order:
        a = alliance[t]
        p = profile(tel["teams"][t], a, field, tl or None, shots.get(t), final.get(f"{a}_fuel"))
        windows = role_timeline(tel["teams"][t], a, field, tl or None, credit_times.get(t), MATCH_LEN)
        role = classify(p)
        teams.append({"team": t, "alliance": a, "quality": tel.get("quality", {}).get(t, {}),
                      "profile": p, "role": role, "roles": {**primary_secondary(role["role"], windows), "timeline": windows},
                      "drive": twin_drive(p),
                      "auto": auto_summary(tel["teams"][t], a, field, (tel.get("shots") or {}).get("events", []), t, AUTO_LEN)})
        if t in (shooters or {}):
            teams[-1]["shooter"] = {"kind": shooters[t], "source": "marked"}
    samplers = [_sampler(sorted(tel["teams"][t], key=lambda r: r["time_sec"])) for t in order]
    board = _board_at(tl)
    frames = []
    for k in range(int(round(MATCH_LEN / DT)) + 1):
        t = round(k * DT, 2)
        frames.append({
            "t": t, "p": period(t),
            "a": [int(bool(board("blue_active", t, True))), int(bool(board("red_active", t, True)))],
            "s": [board("blue_score", t, 0), board("red_score", t, 0)],
            "f": [board("blue_fuel", t, 0), board("red_fuel", t, 0)],
            "r": [s(t) for s in samplers],
        })
    events = [{"t": e["t"], "kind": "fuel", "alliance": e["alliance"], "delta": e["delta"],
               "credit": e.get("credit", {})} for e in (tel.get("shots") or {}).get("events", [])]
    return {
        "format": FORMAT, "version": VERSION, "field": field.id, "frame": "wpilib", "dt": DT,
        "match_key": tel.get("match_key"), "event_key": tel.get("event_key"),
        "time_base": tel.get("time_base"),
        "source": {"tool": "RobotDetector", "telemetry_version": tel.get("telemetry_version"),
                   "processed_at": tel.get("processed_at"), "clock": tel.get("clock"),
                   "camera_check": tel.get("camera_check"),
                   "shots_method": (tel.get("shots") or {}).get("method")},
        "teams": teams,
        "frames": frames,
        "events": events,
        "result": {"blue": final.get("blue_score"), "red": final.get("red_score"),
                   "blue_fuel": final.get("blue_fuel"), "red_fuel": final.get("red_fuel")},
    }


def main():
    ap = argparse.ArgumentParser(description="Clean telemetry -> ordinate2d-scout v1")
    ap.add_argument("telemetry")
    ap.add_argument("--out", default=None)
    ap.add_argument("--turret", default="", help="teams with a turret, comma separated (the team's own knowledge: a pit visit, a video)")
    ap.add_argument("--fixed", default="", help="teams with a fixed shooter (it turns the whole robot to aim), comma separated")
    a = ap.parse_args()
    marks = {t.strip(): "fixed" for t in a.fixed.split(",") if t.strip()}
    marks.update({t.strip(): "turret" for t in a.turret.split(",") if t.strip()})
    tel = json.loads(Path(a.telemetry).read_text())
    d = build(tel, marks)
    out = Path(a.out) if a.out else Path(a.telemetry).with_name(
        Path(a.telemetry).name.replace("telemetry_", "scout_"))
    out.write_text(json.dumps(d, separators=(",", ":")))
    print(f"{out}: {len(d['teams'])} teams, {len(d['frames'])} frames, {len(d['events'])} FUEL events, "
          f"{out.stat().st_size / 1e6:.1f} MB")
    for tm in d["teams"]:
        p = tm["profile"]
        print(f"  {tm['team']} ({tm['alliance']}): {tm['role']['role']} ({tm['role']['why']}); "
              f"top {p.get('top_speed_mps')} m/s, accel {p.get('accel_mps2')} m/s2, zones {p.get('zone_pct')}, "
              f"routes {p.get('routes')}, cycles {p.get('cycles')}" + (f", {tm['shooter']['kind']}" if tm.get("shooter") else ""))


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
