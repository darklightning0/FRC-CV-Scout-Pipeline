import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import telemetry_clean as tc  # noqa: E402

FPS = 60


def test_field_2026():
    f = tc.load_field()
    assert f.w == pytest.approx(16.541) and f.h == pytest.approx(8.069)
    assert f.blue_zone_x == pytest.approx(4.0287, abs=1e-3)
    assert f.hub_x[0] == pytest.approx(4.6256, abs=1e-3)
    assert f.hub_x[1] == pytest.approx(16.541 - 4.6256, abs=1e-3)
    assert f.zone(1) == "blue" and f.zone(8) == "neutral" and f.zone(15) == "red"
    assert f.lane(0.6) == "trench" and f.lane(7.5) == "trench"
    assert f.lane(2.5) == "bump" and f.lane(5.5) == "bump"
    # the old rule called y = 1.8 a trench; it is the bump
    assert f.lane(1.8) == "bump"
    assert tc.load_field("2026-andymark").h < 8.1


@pytest.mark.parametrize("texts,want", [
    (["1:52"], 112), (["152"], 112), (["0:07"], 7), (["2:20"], 140),
    (["1", ":52"], 112), (["3:20"], None), (["1:75"], None), ([], None), (["abc"], None),
])
def test_parse_clock(texts, want):
    assert tc.parse_clock(texts) == want


def _readings(off_auto, off_tele, step=0.5, until=175.0):
    """What the broadcast shows at video time t, ceil of the time left."""
    out, t = [], 0.0
    while t < until:
        m_a, m_t = t - off_auto, t - off_tele
        if m_a < 0:
            c = 20
        elif m_a < 20:
            c = math.ceil(20 - m_a - 1e-9)
        elif m_t < 23:
            c = 140 if m_a > 21 else 0
        elif m_t < 163:
            c = math.ceil(140 - (m_t - 23) - 1e-9)
        else:
            c = 0
        out.append((round(t, 3), c))
        t += step
    return out


def test_fit_clock_recovers_offsets_and_variable_pause():
    r = _readings(6.3, 7.4)   # the real pause was 4.1 s, not 3
    r[40] = (r[40][0], 99)    # an OCR misread loses the vote
    ck = tc.fit_clock(r)
    assert ck.source == "scoreboard"
    assert ck.off_auto == pytest.approx(6.3, abs=0.3)
    assert ck.off_tele == pytest.approx(7.4, abs=0.3)
    assert ck.match_time(6.3 + 10) == pytest.approx(10, abs=0.3)
    assert ck.match_time(7.4 + 100) == pytest.approx(100, abs=0.3)
    # the pause maps onto 20..23 and the inverse agrees
    mid = ck.match_time(6.3 + 22)
    assert 20 <= mid <= 23
    for m in (5, 21.5, 90, 163):
        assert ck.match_time(ck.video_time(m)) == pytest.approx(m, abs=1e-6)


def test_fit_clock_unreadable_falls_back_to_video():
    ck = tc.fit_clock([(1.0, None), (2.0, None)])
    assert ck.source == "video" and ck.match_time(12.5) == 12.5


def _rec(frame, x, y, team=None, tid=None, mid="red_1", width=0.85):
    return {"frame": frame, "master_id": mid, "track_id": tid,
            "provisional_team": team, "x_m": x, "y_m": y, "width_m": width}


def _drive(tid, team, f0, f1, x0, y0, vx, vy, mid="red_1"):
    return [_rec(f, x0 + vx * (f - f0) / FPS, y0 + vy * (f - f0) / FPS, team, tid, mid)
            for f in range(f0, f1)]


def test_ghost_is_dropped_but_a_confirmed_still_robot_is_kept():
    ghost = [_rec(f, 13.3, 7.8, "8151", 99, "red_3") for f in range(0, 60 * 20)]
    still = [_rec(f, 2.0, 2.0, "9519", 5, "red_1") for f in range(0, 60 * 20)]
    narrow = [_rec(f, 8 + f / 600, 4, "9427", 7, "red_2", width=0.2) for f in range(0, 120)]
    ev = [{"track_id": 5, "team": "9519"}]
    teams, q, rep = tc.clean_records(ghost + still + narrow, ev, FPS)
    assert "8151" not in teams and "9427" not in teams
    assert len(teams["9519"]) == 60 * 20
    assert rep["ghost_samples_dropped"] == 60 * 20 + 120
    reasons = " ".join(g["reason"] for g in rep["ghost_tracks"])
    assert "static" in reasons and "narrow" in reasons


