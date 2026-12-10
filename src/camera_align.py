"""
camera_align.py — does this video's camera match the calibration's?

A homography is clicked once per event, but a broadcast camera can be
re-aimed between matches, and all YouTube videos share the "youtube"
calibration whatever the venue (review 2026-12-10). Each calibration
therefore keeps a reference image (config/homography_<event>_ref.jpg). A new
video is aligned to it with ORB features on the static scene (the arena, the
field structures; robots and FUEL fall out as RANSAC outliers):

  same       the camera has not moved: use the calibration as it is
  moved      the same scene seen slightly differently: correct the
             calibration with the measured pixel homography
  different  not the same scene (another venue or camera): positions would be
             wrong; calibrate this video

Pure OpenCV, tested in tests/test_camera_align.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

# The part of a FIRST 2026 broadcast frame that shows the arena: below the
# scoreboard overlay, above the second camera's split screen.
ROWS = (0.18, 0.65)
PREP_WIDTH = 960
MIN_INLIERS = 60
MIN_INLIER_RATIO = 0.25
SAME_SHIFT_PX = 4.0        # mean corner movement (full-resolution pixels)
MAX_SHIFT_PX = 40.0        # beyond this the view is too different to correct with one
                           # plane: the matches mix floor and tall field elements (a
                           # Haliç video against the Yeditepe reference gave 52-71 px
                           # and a visibly wrong far edge; Yeditepe and Bosphorus,
                           # the same arena, 2-20 px and an exact fit)


@dataclass
class Alignment:
    verdict: str                  # same | moved | different
    A: Optional[np.ndarray]       # full-res pixel homography: new frame -> reference
    inliers: int
    inlier_ratio: float
    shift_px: float

    def to_json(self) -> dict:
        return {"verdict": self.verdict, "inliers": self.inliers,
                "inlier_ratio": round(self.inlier_ratio, 3), "shift_px": round(self.shift_px, 1)}


def _prep(frame: np.ndarray):
    """Grayscale arena band, resized; returns (image, T) with T: full-res px -> prep px."""
    h, w = frame.shape[:2]
    y0, y1 = int(h * ROWS[0]), int(h * ROWS[1])
    band = frame[y0:y1]
    if band.ndim == 3:
        band = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
    s = PREP_WIDTH / w
    img = cv2.resize(band, (PREP_WIDTH, int(round((y1 - y0) * s))), interpolation=cv2.INTER_AREA)
    T = np.array([[s, 0, 0], [0, s, -s * y0], [0, 0, 1.0]])
    return img, T


def reference_image(frame: np.ndarray) -> np.ndarray:
    """What to save next to a calibration (full-res frame size is kept in the band math)."""
    return frame.copy()


def align(ref_frame: np.ndarray, frame: np.ndarray) -> Alignment:
    """Measure how `frame` maps onto `ref_frame` (both full-resolution BGR or gray)."""
    if ref_frame.shape[:2] != frame.shape[:2]:
        frame = cv2.resize(frame, (ref_frame.shape[1], ref_frame.shape[0]))
    a, Ta = _prep(ref_frame)
    b, Tb = _prep(frame)
    orb = cv2.ORB_create(nfeatures=4000)
    ka, da = orb.detectAndCompute(a, None)
    kb, db = orb.detectAndCompute(b, None)
    if da is None or db is None or len(ka) < 20 or len(kb) < 20:
        return Alignment("different", None, 0, 0.0, float("inf"))
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(db, da, k=2)
    good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < 12:
        return Alignment("different", None, len(good), 0.0, float("inf"))
    src = np.float32([kb[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([ka[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    Ap, mask = cv2.findHomography(src, dst, cv2.RANSAC, 3.0)
    if Ap is None:
        return Alignment("different", None, 0, 0.0, float("inf"))
    inl = int(mask.sum())
    ratio = inl / len(good)
    A = np.linalg.inv(Ta) @ Ap @ Tb                      # full-res new -> full-res ref
    A /= A[2, 2]
    h, w = frame.shape[:2]
    corners = np.float32([[0, h * ROWS[0]], [w, h * ROWS[0]], [w, h * ROWS[1]], [0, h * ROWS[1]]])
    moved = cv2.perspectiveTransform(corners.reshape(-1, 1, 2), A).reshape(-1, 2)
    shift = float(np.mean(np.hypot(*(moved - corners).T)))
    if inl < MIN_INLIERS or ratio < MIN_INLIER_RATIO or shift > MAX_SHIFT_PX:
        return Alignment("different", A, inl, ratio, shift)
    if shift < SAME_SHIFT_PX:
        return Alignment("same", A, inl, ratio, shift)
    return Alignment("moved", A, inl, ratio, shift)


def best_of(ref_frame: np.ndarray, frames: list[np.ndarray]) -> Alignment:
    """Align several frames of one video and keep the most supported result."""
    results = [align(ref_frame, f) for f in frames]
    return max(results, key=lambda r: (r.verdict != "different", r.inliers))
