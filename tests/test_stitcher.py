import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stitcher import FieldStitcher  # noqa: E402

DT = 1 / 60


def run(st, frames, alliance="red", slot_team=None):
    """frames: list of [det dicts]; returns per frame {mid: det index}."""
    out = []
    for k, dets in enumerate(frames):
        a = st.step(alliance, k * DT, dets, slot_team)
        out.append({mid: i for i, mid in a})
    return out


def test_two_robots_crossing_keep_their_slots_without_track_ids():
    st = FieldStitcher()
    frames = []
    for k in range(240):          # 4 s, A drives +x, B drives -x, both on y = 4 / 4.3
        t = k * DT
        frames.append([{"xy": (6 + 1.5 * t, 4.0)}, {"xy": (12 - 1.5 * t, 4.3)}])
    res = run(st, frames)
    a0 = [m for m, i in res[0].items() if i == 0][0]
    assert all(r[a0] == 0 for r in res)        # A stays in its slot through the crossing


def test_a_hidden_robot_is_found_where_it_was_going():
    st = FieldStitcher()
    frames = []
    for k in range(300):
        t = k * DT
        x = 4 + 2.0 * t
        dets = [{"xy": (14.0, 1.0)}]           # another robot parked far away
        if not (60 <= k < 120):                # hidden 1 s behind a referee
            dets.append({"xy": (x, 2.0)})
        frames.append(dets)
    res = run(st, frames)
    mid = [m for m, i in res[10].items() if i == 1][0]
    # after the gap the same slot picks it up 2 m further on
    assert res[125].get(mid) == 1
    s = st.slot(mid)
    assert np.hypot(*(s.pos - np.array([4 + 2.0 * 299 * DT, 2.0]))) < 0.3
    assert abs(s.vel[0] - 2.0) < 0.3


def test_a_far_false_box_cannot_steal_a_live_slot():
    st = FieldStitcher()
    robots = [(3.0, 1.0), (8.0, 4.0), (12.0, 6.0)]
    frames = [[{"xy": p} for p in robots] for _ in range(60)]
    res = run(st, frames)
    owner = {res[-1][m]: m for m in res[-1]}
    # robot 2 hidden; a static false box appears 6 m from anything
    st2_frames = [[{"xy": robots[0]}, {"xy": robots[1]}, {"xy": (15.5, 1.0)}] for _ in range(30)]
    for k, dets in enumerate(st2_frames):
        a = dict((mid, i) for i, mid in st.step("red", (60 + k) * DT, dets))
        assert a.get(owner[2]) is None             # the lost slot stays free (for < 2 s)
        assert 2 not in a.values()                 # the false box is not assigned


def test_an_ocr_team_reclaims_its_slot_from_far_away():
    st = FieldStitcher()
    run(st, [[{"xy": (3.0, 1.0), "track_id": 1, "team": "9519"}] for _ in range(30)],
        slot_team=None)
    mid = [s.mid for s in st.slots["red"] if s.pos is not None][0]
    # an ID switch puts it 5 m away 0.2 s later; the OCR name still wins
    a = st.step("red", 42 * DT, [{"xy": (8.0, 1.0), "track_id": 7, "team": "9519"}], {mid: "9519"})
    assert a == [(0, mid)]


def test_open_slots_fill_and_alliances_are_separate():
    st = FieldStitcher()
    a = st.step("red", 0.0, [{"xy": (13, 2)}, {"xy": (14, 6)}])
    b = st.step("blue", 0.0, [{"xy": (3, 2)}])
    assert {m for _, m in a} <= {"red_1", "red_2", "red_3"} and len(a) == 2
    assert b[0][1].startswith("blue")