def test_one_position_per_frame_prefers_ocr_identity():
    a = _drive(1, "9079", 0, 300, 3.0, 3.0, 1.0, 0.0, "blue_1")
    b = _drive(2, "9079", 100, 200, 9.0, 6.0, 0.0, 0.0, "blue_2")   # same name, other place
    ev = [{"track_id": 1, "team": "9079"}]
    teams, q, _ = tc.clean_records(a + b, ev, FPS)
    t = teams["9079"]
    assert len({r["frame"] for r in t}) == len(t) == 300
    assert all(r["x_m"] < 8 for r in t)
    assert q["9079"]["dropped_duplicates"] == 100


def test_jumps_are_rejected_and_a_lasting_jump_starts_a_segment():
    base = _drive(1, "11300", 0, 600, 5.0, 1.0, 0.5, 0.0, "blue_3")
    for i in (100, 101, 102):                       # a 3-frame flicker to the far side
        base[i] = {**base[i], "x_m": 14.0, "y_m": 7.0}
    later = _drive(1, "11300", 600, 1200, 12.0, 6.0, 0.0, 0.1, "blue_3")  # teleport, persists
    ev = [{"track_id": 1, "team": "11300"}]
    teams, q, _ = tc.clean_records(base + later, ev, FPS)
    t = teams["11300"]
    assert q["11300"]["dropped_jumps"] >= 3
    assert q["11300"]["handovers"] == 1
    assert max(r["x_m"] for r in t if r["frame"] < 600) < 14
    assert len({r["seg"] for r in t}) == 2


