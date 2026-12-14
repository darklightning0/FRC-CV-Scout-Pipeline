"""Compares FUEL detectors on balls moving above the field (Ordinate2D changelog 2026-12-13 (13)-(15)).

For a 1080p60 match: the moments with the most moving yellow above the carpet's far edge (motion finder of fuel_air_1080, which also
gives the "truth" points), then for each detector the share of those points it boxes, and its boxes above the field that are NOT near
a moving point (in the stands: yellow shirts, signs; some are balls the motion finder missed, so this is an upper bound on mistakes).
    PYTHONPATH=scripts python scripts/fuel_compare.py VIDEO --out picture.jpg
"""
import argparse, cv2, numpy as np
from pathlib import Path
from ultralytics import YOLO
from fuel_air_1080 import moving, HALF, TOP

DET = {"new 1080p": ("models/fuel_air_1080.pt", None, 0.15), "first (360p)": ("outputs/fuel_train/fuel1/weights/best.pt", 1280, 0.25),
       "Parallax": ("../parallax/models/fuel_yolo26s.pt", None, 0.25)}   # path, frame width it saw (None: as is), threshold (0.15 measured best for the new one)
if Path("models/fuel_air_1080b.pt").exists():        # trained on overnight (scripts/train_fuel_1080_more.sh)
    DET["1080p trained longer"] = ("models/fuel_air_1080b.pt", None, 0.15)


def boxes(m, f, width, conf=0.25):
    if width:   # the first detector saw 1280-wide frames
        k = f.shape[1] / width
        r = m.predict(cv2.resize(f, (width, int(f.shape[0] / k))), imgsz=1280, conf=conf, device="cpu", verbose=False)[0]
        return [[z * k for z in b] for b in r.boxes.xyxy.tolist()]
    return m.predict(f, imgsz=1920 if "1080" in m.ckpt_path else 1280, conf=conf, device="cpu", verbose=False)[0].boxes.xyxy.tolist()


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("video"); ap.add_argument("--moments", type=int, default=12)
    ap.add_argument("--field_top", type=int, default=380, help="the carpet's far edge in the picture (Bosphorus 380, Haliç 270)"); ap.add_argument("--out", default=""); a = ap.parse_args()
    c = cv2.VideoCapture(a.video); N = int(c.get(7)); cands = []
    for k in range(int(N * 0.12), int(N * 0.97), 30):
        c.set(1, k - HALF); fr = [c.read()[1] for _ in range(2 * HALF + 1)]
        if any(f is None for f in fr): break
        pts = [p for p in moving(fr, HALF, HALF) if TOP < p[1] < a.field_top and 250 < p[0] < 1670]
        if pts: cands.append((len(pts), k, pts, fr[HALF]))
    cands.sort(key=lambda z: -z[0]); top = cands[:a.moments]
    models = {n: (YOLO(p), w, cf) for n, (p, w, cf) in DET.items()}
    near = lambda p, b, g=10: b[0] - g <= p[0] <= b[2] + g and b[1] - g <= p[1] <= b[3] + g
    res = {n: [0, 0] for n in DET}; tot = 0; pics = []
    for i, (_, k, pts, f) in enumerate(top):
        tot += len(pts); g = f.copy()
        for n, (m, w, cf) in models.items():
            bs = boxes(m, f, w, cf)
            res[n][0] += sum(any(near(p, b) for b in bs) for p in pts)
            res[n][1] += sum(1 for b in bs if TOP < (b[1] + b[3]) / 2 < a.field_top and not any(near(p, b, 25) for p in pts))
            if i < 3:
                col, pad = {"new 1080p": ((0, 200, 255), 2), "first (360p)": ((0, 220, 0), 7), "Parallax": ((255, 0, 255), 12), "1080p trained longer": ((255, 255, 0), 17)}[n]
                for b in bs:
                    x0, y0, x1, y1 = map(int, b); cv2.rectangle(g, (x0 - pad, y0 - pad), (x1 + pad, y1 + pad), col, 2)
        if i < 3:
            for p in pts: cv2.drawMarker(g, (int(p[0]), int(p[1])), (255, 255, 255), cv2.MARKER_CROSS, 30, 1)
            pics.append(cv2.resize(g[120:600, 200:1720], (1140, 360)))
    print(f"{a.video.split('/')[-1]}: {tot} moving balls above the field in {len(top)} moments")
    for n, (hit, extra) in res.items():
        print(f"  {n:13s} boxed {hit:3d}/{tot} ({100 * hit / max(1, tot):.0f}%), other boxes above the field: {extra}")
    if a.out and pics: cv2.imwrite(a.out, np.vstack(pics))


if __name__ == "__main__":
    main()
