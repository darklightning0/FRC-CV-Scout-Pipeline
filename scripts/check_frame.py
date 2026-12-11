"""Which side of the field is the broadcast camera on? Checked from the AprilTags it sees.

Hub tags face +y or -y (field file, WPILib frame). A camera sees a tag only from
the side it faces, so the tags a video shows say which guardrail is near the
camera. The calibration agrees if it maps the bottom of the picture to that side.

  python scripts/check_frame.py VIDEO.mp4 --event youtube [--crop 0.65]
"""
import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from homography import HomographyEngine  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--event", required=True)
    ap.add_argument("--crop", type=float, default=0.65, help="share of the frame height the main view uses")
    ap.add_argument("--field", default="2026-welded")
    a = ap.parse_args()
    field = json.loads((ROOT / "config" / "fields" / f"{a.field}.json").read_text())
    tags = {t["id"]: t for t in field["tags"]}
    det = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11),
                                  cv2.aruco.DetectorParameters())
    cap = cv2.VideoCapture(a.video)
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    seen = {}
    for k in range(1, 13):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * k / 13))
        ok, f = cap.read()
        if not ok:
            continue
        m = f[: int(f.shape[0] * a.crop)]
        g = cv2.cvtColor(cv2.resize(m, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2GRAY)
        _, ids, _ = det.detectMarkers(g)
        for i in ([] if ids is None else ids.ravel()):
            seen[int(i)] = seen.get(int(i), 0) + 1
    votes = {"high": 0, "low": 0}
    for i, c in sorted(seen.items()):
        t = tags.get(i)
        if not t:
            continue
        fy = math.sin(t["yaw"])
        if abs(fy) > 0.7:                      # faces +y or -y
            side = "high" if fy > 0 else "low"
            votes[side] += c
            print(f"tag {i} at ({t['x']:.2f}, {t['y']:.2f}) faces {'+' if fy > 0 else '-'}y, seen {c}x: camera on the {side}-y side")
    if not any(votes.values()):
        sys.exit("No hub tag facing +y or -y was found; cannot tell.")
    camera = max(votes, key=votes.get)
    eng = HomographyEngine(event_key=a.event)
    if not eng.is_calibrated():
        print(f"The camera is on the {camera}-y side (no calibration for '{a.event}' to compare).")
        return
    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
    ok, f = cap.read()
    h, w = int(f.shape[0] * a.crop), f.shape[1]
    _, y_bottom = eng.pixel_to_field(w / 2, h - 5)
    near = "high" if y_bottom > field["h"] / 2 else "low"
    verdict = "AGREES" if near == camera else "DISAGREES (the calibration is mirrored in y)"
    print(f"The camera is on the {camera}-y side; the '{a.event}' calibration puts the picture's bottom at y = {y_bottom:.2f}: {verdict}")


if __name__ == "__main__":
    main()
