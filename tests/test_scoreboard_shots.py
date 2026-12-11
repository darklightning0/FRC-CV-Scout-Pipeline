import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import scoreboard as sb  # noqa: E402
import shots  # noqa: E402
import telemetry_clean as tc  # noqa: E402


def test_parse_int():
    assert sb.parse_int(["1", "36"]) == 136 and sb.parse_int([]) is None
    assert sb.parse_int(["12345"]) is None
    assert sb.parse_int(["39/100"]) == 39 and sb.parse_int(["262/360"]) == 262 and sb.parse_int(["1", "/", "100"]) == 1


def test_misreads_are_removed_and_series_never_falls():
    t = np.arange(0, 10, 0.5)
    v = [0, 0, 3, 3, 3, 93, 5, 5, None, 7, 7, 1, 7, 9, 9, 13, 9, 10, 10, 12]
    out = sb.clean_series(t, v)
    assert list(np.diff(out)[~np.isnan(np.diff(out))] >= 0) and all(np.diff(out) >= 0)
    assert 93 not in out and out[11] == 7       # the lone 93 and the lost digit (1) are gone
    assert out[-1] == 12


def test_timeline_events_and_hub_state():
    readings = []
    for i in range(0, 120):
        tv = 5 + i * 0.5                         # video seconds; match = video - 5
        m = tv - 5
        red = int(m)                             # red scores 1 FUEL a second while active
        readings.append({"t": tv, "red_score": red, "blue_score": 0, "red_fuel": red,
                         "blue_fuel": 0, "red_arrow": 0.47, "blue_arrow": 0.47 if m < 20 else 0.0})
    readings[30]["red_fuel"] = 99                # a misread
    tl = sb.build_timeline(readings, lambda v: v - 5)
    assert tl["t"][0] == 0 and 99 not in tl["red_fuel"]
    ev = sb.fuel_events(tl)
    assert sum(e["delta"] for e in ev if e["alliance"] == "red") == tl["red_fuel"][-1]
    assert tl["blue_active"][10] is True and tl["blue_active"][-1] is False
    assert sb.summary(tl)["red_fuel"] == 59


def _track(x, y, t0=0, t1=60, speed=0.2):
    return [{"time_sec": t, "x_m": x, "y_m": y, "speed_mps": speed}
            for t in np.arange(t0, t1, 1 / 60)]


def test_shots_go_to_robots_near_their_hub_and_still():
    f = tc.load_field()
    teams = {
        "11300": _track(2.0, 2.0),                 # 3.4 m from the blue hub, in its alliance zone, parked: a shooter
        "9079": _track(9.0, 6.0, speed=3.0),       # driving fast in the neutral zone
        "5665": _track(7.5, 2.0),                  # parked in the neutral zone, 3.7 m from its hub: a passer (the net is that side)
        "8169": _track(1.0, 7.5, t0=30),           # in range only from t = 30
        "9427": _track(13.0, 4.0),                 # red, near the red hub
    }
    alliance = {"11300": "blue", "9079": "blue", "8169": "blue", "9427": "red", "5665": "blue"}
    ev = [{"t": 10.0, "alliance": "blue", "delta": 4},
          {"t": 40.0, "alliance": "blue", "delta": 6},
          {"t": 20.0, "alliance": "red", "delta": 2}]
    r = shots.attribute(ev, teams, alliance, f)
    p = r["per_team"]
    # 11300 scores the first; it never moves, so after the pause it has nothing left: the second is 8169's
    assert p["11300"]["fuel_est"] == pytest.approx(4, abs=0.2)
    assert p["8169"]["fuel_est"] == pytest.approx(6, abs=0.2)
    assert p["9079"]["fuel_est"] == 0 and p["5665"]["fuel_est"] == 0
    assert p["9427"]["fuel_est"] == 2
    assert r["unattributed"] == {}
    assert p["11300"]["median_distance_to_hub_m"] == pytest.approx(np.hypot(2.0 - f.hub_x[0], 2.0 - f.h / 2), abs=0.01)


def test_a_rise_nobody_could_have_scored_stays_unattributed():
    f = tc.load_field()
    teams = {"9079": _track(14.0, 4.0)}            # blue robot deep on the red side
    r = shots.attribute([{"t": 10.0, "alliance": "blue", "delta": 3}], teams, {"9079": "blue"}, f)
    assert r["unattributed"] == {"blue": 3} and r["per_team"]["9079"]["fuel_est"] == 0


def test_a_blank_first_reading_does_not_lose_the_first_fuel():
    readings = [{"t": 0.0, "red_fuel": None, "blue_fuel": None},
                {"t": 0.5, "red_fuel": 2, "blue_fuel": 0},
                {"t": 1.0, "red_fuel": 3, "blue_fuel": 0}]
    tl = sb.build_timeline(readings, lambda v: v)
    assert sum(e["delta"] for e in sb.fuel_events(tl)) == 3


def test_a_robot_keeps_shooting_in_a_burst_and_reloads_after_driving():
    f = tc.load_field()
    hx, hy = f.hub_x[0], f.h / 2
    # parked 3 m from the blue hub (in its zone) until t = 30, drives a loop of ~8 m to t = 40, parks again
    recs = []
    for t in np.arange(0, 60, 1 / 60):
        if 30 <= t < 40:
            a = (t - 30) / 10 * 2 * np.pi
            x, y, sp = hx - 3 - 1.3 * np.sin(a), hy + 1.3 * (1 - np.cos(a)), 0.9
        else:
            x, y, sp = hx - 3, hy, 0.1
        recs.append({"time_sec": t, "x_m": x, "y_m": y, "speed_mps": sp})
    ev = [{"t": t, "alliance": "blue", "delta": 1} for t in (5, 7, 9, 20, 50)]
    r = shots.attribute(ev, {"9079": recs}, {"9079": "blue"}, f)
    got = [e["credit"].get("9079", 0) for e in r["events"]]
    assert got == [1, 1, 1, 0, 1]          # a burst, then empty (11 s on, past BURST_GAP), then reloaded by the drive


def test_a_robot_that_never_moves_is_credited_its_preload_at_most():
    f = tc.load_field()
    parked = _track(f.hub_x[0] - 2.5, f.h / 2 + 1.0, speed=0.05)
    ev = [{"t": 3.0 + 1.5 * k, "alliance": "blue", "delta": 2} for k in range(30)]      # a steady stream, 60 FUEL
    r = shots.attribute(ev, {"9079": parked}, {"9079": "blue"}, f)
    assert r["per_team"]["9079"]["fuel_est"] == shots.PRELOAD
    assert r["unattributed"] == {"blue": 60 - shots.PRELOAD}
