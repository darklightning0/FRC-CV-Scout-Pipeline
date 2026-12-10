"""Detect robots in the broadcast's bottom band (the second camera view).

  python scripts/band_dets.py VIDEO.mp4 band_dets.json [--every 6] [--y0 702] [--y1 1080]

Writes [{frame, t, dets: [{cls, conf, box}]}] with boxes in band pixels,
the input of scripts/calibrate_view2.py.
"""
import argparse
import json
from pathlib import Path

import cv2
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[1]

ap = argparse.ArgumentParser()
ap.add_argument("video")
ap.add_argument("out")
ap.add_argument("--every", type=int, default=6, help="frames between detections")
ap.add_argument("--y0", type=int, default=702)
ap.add_argument("--y1", type=int, default=1080)
a = ap.parse_args()

cap = cv2.VideoCapture(a.video)
fps = cap.get(cv2.CAP_PROP_FPS) or 60.0
model = YOLO(str(ROOT / "models" / "best_8.pt"))
out, i = [], 0
while cap.grab():
    if i % a.every == 0:
        ok, f = cap.retrieve()
        if not ok:
            break
        band = f[a.y0:a.y1]
        r = model.predict(band, imgsz=band.shape[1], conf=0.25, verbose=False)[0]
        out.append({"frame": i, "t": round(i / fps, 3), "dets": [
            {"cls": model.names[int(b.cls)].lower(), "conf": round(float(b.conf), 3),
             "box": [round(float(v), 1) for v in b.xyxy[0]]} for b in r.boxes]})
    i += 1
Path(a.out).write_text(json.dumps(out))
print(f"{len(out)} frames -> {a.out}")
