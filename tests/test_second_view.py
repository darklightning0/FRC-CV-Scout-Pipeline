import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import second_view as sv  # noqa: E402
import telemetry_clean as tc  # noqa: E402

FPS = 60.0
F = tc.load_field()
# a band pixel (px, py) in a half maps to field (px / 50, py / 50) (+8.27 m on the left half)
H_RIGHT = np.diag([1 / 50, 1 / 50, 1.0])
H_LEFT = np.array([[1 / 50, 0, 8.27], [0, 1 / 50, 0], [0, 0, 1.0]])
CFG = {"halves": [{"name": "left", "x0": 0, "x1": 960, "H": H_LEFT, "field_x": [7.5, 16.6]},
                  {"name": "right", "x0": 960, "x1": 1920, "H": H_RIGHT, "field_x": [-0.1, 9.0]}]}


def box_at(x, y, half):
    """A 40 px box whose bottom centre maps to (x, y)."""
    if half == "left":
        px, py = (x - 8.27) * 50, y * 50
    else:
        px, py = x * 50 + 960, y * 50
    return [px - 20, py - 40, px + 20, py]


def main_track(x0, y0, vx, t0, t1, every=1):
    return [{"frame": f, "x_m": x0 + vx * (f / FPS - t0), "y_m": y0, "time_sec": f / FPS}
            for f in range(int(t0 * FPS), int(t1 * FPS), every)]


def test_band_points_use_the_right_half_and_drop_points_off_the_field():
    frames = [{"frame": 0, "dets": [
        {"cls": "red", "conf": 0.9, "box": box_at(12.0, 3.0, "left")},
        {"cls": "blue", "conf": 0.8, "box": box_at(2.0, 5.0, "right")},
        {"cls": "blue", "conf": 0.8, "box": box_at(2.0, 9.5, "right")},     # past the far wall
    ]}]
    pts = sv.band_points(frames, CFG, F)
    assert len(pts) == 2
    assert abs(pts[0]["x"] - 12.0) < 1e-6 and pts[0]["half"] == "left"
    assert abs(pts[1]["y"] - 5.0) < 1e-6 and pts[1]["alliance"] == "blue"


def test_a_hidden_robot_gets_the_tracklet_the_main_view_cannot_explain():
    alliance = {"9427": "red", "9519": "red", "8151": "red"}
    teams = {"9427": main_track(10.0, 2.0, 0.5, 0, 20),       # seen by the main view
             "9519": main_track(14.0, 6.0, 0.0, 0, 20)}       # parked, seen
    frames = []
    for f in range(0, int(20 * FPS), 6):
        t = f / FPS
        dets = [{"cls": "red", "conf": 0.9, "box": box_at(10.0 + 0.5 * t, 2.0, "left")},   # 9427 again
                {"cls": "red", "conf": 0.9, "box": box_at(13.0, 3.5 + 0.05 * t, "left")}]  # 8151, behind the referee
        frames.append({"frame": f, "dets": dets})
    recs, rep = sv.merge_records(frames, CFG, teams, alliance, FPS, F)
    assert rep["per_team"] == {"8151": len(recs)} and len(recs) > 190
    assert all(abs(r["x_m"] - 13.0) < 1e-3 for r in recs)


def test_tracklets_split_on_a_gap_and_short_ones_are_dropped():
    pts = [{"frame": f, "alliance": "blue", "x": 2 + f / FPS, "y": 4.0, "conf": 0.9, "box": None}
           for f in list(range(0, 180, 6)) + list(range(300, 420, 6))]
    pts += [{"frame": 600, "alliance": "blue", "x": 5.0, "y": 1.0, "conf": 0.9, "box": None}]
    tr = sv.tracklets(pts, FPS)
    assert [len(t) for t in tr] == [30, 20]


def test_a_tracklet_out_of_reach_or_during_main_coverage_is_not_assigned():
    alliance = {"9079": "blue", "11300": "blue"}
    teams = {"9079": main_track(1.0, 1.0, 0.0, 0, 10) + main_track(1.0, 1.0, 0.0, 10.5, 30),  # gap 10-10.5 only
             "11300": main_track(3.0, 7.0, 0.0, 0, 30)}                                       # always seen
    tr = [[{"frame": f, "alliance": "blue", "x": 7.0, "y": 4.0, "conf": 0.9, "box": None}
           for f in range(int(12 * FPS), int(16 * FPS), 6)]]
    assert sv.assign(tr, teams, alliance, FPS) == []


def test_clean_records_prefers_the_main_view_and_fills_gaps_with_view2():
    raw = [{"frame": f, "master_id": "red_1", "track_id": 7, "provisional_team": "9427",
            "x_m": 10.0, "y_m": 2.0, "width_m": 0.8}
           for f in range(0, 600) if not 200 <= f < 400]
    v2 = [{"frame": f, "master_id": "red_v2", "track_id": None, "provisional_team": "9427",
           "source": "view2", "x_m": 10.3, "y_m": 2.0} for f in range(0, 600, 6)]
    teams, quality, _ = tc.clean_records(raw + v2, [{"track_id": 7, "team": "9427"}], FPS,
                                         rosters={"red": ["9427"], "blue": []})
    recs = teams["9427"]
    by_id = {r["frame"]: r["id"] for r in recs}
    assert by_id[0] == "ocr" and by_id[204] == "view2" and by_id[402] == "ocr"
    assert 0 < quality["9427"]["view2_pct"] < 10
