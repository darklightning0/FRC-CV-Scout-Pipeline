#!/usr/bin/env python3
"""
compare_marks.py — hand-marked shooting (scripts/mark_shots.html) against shots.py's FUEL per robot and scout_profile.py's roles.

    python scripts/compare_marks.py outputs/<key>/telemetry_<key>.json marks_<key>.json [--scout outputs/<key>/scout_<key>.json] [--json out.json]

The truth from the marks: each FUEL counter rise is shared equally among the alliance's robots marked as shooting at some moment in
the same window before it that shots.py uses (WINDOW). A rise with no robot marked then is "unmarked" (a missed mark, or a counter
delay longer than the window).

Printed:
  * per team: FUEL from the marks, the estimate, the difference;
  * agreement: the share of all FUEL credited to the same robot by both (sum over rises of min(estimate, marks) per robot);
  * roles marked against roles classified, when a scout file is given.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from shots import WINDOW  # noqa: E402
from telemetry_clean import ClockSync  # noqa: E402


def truth_from_marks(fuel_events, marks, alliance_of, clock: ClockSync, window=WINDOW):
    """Per rise {team: FUEL} from the marks (match time), and the FUEL nobody was marked for."""
    spells = defaultdict(list)
    for m in marks:
        spells[str(m["team"])].append((clock.match_time(m["t0"]), clock.match_time(m["t1"])))
    out, unmarked = [], defaultdict(float)
    for e in fuel_events:
        lo, hi = e["t"] + window[0], e["t"] + window[1]
        who = [t for t, a in alliance_of.items() if a == e["alliance"] and any(s0 <= hi and s1 >= lo for s0, s1 in spells.get(t, []))]
        out.append({t: e["delta"] / len(who) for t in who})
        if not who:
            unmarked[e["alliance"]] += e["delta"]
    return out, dict(unmarked)


def compare(tel: dict, marks: dict, scout: dict | None = None) -> dict:
    alliance_of = {str(t): "red" for t in tel["red_teams"]} | {str(t): "blue" for t in tel["blue_teams"]}
    c = tel.get("clock") or {}
    clock = ClockSync(c.get("auto_offset_sec"), c.get("teleop_offset_sec")) if c.get("source") == "scoreboard" else ClockSync(None, None)
    fuel = tel.get("fuel_events") or []
    truth, unmarked = truth_from_marks(fuel, marks.get("marks", []), alliance_of, clock)
    est_events = (tel.get("shots") or {}).get("events") or []
    est_by_t = defaultdict(lambda: defaultdict(float))
    for e in est_events:
        for team, v in (e.get("credit") or {}).items():
            est_by_t[(round(e["t"], 2), e["alliance"])][str(team)] += v
    per = {t: {"alliance": a, "marked": 0.0, "estimate": 0.0} for t, a in alliance_of.items()}
    same = total = 0.0
    for e, tr in zip(fuel, truth):
        est = est_by_t.get((round(e["t"], 2), e["alliance"]), {})
        total += e["delta"]
        for t in set(tr) | set(est):
            if t in per:
                per[t]["marked"] += tr.get(t, 0.0)
                per[t]["estimate"] += est.get(t, 0.0)
            same += min(tr.get(t, 0.0), est.get(t, 0.0))
    for t, p in per.items():
        p["marked"], p["estimate"] = round(p["marked"], 1), round(p["estimate"], 1)
        p["diff"] = round(p["estimate"] - p["marked"], 1)
        p["spells"] = sum(1 for m in marks.get("marks", []) if str(m["team"]) == t)
    roles = {}
    if scout:
        for t in scout.get("teams", []):
            roles[str(t["team"])] = {"classified": (t.get("role") or {}).get("role"),
                                     "primary": (t.get("roles") or {}).get("role"), "secondary": (t.get("roles") or {}).get("secondary"), "marked": (marks.get("roles") or {}).get(str(t["team"])) or None}
    return {"match_key": tel.get("match_key"), "fuel_total": total, "agreement": round(same / total, 3) if total else None,
            "unmarked": unmarked, "per_team": per, "roles": roles,
            "mean_abs_diff": round(sum(abs(p["diff"]) for p in per.values()) / max(len(per), 1), 1)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("telemetry")
    ap.add_argument("marks")
    ap.add_argument("--scout", default=None)
    ap.add_argument("--json", default=None, help="also write the comparison here")
    a = ap.parse_args(argv)
    tel = json.load(open(a.telemetry))
    marks = json.load(open(a.marks))
    if marks.get("format") != "robotdetector-shot-marks":
        ap.error("the marks file is not from scripts/mark_shots.html")
    r = compare(tel, marks, json.load(open(a.scout)) if a.scout else None)
    print(f"{r['match_key']}: {r['fuel_total']:.0f} FUEL; the estimate credits the marked robot for {100 * (r['agreement'] or 0):.0f} %; "
          f"unmarked {r['unmarked'] or 'none'}; mean |difference| {r['mean_abs_diff']} FUEL per robot")
    print(f"{'team':>6} {'all.':>5} {'spells':>6} {'marked':>7} {'estimate':>8} {'diff':>6}   role marked / classified / primary+secondary")
    for t, p in r["per_team"].items():
        ro = r["roles"].get(t, {})
        print(f"{t:>6} {p['alliance']:>5} {p['spells']:>6} {p['marked']:>7} {p['estimate']:>8} {p['diff']:>+6}   "
              f"{ro.get('marked') or '-'} / {ro.get('classified') or '-'} / {ro.get('primary') or '-'}" + (f"+{ro['secondary']}" if ro.get('secondary') else ""))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(r, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
