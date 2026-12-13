"""camera3d: the broadcast camera in 3D from tags and the floor homography."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import camera3d as C  # noqa: E402

FLD = C.field()
TRUE = np.r_[2300.0, 1000.0, 60.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]


def true_camera():
    """A camera 7.4 m up, 19 m behind the far guardrail (y = 27.5), looking at the middle of the field: like the Bosphorus broadcast."""
    import cv2
    C_ = np.array([8.3, 27.5, 7.4])
    target = np.array([8.27, 4.0, 0.0])
    z = target - C_; z /= np.linalg.norm(z)
    x = np.cross(z, [0, 0, 1.0]); x /= np.linalg.norm(x)     # image right
    y = np.cross(z, x)                                          # image down
    R = np.array([x, y, z])
    p = TRUE.copy()
    p[3:6] = cv2.Rodrigues(R)[0].ravel()
    p[6:9] = -R @ C_
    return p


def homography_of(p):
    """The pixel -> floor homography the camera p gives (as a clicked one would be)."""
    X = np.array([(x, y, 0.0) for x in (0.0, 16.54) for y in (0.0, 8.07)])
    uv = C.project(p, X)
    import cv2
    H, _ = cv2.findHomography(uv.astype(np.float32), X[:, :2].astype(np.float32))
    return H


def test_tag_corners_are_a_square_facing_its_yaw():
    t = {"x": 1.0, "y": 2.0, "z": 1.0, "yaw": 0.0}
    c = C.tag_corners(t)
    assert np.allclose(c[:, 0], 1.0)                              # in the plane x = 1, facing +x
    assert np.isclose(np.linalg.norm(c[0] - c[1]), C.TAG_SIZE) and np.isclose(np.linalg.norm(c[1] - c[2]), C.TAG_SIZE)
    assert c[0, 2] > c[3, 2] and c[1, 1] > c[0, 1]                # top-left above bottom-left; right is +y seen from in front


def test_the_fit_finds_the_lens_and_the_camera_from_the_floor_and_four_hub_tags():
    p = true_camera()
    H = homography_of(p)
    tags = {t["id"]: t for t in FLD["tags"]}
    hits = {}
    rng = np.random.default_rng(0)
    for k in (2, 11, 21, 24):
        uv = C.project(p, C.tag_corners(tags[k]))
        hits[str(k)] = [(f, (uv + rng.normal(0, 0.3, uv.shape)).tolist()) for f in range(5)]
    obs = C.tag_observations(hits, FLD)
    Xf, uvf = C.floor_points(H, FLD)
    got = C.fit(obs, Xf, uvf)
    cam = C.Camera({"K": [[got[0], 0, got[1]], [0, got[0], got[2]], [0, 0, 1]], "rvec": got[3:6], "tvec": got[6:9]})
    assert abs(got[0] - TRUE[0]) / TRUE[0] < 0.05                 # the lens within 5 %
    assert np.linalg.norm(cam.C - [8.3, 27.5, 7.4]) < 1.0         # the camera within a metre
    # a ray through the pixel of a point 1 m up comes back to it
    X = np.array([[5.0, 3.0, 1.0]])
    u, v = C.project(p, X)[0]
    assert np.linalg.norm(cam.on_plane(u, v, 1.0) - X[0]) < 0.1


def test_a_flight_seen_in_the_image_is_traced_back_to_its_launch_point_in_3d():
    import air_balls as AB
    p = true_camera()
    cam = C.Camera({"K": [[p[0], 0, p[1]], [0, p[0], p[2]], [0, 0, 1]], "rvec": p[3:6], "tvec": p[6:9]})
    launch = np.array([9.5, 2.0, 0.7])
    hub = np.array([11.915, 4.034])                                  # the red hub's middle
    d = hub - launch[:2]
    v0 = np.r_[d / np.linalg.norm(d) * 5.3, 6.2]                     # a lob of about 8 m/s
    ts = np.arange(0.05, 0.6, 1 / 60)                                 # seen from 50 ms after launch, 33 frames
    X = AB.simulate(launch, v0, np.r_[0.0, ts])[1:]
    uv = cam.project(X) + np.random.default_rng(1).normal(0, 0.5, (len(ts), 2))
    out = AB.describe(cam, FLD, ts, uv)
    assert out["rms_px"] < 1.5
    assert np.linalg.norm(np.array(out["launch"][:2]) - launch[:2]) < 0.35, out
    lands = AB.forward_to(launch, v0, AB.HUB_TOP)[0]
    assert out["kind"] == ("shot" if AB.in_hub(FLD, *lands[:2]) else "pass")
