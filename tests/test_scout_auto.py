"""What a robot did in AUTO (scout_profile.auto_summary)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import scout_profile as SP  # noqa: E402
from telemetry_clean import load_field  # noqa: E402


def test_a_blue_robot_driving_out_through_the_trench():
    f = load_field()
    # starts on blue's line at high y (its drivers' left), drives along the trench lane past blue's hub line into the neutral zone
    recs = [{"time_sec": k * 0.1, "x_m": 3.5 + 0.3 * k * 0.1, "y_m": 7.5} for k in range(0, 101)]       # 0-10 s, to x 6.5
    recs += [{"time_sec": 10 + k * 0.1, "x_m": 6.5, "y_m": 7.5} for k in range(1, 101)]                 # still to 20 s
    ev = [{"t": 5.0, "alliance": "blue", "delta": 4, "credit": {"111": 3.0, "222": 1.0}},
          {"t": 22.0, "alliance": "blue", "delta": 2, "credit": {"111": 2.0}},
          {"t": 40.0, "alliance": "blue", "delta": 5, "credit": {"111": 5.0}}]
    a = SP.auto_summary(recs, "blue", f, ev, "111")
    assert a["start"] == [3.5, 7.5] and a["start_side"] == "left"
    assert a["end"] == [6.5, 7.5] and a["distance_m"] == 3.0
    assert a["furthest_zone"] == "neutral" and a["crossings"]["trench"] == 1
    assert a["fuel"] == 5.0                                     # before TELEOP only
    assert a["coverage"] == 1.0 and a["path"][0] == [0.0, 3.5, 7.5] and len(a["path"]) == 41


def test_the_same_y_is_the_other_side_for_red():
    assert SP.side_label("red", 7.5, 8.069) == "right" and SP.side_label("blue", 7.5, 8.069) == "left"


def test_no_samples_in_auto():
    a = SP.auto_summary([{"time_sec": 30.0, "x_m": 1.0, "y_m": 1.0}], "blue", load_field(), [], "111")
    assert a["start"] is None and a["path"] == [] and a["coverage"] == 0.0


def test_a_start_on_the_other_half_is_flagged():
    recs = [{"time_sec": k * 0.1, "x_m": 3.4, "y_m": 2.4} for k in range(50)]
    assert "start_suspect" in SP.auto_summary(recs, "red", load_field(), [], "10213")
    assert "start_suspect" not in SP.auto_summary(recs, "blue", load_field(), [], "5883")


def test_a_robot_hidden_under_the_trench_starts_at_its_line():
    # blue, first seen 0.2 s into AUTO already past its starting line, in the trench lane (high y): it started at the line
    f = load_field()
    recs = [{"time_sec": 0.2 + k * 0.1, "x_m": 4.9 + 0.2 * k, "y_m": 7.5} for k in range(0, 50)]
    a = SP.auto_summary(recs, "blue", f)
    assert a["start_hidden"]
    assert a["start"] == [round(f.blue_zone_x - SP.HALF_ROBOT, 2), 7.5]
    assert a["start_seen"][:2] == [0.2, 4.9]
    assert a["path"][0] == [0.0, *a["start"]] and a["path"][1][1] == 4.9


def test_a_robot_seen_at_the_start_keeps_its_start():
    f = load_field()
    recs = [{"time_sec": k * 0.1, "x_m": 3.5 + 0.2 * k, "y_m": 7.5} for k in range(0, 50)]
    a = SP.auto_summary(recs, "blue", f)
    assert "start_hidden" not in a and a["start"] == [3.5, 7.5]
