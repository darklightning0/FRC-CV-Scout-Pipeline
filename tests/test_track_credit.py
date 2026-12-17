"""track_credit: a ball traced back to the robot it came from."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import track_credit as T  # noqa: E402


class FlatCam:
    """A camera that puts field (x, y, z) at pixel (100 x, 500 - 50 y - 100 z)."""
    def project(self, X):
        X = np.atleast_2d(X)
        return np.c_[100 * X[:, 0], 500 - 50 * X[:, 1] - 100 * X[:, 2]]


def path(x, y):
    t = np.arange(0.0, 10.0, 0.1)
    return (t, np.full_like(t, x), np.full_like(t, y))


def test_ball_goes_to_the_robot_its_line_comes_from():
    cam = FlatCam()
    paths = {"A": path(2.0, 2.0), "B": path(8.0, 2.0)}
    # a ball moving right at 300 px/s that reaches u = 500 at t = 5: back 1 s it was at u = 200, robot A (x 2 m -> u 200)
    track = [[5.0 + i / 30, 500 + 10 * i, 300 + 5 * i] for i in range(4)]
    share, d = T.credit({"track": track}, cam, paths, ["A", "B"])
    assert share == {"A": 1.0} and d < 15


def test_no_robot_close_leaves_the_ball_unknown():
    cam = FlatCam()
    paths = {"B": path(8.0, 2.0)}
    track = [[5.0 + i / 30, 500 + 10 * i, 300] for i in range(4)]
    share, _ = T.credit({"track": track}, cam, paths, ["B"])
    assert share == {}


def test_a_lost_robot_is_not_used():
    t = np.array([0.0, 1.0])
    assert T.screen_at(FlatCam(), (t, np.array([1.0, 1.0]), np.array([1.0, 1.0])), 0.5) is None   # samples 1 s apart: lost


def test_two_still_robots_in_one_column_share_the_ball():
    cam = FlatCam()
    # both at x 2 m (u 200), one nearer the camera: the line across the screen cannot tell them apart
    paths = {"A": path(2.0, 1.0), "B": path(2.0, 6.0)}
    track = [[5.0 + i / 30, 500 + 10 * i, 300 + 5 * i] for i in range(4)]
    share, _ = T.credit({"track": track}, cam, paths, ["A", "B"])
    assert share == {"A": 0.5, "B": 0.5}


def test_a_robot_behind_its_own_hub_cannot_have_scored():
    import numpy as np
    import camera3d as C3
    hubs = T.hub_x(C3.field())
    assert 11 < hubs["red"] < 13 and 3.5 < hubs["blue"] < 5.5
    at = lambda x: (np.array([0.0, 10.0]), np.array([x, x]), np.array([4.0, 4.0]))
    assert T.own_side(at(14.0), "red", hubs, 5.0)                   # red's own zone
    assert T.own_side(at(hubs["red"] - 0.3), "red", hubs, 5.0)      # at the hub, within the margin
    assert not T.own_side(at(9.0), "red", hubs, 5.0)                # the neutral zone: the net stops it
    assert T.own_side(at(2.0), "blue", hubs, 5.0) and not T.own_side(at(7.0), "blue", hubs, 5.0)
    assert T.own_side(at(9.0), "red", hubs, 30.0)                   # no sample near then: not ruled out


def test_a_robot_with_no_ball_of_its_own_leaves_a_tie():
    one = lambda team: {"share": {team: 1.0}, "team": team}
    tie = lambda: {"share": {"A": 0.5, "B": 0.5}, "team": "A"}
    credited = [one("A"), tie()]
    T.drop_never_alone(credited)
    assert credited[1]["share"] == {"A": 1.0}                        # B never scored alone: a robot that does not shoot
    credited = [one("A"), one("B"), tie()]
    T.drop_never_alone(credited)
    assert credited[2]["share"] == {"A": 0.5, "B": 0.5}              # both shoot: still shared
    credited = [tie()]
    T.drop_never_alone(credited)
    assert credited[0]["share"] == {"A": 0.5, "B": 0.5}              # neither: nothing to go by
