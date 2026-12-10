"""Calibrate the second camera view (the broadcast's bottom band) from data.

The band boxes of one match (--band-dets, from the bottom band of the video)
and the main view's clean telemetry of the same match (--telemetry) are all
it needs: second_view.fit_from_pairs finds each half's homography with RANSAC
over every same-frame, same-alliance pair, then second_view.refine polishes it.
Writes config/homography_<event>_view2.json and, with --overlay FRAME.png, an
image of the field drawn through both halves (check it).

  python scripts/calibrate_view2.py --event youtube \
      --band-dets band_dets.json --telemetry outputs/<run>/telemetry_<key>.json
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import second_view as sv  # noqa: E402
import telemetry_clean as tc  # noqa: E402


def draw(img, cfg, field, path):
    out = img.copy()
    y0 = cfg["band_y0"]
    for h in cfg["halves"]:
        Hi = np.linalg.inv(h["H"])

        def p(x, y):
            q = Hi @ np.array([x, y, 1.0])
            return (int(q[0] / q[2] + h["x0"]), int(q[1] / q[2] + y0)) if q[2] > 0 else None
        lo, hi = h["field_x"]
        lines = [((max(lo, 0), 0), (min(hi, field.w), 0)), ((max(lo, 0), field.h), (min(hi, field.w), field.h))]
        lines += [((x, 0), (x, field.h)) for x in np.arange(np.ceil(max(lo, 0)), min(hi, field.w) + 0.01, 1.0)]
        for a, b in lines:
            pa, pb = p(*a), p(*b)
            if pa and pb:
                cv2.line(out, pa, pb, (0, 255, 255), 1)
        for e in json.loads((tc.FIELDS_DIR / f"{field.id}.json").read_text())["elements"]:
            if e["x1"] < lo or e["x0"] > hi:
                continue
            c = [p(e["x0"], e["y0"]), p(e["x1"], e["y0"]), p(e["x1"], e["y1"]), p(e["x0"], e["y1"])]
            if all(c):
                cv2.polylines(out, [np.array(c)], True, (0, 255, 0), 1)
    cv2.imwrite(str(path), out[y0:cfg["band_y1"]])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", required=True)
    ap.add_argument("--band-dets", required=True)
    ap.add_argument("--telemetry", required=True)
    ap.add_argument("--band-y0", type=int, default=702, help="band top in a 1080p frame")
    ap.add_argument("--band-y1", type=int, default=1080)
    ap.add_argument("--overlay", default=None, help="a full frame to draw the result on")
    a = ap.parse_args()
    tel = json.loads(Path(a.telemetry).read_text())
    field = tc.load_field(tel.get("field_id", tc.DEFAULT_FIELD_ID))
    halves = [
        {"name": "left", "x0": 0, "x1": 960, "field_x": [6.5, field.w + 0.3]},
        {"name": "right", "x0": 960, "x1": 1920, "field_x": [-0.3, field.w - 6.5]},
    ]
    frames = json.loads(Path(a.band_dets).read_text())
    alliance_of = {str(t): "red" for t in tel["red_teams"]}
    alliance_of.update({str(t): "blue" for t in tel["blue_teams"]})
    report = {}
    for h in halves:
        H, fit = sv.fit_from_pairs(h, frames, tel["teams"], alliance_of, tel["fps"])
        if H is None:
            sys.exit(f"{h['name']}: too few pairs ({fit})")
        h["H"], ref = sv.refine(H, h, frames, tel["teams"], alliance_of, tel["fps"])
        report[h["name"]] = {"ransac": fit, "refine": ref}
        print(h["name"], json.dumps(report[h["name"]]))
    cfg = {"band_y0": a.band_y0, "band_y1": a.band_y1, "halves": halves, "calibration": report,
           "calibrated_on": tel.get("match_key")}
    out = ROOT / "config" / f"homography_{a.event}_view2.json"
    sv.save_view2(out, cfg)
    print("wrote", out)
    if a.overlay:
        draw(cv2.imread(a.overlay), cfg, field, Path(a.overlay).with_name("view2_overlay.jpg"))


if __name__ == "__main__":
    main()
