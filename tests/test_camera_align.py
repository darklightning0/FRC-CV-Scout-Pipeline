import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import camera_align as ca  # noqa: E402


def scene(seed=0, w=1920, h=1080):
    """A textured arena stand-in: random rectangles and lines."""
    rnd = np.random.default_rng(seed)
    img = np.full((h, w, 3), 40, np.uint8)
    for _ in range(900):
        x, y = int(rnd.integers(0, w)), int(rnd.integers(0, h))
        c = tuple(int(v) for v in rnd.integers(0, 255, 3))
        if rnd.random() < 0.5:
            cv2.rectangle(img, (x, y), (x + int(rnd.integers(5, 60)), y + int(rnd.integers(5, 40))), c, -1)
        else:
            cv2.line(img, (x, y), (x + int(rnd.integers(-80, 80)), y + int(rnd.integers(-80, 80))), c, 2)
    return img


def warp(img, dx=0.0, dy=0.0, rot_deg=0.0, scale=1.0):
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), rot_deg, scale)
    M[:, 2] += (dx, dy)
    return cv2.warpAffine(img, M, (w, h)), np.vstack([M, [0, 0, 1]])


def test_same_camera():
    ref = scene()
    r = ca.align(ref, ref.copy())
    assert r.verdict == "same" and r.shift_px < 1


def test_a_moved_camera_is_measured_and_corrected():
    ref = scene()
    new, M = warp(ref, dx=14, dy=-9, rot_deg=0.6)       # ref -> new
    r = ca.align(ref, new)
    assert r.verdict == "moved"
    # A maps new -> ref: it must undo M at points inside the arena band
    pts = np.float32([[400, 300], [1500, 400], [960, 600]]).reshape(-1, 1, 2)
    moved = cv2.perspectiveTransform(pts, M)
    back = cv2.perspectiveTransform(moved, r.A)
    assert np.abs(back - pts).max() < 1.5


def test_another_scene_is_different():
    r = ca.align(scene(0), scene(1))
    assert r.verdict == "different"


def test_a_big_change_is_different_even_if_it_matches():
    ref = scene()
    new, _ = warp(ref, dx=70, dy=30)
    assert ca.align(ref, new).verdict == "different"


def test_smaller_video_is_scaled_to_the_reference():
    ref = scene()
    small = cv2.resize(ref, (640, 360))
    assert ca.align(ref, small).verdict == "same"
