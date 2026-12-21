"""scout_site: each robot's FUEL per period is its share of the video's credits, scaled to the field's exact count (2026-12-21)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import scout_site as S  # noqa: E402

FIELD = {"w": 16.541, "h": 8.069}


def _match(events):
    frames = []
    for k in range(1640):
        t = k / 10
        # blue's hub on in shifts 2 and 4 (red won AUTO), always outside the shifts
        sh = next((j for j in range(2, 6) if S.PERIOD_START[j] <= t < (S.PERIOD_START[j + 1] if j < 6 else 999)), None)
        on = sh is None or sh in (3, 5)
        frames.append({"t": t, "p": "x", "a": [on, not on], "f": [0, 0], "r": [[2.0, 4.0, 0, 0], [3.0, 2.0, 0, 0]]})
    return {"match_key": "test_qm1", "dt": 0.1, "frames": frames, "events": events, "result": {},
            "teams": [{"team": "1", "alliance": "blue"}, {"team": "2", "alliance": "blue"}]}


def test_periods_sum_to_the_field_and_keep_the_split():
    ev = [{"t": 5.0, "kind": "fuel", "alliance": "blue", "delta": 4, "credit": {"1": 3.0, "2": 1.0}},      # AUTO: 3 to 1
          {"t": 60.0, "kind": "fuel", "alliance": "blue", "delta": 2, "credit": {"2": 2.0}},              # shift 2: all robot 2
          {"t": 84.0, "kind": "fuel", "alliance": "blue", "delta": 1, "credit": {"1": 1.0}}]              # shift 3, hub off: shift 2 (nearer)
    fm = {"blue": {"teams": ["1", "2"], "fuel_by_period": [8, 0, 0, 6, 0, 0, 0], "tower_auto": ["None"] * 2, "tower_end": ["None", "Level1"]},
          "red": {"teams": [], "fuel_by_period": [0] * 7, "tower_auto": [], "tower_end": []}}
    mv = S.match_view(_match(ev), FIELD, None, fm)
    r1, r2 = mv["robots"]
    assert [a + b for a, b in zip(r1["periods"], r2["periods"])] == [8, 0, 0, 6, 0, 0, 0]
    assert r1["periods"][0] == 6 and r2["periods"][0] == 2          # the video's 3:1 split of the field's 8
    assert r1["periods"][3] == 2 and r2["periods"][3] == 4          # the hub-off rise went to shift 2: 1:2 of the field's 6
    assert r1["fuel"] == 8 and r2["fuel"] == 6
    assert r2["tower_end"] == "Level1"


def test_without_the_field_the_video_counts_stay():
    ev = [{"t": 5.0, "kind": "fuel", "alliance": "blue", "delta": 2, "credit": {"1": 2.0}}]
    mv = S.match_view(_match(ev), FIELD, None, None)
    assert mv["robots"][0]["periods"][0] == 2 and mv["robots"][0]["fuel"] == 2
