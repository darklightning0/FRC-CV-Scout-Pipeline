"""Primary and secondary roles from a timeline of 10 s stretches (scout_profile.role_timeline, primary_secondary)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import scout_profile as SP  # noqa: E402


def _w(roles):
    return [{"t0": 10.0 * i, "t1": 10.0 * (i + 1), "role": r, "why": ""} for i, r in enumerate(roles)]


def test_the_secondary_is_the_commonest_other_role_over_a_fifth():
    r = SP.primary_secondary("defender", _w(["defender"] * 4 + ["passer"] * 3 + ["cycler"] * 2 + ["idle"]))
    assert r["role"] == "defender" and r["secondary"] == "passer" and r["idle_from"] is None
    r = SP.primary_secondary("cycler", _w(["cycler"] * 9 + ["passer"]))
    assert r["secondary"] is None                   # 10 %: an odd pass is not a second role


def test_the_primary_is_kept_even_when_the_stretches_vote_otherwise():
    # defending comes in bursts: a defender's stretches may mostly read as something else
    r = SP.primary_secondary("defender", _w(["cycler"] * 6 + ["defender"] * 3))
    assert r["role"] == "defender" and r["secondary"] == "cycler"


def test_a_robot_that_stops_for_good_gets_idle_from():
    r = SP.primary_secondary("cycler", _w(["cycler"] * 10 + ["idle"] * 5))
    assert r["idle_from"] == 100.0
    assert SP.primary_secondary("cycler", _w(["cycler"] * 10 + ["idle"] * 2))["idle_from"] is None


def test_role_timeline_labels_a_stretch_by_zone_and_credit():
    from telemetry_clean import load_field
    f = load_field()
    recs = []
    for i in range(300):                            # 30 s: 10 s in its own zone, 10 s in the neutral zone, 10 s still
        t = i * 0.1
        x, s = (2.0, 1.0) if t < 10 else (8.0, 1.0) if t < 20 else (8.0, 0.0)
        recs.append({"time_sec": t, "x_m": x, "y_m": 4.0, "speed_mps": s})
    w = SP.role_timeline(recs, "blue", f, None, credit_times=[5.0], match_len=30.0)
    assert [x["role"] for x in w] == ["cycler", "passer", "idle"]