def test_speed_is_measured_not_zeroed():
    slow = _drive(1, "8169", 0, 600, 3.0, 4.0, 0.3, 0.0, "blue_2")   # 0.3 m/s
    fast = _drive(2, "9427", 0, 60, 6.0, 2.0, 3.0, 4.0, "red_2")     # 5 m/s for 1 s
    ev = [{"track_id": 1, "team": "8169"}, {"track_id": 2, "team": "9427"}]
    teams, _, _ = tc.clean_records(slow + fast, ev, FPS)
    mid = lambda t: sorted(r["speed_mps"] for r in t)[len(t) // 2]
    assert mid(teams["8169"]) == pytest.approx(0.3, abs=0.02)   # old pipeline: 0
    assert mid(teams["9427"]) == pytest.approx(5.0, abs=0.05)
    r = teams["9427"][30]
    assert r["course_deg"] == pytest.approx(math.degrees(math.atan2(4, 3)), abs=1)


def test_smoothing_does_not_cross_gaps_and_noise_is_reduced():
    import random
    rnd = random.Random(1)
    a = [_rec(f, 4 + rnd.gauss(0, 0.03), 4 + rnd.gauss(0, 0.03), None, 1, "red_1")
         for f in range(0, 300)]
    b = [_rec(f, 10 + rnd.gauss(0, 0.03), 4, None, 1, "red_1") for f in range(400, 700)]
    ev = [{"track_id": 1, "team": "9519"}]
    teams, q, _ = tc.clean_records(a + b, ev, FPS)
    t = teams["9519"]
    assert q["9519"]["segments"] == 2
    seg0 = [r for r in t if r["seg"] == 0]
    assert max(abs(r["x_m"] - 4) for r in seg0) < 0.05          # no pull toward x = 10
    assert sorted(r["speed_mps"] for r in seg0)[150] < 0.3       # noise does not read as driving


def test_match_window_and_out_of_field():
    ck = tc.ClockSync(7.0, 8.0)
    recs = _drive(1, "9079", 0, 60 * 175, 2.0, 2.0, 0.05, 0.0, "blue_1")
    recs += [_rec(f, 2.0, 9.5, "9079", 1, "blue_1") for f in range(60 * 30, 60 * 30 + 5)]
    ev = [{"track_id": 1, "team": "9079"}]
    teams, q, _ = tc.clean_records(recs, ev, FPS, ck)
    t = teams["9079"]
    assert min(r["time_sec"] for r in t) >= 0 and max(r["time_sec"] for r in t) <= 163
    assert t[0]["video_sec"] == pytest.approx(7.0, abs=0.02)
    assert q["9079"]["dropped_out_of_field"] == 5


def test_export_lanes_zones_and_v1_fields(tmp_path):
    import json
    import export_ai_telemetry as ex
    f = tc.load_field()
    # blue robot: own zone, out through the trench (y 0.6), back over the bump (y 2.5)
    recs = []
    t = 0.0
    for x, y in [(2, 0.6), (6, 0.6), (6, 2.5), (2, 2.5)]:
        recs.append({"frame": int(t * 60), "time_sec": t, "x_m": x, "y_m": y,
                     "speed_mps": 2.0, "seg": 0})
        t += 2.0
    s = ex.team_summary(recs, "blue", f)
    assert s["trench_crossings"] == 1 and s["bump_crossings"] == 1
    assert s["zone_occupancy_pct"]["alliance"] == 50.0
    tel = {"match_key": "x_qm1", "field_id": f.id, "time_base": "match",
           "red_teams": [], "blue_teams": ["9079"], "teams": {"9079": recs},
           "quality": {"9079": {"coverage_pct": 1.0}}}
    p = tmp_path / "t.json"
    p.write_text(json.dumps(tel))
    out = json.loads(open(ex.process_ai_telemetry(str(p), str(tmp_path / "b.json"))).read())
    team = out["teams_telemetry"]["9079"]
    v1 = {"team_id", "alliance", "max_speed_mps", "avg_speed_mps", "total_distance_m",
          "zone_occupancy_pct", "trench_crossings", "bump_crossings", "auto_path_waypoints",
          "teleop_path_waypoints", "endgame_path_waypoints", "match_path_waypoints", "sample_count"}
    assert v1 <= set(team)
    assert out["schema_version"] == 2 and out["field_dimensions_m"]["width"] == pytest.approx(8.069)


def test_a_name_from_the_other_alliance_is_refused():
    red_box = _drive(7, "8169", 0, 120, 13.0, 4.0, 0.5, 0.0, "red_3")   # blue team on a red slot
    blue = _drive(8, "8169", 0, 120, 3.0, 4.0, 0.5, 0.0, "blue_1")
    ev = [{"track_id": 8, "team": "8169"}]
    teams, _, rep = tc.clean_records(red_box + blue, ev, FPS,
                                     rosters={"red": ["8151", "9427", "9519"], "blue": ["8169"]})
    assert all(r["x_m"] < 8 for r in teams["8169"])
    assert rep["cross_alliance_names_dropped"] == 120


def test_ground_point_is_nearer_the_camera_than_the_body_point():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from homography import box_point
    # a toy camera: image rows map to field y (row 1000 -> y 0, row 200 -> y 8),
    # columns to x; boxes are taller than their footprint, as robots are.
    import numpy as np
    M = np.array([[0.01, 0, 0], [0, -0.01, 10.0], [0, 0, 1.0]])
    box = [500, 700, 600, 800]                 # bottom row 800 -> y = 2.0
    gx, gy = box_point(M, box, "ground", 0.45)
    bx, by = box_point(M, box, "body70")
    assert gy == pytest.approx(2.45)            # bumper edge + half a robot, away from the camera
    assert by == pytest.approx(2.3) and gx == pytest.approx(5.5)
    recs = tc.reproject([{"x_m": 0, "y_m": 0, "box": box}, {"x_m": 1, "y_m": 1}], M, "body70")
    assert recs[0]["y_m"] == pytest.approx(2.3) and recs[1]["x_m"] == 1


def test_older_calibrations_and_raw_files_are_mirrored_to_the_field_frame():
    import homography as hg
    M = np.array([[0.01, 0.0, 0.0], [0.0, 0.01, 0.0], [0.0, 0.0, 1.0]])    # pixel/100 = old metres (near at y 0)
    N = hg.legacy_to_wpilib(M)
    x, y = hg.px_to_field(N, 300, 100)
    assert abs(x - 3.0) < 1e-6 and abs(y - (hg.FIELD_WIDTH_M - 1.0)) < 1e-6
    raw = {"records": [{"frame": 0, "x_m": 3.0, "y_m": 1.0}], "homography": M.tolist(),
           "view2_config": {"halves": [{"H": M.tolist()}]}}
    out = tc.legacy_raw_to_wpilib(raw)
    assert out["frame"] == "wpilib" and abs(out["records"][0]["y_m"] - 7.069) < 1e-6
    assert np.allclose(out["homography"], N) and np.allclose(out["view2_config"]["halves"][0]["H"], N)
    assert tc.legacy_raw_to_wpilib(out)["records"][0]["y_m"] == out["records"][0]["y_m"]    # only once


def test_a_parked_robot_is_given_to_its_missing_team_not_dropped():
    # red: 9427 and 9519 drive all match; 8151 never shows up except as a static unnamed track under the trench for 60 s
    ros = {"red": ["8151", "9427", "9519"], "blue": []}
    drivers = _drive(1, "9427", 0, 60 * 60, 3, 2, 0.05, 0, "red_1") + _drive(2, "9519", 0, 60 * 60, 3, 6, 0.05, 0, "red_2")
    parked = [_rec(f, 13.1, 0.7, None, 112, "red_3") for f in range(0, 60 * 60)]
    wall = [_rec(f, 13.3, 0.2, None, 113, "red_3") for f in range(0, 60 * 60)]          # too near the wall for a robot
    ev = [{"track_id": 1, "team": "9427"}, {"track_id": 2, "team": "9519"}]
    teams, q, rep = tc.clean_records(drivers + parked + wall, ev, FPS, rosters=ros)
    assert rep["parked_tracks"] == [{"track": ["t", 112], "team": "8151"}]
    assert len(teams["8151"]) == 60 * 60 and all(abs(r["x_m"] - 13.1) < 0.05 for r in teams["8151"])
    assert rep["ghost_samples_dropped"] == 60 * 60                                     # the one at the wall still goes
    teams, q, rep = tc.clean_records(drivers + parked, ev, FPS, rosters=ros, parked=False)
    assert "8151" not in teams and rep["parked_tracks"] == []
    # with two robots missing and no names, it is ambiguous: dropped
    teams, q, rep = tc.clean_records(drivers[: 60 * 60] + parked, ev[:1], FPS, rosters=ros)
    assert rep["parked_tracks"] == []


def test_an_unnamed_track_goes_to_the_only_robot_without_one():
    # Bosphorus Final 1: 8725 shot all match from beside the wall; its bumper was never read, so its slot (red_3) had no name at all
    ros = {"red": ["8725", "9427", "9519"], "blue": []}
    drivers = _drive(1, "9427", 0, 60 * 60, 3, 2, 0.05, 0, "red_1") + _drive(2, "9519", 0, 60 * 60, 3, 6, 0.05, 0, "red_2")
    ev = [{"track_id": 1, "team": "9427"}, {"track_id": 2, "team": "9519"}]
    unnamed = _drive(None, None, 0, 60 * 60, 10, 4, 0.03, 0.01, "red_3")
    teams, q, rep = tc.clean_records(drivers + unnamed, ev, FPS, rosters=ros)
    assert rep["pigeonhole_tracks"] == [{"master": "red_3", "team": "8725", "samples": 60 * 60}]
    assert len(teams["8725"]) > 0.9 * 60 * 60 and q["8725"]["pigeonhole_pct"] == 100.0
    # every robot already has a track of its own: the unnamed one stays unnamed
    third = _drive(3, "8725", 0, 60 * 60, 6, 4, 0.05, 0, "red_4")
    teams, q, rep = tc.clean_records(drivers + third + unnamed, ev + [{"track_id": 3, "team": "8725"}], FPS, rosters=ros)
    assert rep["pigeonhole_tracks"] == [] and all(abs(r["x_m"] - 10) > 1 for r in teams["8725"])
    # two robots missing, or two unnamed tracks: ambiguous, nothing given
    teams, q, rep = tc.clean_records(drivers[: 60 * 60] + unnamed, ev[:1], FPS, rosters=ros)
    assert rep["pigeonhole_tracks"] == []
    other = _drive(None, None, 0, 60 * 60, 12, 2, 0.03, 0.01, "red_5")
    teams, q, rep = tc.clean_records(drivers + unnamed + other, ev, FPS, rosters=ros)
    assert rep["pigeonhole_tracks"] == []
