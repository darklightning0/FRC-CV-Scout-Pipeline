#!/usr/bin/env python3
"""
tune_shots.py — shots.py's settings against hand marks (scripts/mark_shots.html): which settings credit FUEL to the robot that shot it.

    python scripts/tune_shots.py outputs/<key>/telemetry_<key>.json:data/marks/marks_<key>.json [...more pairs] [--top 15]

For every combination in GRID it re-runs shots.attribute on each match and scores it with compare_marks.compare: the share of all FUEL
credited to the robot marked as shooting (agreement) and the mean |difference| per robot. Prints the best combinations, the current
settings, and a leave-one-match-out check (the best on the other matches, scored on this one), so a setting that only fits one match shows.
"""
import argparse
import itertools
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shots  # noqa: E402
import telemetry_clean as T  # noqa: E402
from compare_marks import compare  # noqa: E402

GRID = {
    "OWN_ZONE_M": [None, 0.0, 0.5, 1.0],
    "RANGE_M": [4.0, 5.5, 7.0],
    "MAX_SPEED": [0.8, 1.5, 3.0],
    "WINDOW": [(-3.0, -0.3), (-2.0, -0.3), (-4.0, -0.5), (-3.0, 0.0)],
    "PRELOAD_RULES": [True, False],
}


def run(matches, setting):
    saved = {k: getattr(shots, k) for k in ("OWN_ZONE_M", "RANGE_M", "MAX_SPEED", "WINDOW", "HOPPER", "PRELOAD")}
    try:
        for k, v in setting.items():
            if k == "PRELOAD_RULES":
                if not v:
                    shots.HOPPER, shots.PRELOAD = 10 ** 6, 10 ** 6
            else:
                setattr(shots, k, v)
        out = []
        for tel, marks, field in matches:
            alliance_of = {str(t): "red" for t in tel["red_teams"]} | {str(t): "blue" for t in tel["blue_teams"]}
            est = shots.attribute(tel["fuel_events"], tel["teams"], alliance_of, field)
            out.append(compare({**tel, "shots": est}, marks))
        return out
    finally:
        for k, v in saved.items():
            setattr(shots, k, v)


def score(results):
    total = sum(r["fuel_total"] for r in results)
    agree = sum((r["agreement"] or 0) * r["fuel_total"] for r in results) / total
    return round(agree, 3), round(sum(r["mean_abs_diff"] for r in results) / len(results), 1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pairs", nargs="+", help="telemetry.json:marks.json")
    ap.add_argument("--top", type=int, default=12)
    a = ap.parse_args(argv)
    matches = []
    for p in a.pairs:
        tp, mp = p.split(":")
        tel = json.load(open(tp))
        matches.append((tel, json.load(open(mp)), T.load_field(tel.get("field_id", T.DEFAULT_FIELD_ID))))
    keys = list(GRID)
    rows = []
    for combo in itertools.product(*GRID.values()):
        setting = dict(zip(keys, combo))
        res = run(matches, setting)
        rows.append((score(res), [r["agreement"] for r in res], setting))
    rows.sort(key=lambda r: (-r[0][0], r[0][1]))
    current = {"OWN_ZONE_M": shots.OWN_ZONE_M, "RANGE_M": shots.RANGE_M, "MAX_SPEED": shots.MAX_SPEED, "WINDOW": shots.WINDOW, "PRELOAD_RULES": True}
    cur = run(matches, current)
    print(f"current {current}: agreement {score(cur)[0]}, mean |diff| {score(cur)[1]} FUEL, per match {[r['agreement'] for r in cur]}")
    for (ag, md), per, s in rows[: a.top]:
        print(f"  agreement {ag:.3f}  mean |diff| {md:5.1f}  per match {per}  {s}")
    if len(matches) > 1:
        print("leave one match out (best on the others -> this one):")
        for i in range(len(matches)):
            rest = [m for j, m in enumerate(matches) if j != i]
            scored = sorted(((score(run(rest, r[2])), r[2]) for r in rows[: 60]), key=lambda x: -x[0][0])[0]
            held = run([matches[i]], scored[1])[0]
            print(f"  {matches[i][0].get('match_key')}: {held['agreement']} with {scored[1]} (others {scored[0][0]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
