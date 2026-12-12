import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import export_scout as ex  # noqa: E402
import scout_profile as sp  # noqa: E402
import telemetry_clean as tc  # noqa: E402

F = tc.load_field()


def track(fn, t0=0.0, t1=163.0, hz=60):
    out, seg = [], 0
    for t in np.arange(t0, t1, 1 / hz):
        x, y = fn(t)
        out.append({"frame": int(t * 60), "time_sec": round(float(t), 4), "x_m": x, "y_m": y, "seg": seg, "id": "ocr"})
    # speeds and course from differences
    for a, b in zip(out, out[1:] + [out[-1]]):
        dt = max(b["time_sec"] - a["time_sec"], 1e-9)
        vx, vy = (b["x_m"] - a["x_m"]) / dt, (b["y_m"] - a["y_m"]) / dt
        s = math.hypot(vx, vy)
        a.update(vx_mps=vx, vy_mps=vy, speed_mps=s, course_deg=math.degrees(math.atan2(vy, vx)) if s >= 0.3 else None)
    out[-1].update(vx_mps=out[-2]["vx_mps"], vy_mps=out[-2]["vy_mps"], speed_mps=out[-2]["speed_mps"], course_deg=out[-2]["course_deg"])
    return out


def shuttle(x0, x1, period, y=2.5):
    """Back and forth between x0 and x1 (a cycler: home, out to collect, home)."""
    def f(t):
        ph = (t % period) / period
        u = 2 * ph if ph < 0.5 else 2 - 2 * ph
        return x0 + (x1 - x0) * u, y
    return f


def test_a_cycler_shuttling_home_and_out():
    p = sp.profile(track(shuttle(2.0, 7.0, 10.0, y=0.6)), "blue", F)
    assert p["cycles"] >= 14 and 9 <= p["cycle_sec_median"] <= 11
    assert p["routes"]["trench"] >= 28 and p["routes"]["bump"] == 0      # y 0.6: the trench lane
    assert 0.9 <= p["top_speed_mps"] <= 1.05                              # 10 m per 10 s
    assert sp.classify({**p, "fuel_share": 0.4})["role"] == "cycler"


def test_roles_idle_stealer_defender_passer():
    still = sp.profile(track(lambda t: (13.1, 0.7)), "red", F)
    assert sp.classify(still)["role"] == "idle"
    tl = {"t": list(np.arange(0, 163, 0.5)), "blue_active": [], "red_active": []}
    for t in tl["t"]:                        # red's hub off in 23-63, on otherwise
        tl["red_active"].append(not (23 <= t < 63)); tl["blue_active"].append(True)
    raider = sp.profile(track(shuttle(9.0, 14.0, 8.0, y=6.0)), "blue", F, tl)
    assert sp.classify(raider)["role"] in ("stealer", "defender")
    roamer = sp.profile(track(shuttle(6.0, 10.0, 8.0, y=4.0)), "blue", F)
    assert sp.classify({**roamer, "fuel_share": 0.05})["role"] == "passer"


def test_export_frames_teams_and_format():
    blue = track(shuttle(2.0, 7.0, 10.0))
    blue = [r for r in blue if not 50 <= r["time_sec"] < 52]          # a 2 s gap
    tel = {"telemetry_version": 2, "frame": "wpilib", "field_id": F.id, "match_key": "m", "time_base": "match",
           "red_teams": ["9427"], "blue_teams": ["9079"],
           "teams": {"9079": blue, "9427": track(lambda t: (13.0, 4.0))},
           "quality": {}, "scoreboard": {"t": [0.0, 30.0], "red_score": [0, 5], "blue_score": [0, 7],
                                         "red_fuel": [0, 5], "blue_fuel": [0, 6],
                                         "red_active": [True, False], "blue_active": [True, True]},
           "scoreboard_final": {"red_score": 5, "blue_score": 7, "red_fuel": 5, "blue_fuel": 6},
           "shots": {"per_team": {}, "events": [{"t": 30.0, "alliance": "blue", "delta": 6, "credit": {"9079": 6}}]}}
    d = ex.build(tel)
    assert d["format"] == "ordinate2d-scout" and d["version"] == 1 and d["frame"] == "wpilib"
    assert [t["team"] for t in d["teams"]] == ["9079", "9427"] and len(d["frames"]) == 1631
    f = d["frames"]
    assert f[0]["p"] == "auto" and f[215]["p"] == "pause" and f[300]["p"] == "transition" and f[400]["p"] == "shift1"
    assert f[1400]["p"] == "endgame"
    assert f[350]["s"] == [7, 5] and f[350]["a"] == [1, 0] and f[100]["s"] == [0, 0]
    assert f[510]["r"][0] is None and f[530]["r"][0] is not None and f[10]["r"][1][:2] == [13.0, 4.0]
    assert f[10]["r"][1][2] is None and f[10]["r"][0][3] == 0
    assert d["events"][0]["credit"] == {"9079": 6} and d["result"]["blue"] == 7
    json.dumps(d)                                                     # plain JSON
    assert "shooter" not in d["teams"][0]
    m = ex.build(tel, {"9427": "turret"})                             # the team's own mark (--turret 9427)
    assert m["teams"][1]["shooter"] == {"kind": "turret", "source": "marked"} and "shooter" not in m["teams"][0]


def test_old_frame_telemetry_is_refused():
    import pytest
    with pytest.raises(ValueError):
        ex.build({"teams": {}, "field_id": F.id})
