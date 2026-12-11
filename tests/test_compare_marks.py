"""scripts/compare_marks.py: hand marks against the per-robot FUEL estimate."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from compare_marks import compare  # noqa: E402


def tel(credits):
    fuel = [{"t": 30.0, "alliance": "red", "delta": 4}, {"t": 60.0, "alliance": "red", "delta": 2}, {"t": 61.0, "alliance": "blue", "delta": 3}]
    return {"match_key": "x", "red_teams": ["1", "2", "3"], "blue_teams": ["4", "5", "6"],
            "clock": {"source": "scoreboard", "auto_offset_sec": 5.0, "teleop_offset_sec": 7.0},
            "fuel_events": fuel,
            "shots": {"events": [dict(e, credit=c) for e, c in zip(fuel, credits) if c]}}


def marks(spells, roles=None):
    return {"format": "robotdetector-shot-marks", "marks": [{"team": t, "t0": a, "t1": b} for t, a, b in spells], "roles": roles or {}}


def test_a_perfect_estimate_agrees_fully():
    # video time = match time + 7 in teleop: a red rise at match 30 s has its window at video 34-36.7
    m = marks([("1", 34.5, 36.0), ("2", 64.0, 66.5)])
    r = compare(tel([{"1": 4}, {"2": 2}, None]), m)
    assert r["agreement"] == round(6 / 9, 3)            # the blue rise was not marked: not agreed
    assert r["unmarked"] == {"blue": 3}
    assert r["per_team"]["1"]["marked"] == 4 and r["per_team"]["1"]["diff"] == 0


def test_a_rise_shared_by_two_marked_robots_and_a_wrong_credit():
    m = marks([("1", 34.5, 36.0), ("3", 35.0, 36.5)], roles={"1": "cycler"})
    r = compare(tel([{"2": 4}, None, None]), m, scout={"teams": [{"team": "1", "role": {"role": "passer"}}]})
    assert r["per_team"]["1"]["marked"] == 2 and r["per_team"]["3"]["marked"] == 2
    assert r["per_team"]["2"]["diff"] == 4 and r["agreement"] == 0
    assert r["roles"]["1"] == {"classified": "passer", "primary": None, "secondary": None, "marked": "cycler"}
