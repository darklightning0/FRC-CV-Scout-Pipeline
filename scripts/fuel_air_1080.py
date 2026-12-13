"""The FUEL detector's second training set, from the 1080p60 matches (2026-12-13; the first, scripts/fuel_dataset.py, used 360p).

What changed, after the first detector boxed a yellow shirt and the front rail, and Parallax's sim-trained detector missed the balls in
the air (Ordinate2D reports/changelog/2026-12-13.md (13)):
  1. balls in the air are labelled from motion: yellow in frame k that was not there 6 frames (0.1 s) before or after, of one ball's
     size and round, and still moving 3 frames before and after (a ball keeps moving; a shirt's sliver or a flicker does not).
  2. balls standing still are labelled only on the carpet: a lone round blob whose ring around it is grey (low colour, mid brightness).
     Yellow in the stands, on shirts and on signs is left unlabelled, so the detector learns it is not a ball.
  3. a few pasted, smeared balls (1-3 a frame) as before; whole videos held out for validation (by a stable hash of the name).
  4. frames with a ball in the air are all kept; frames without one up to a share, so the set leans to shots.

    python scripts/fuel_air_1080.py --out data/fuel_air_1080 [--videos 2 --sheet outputs/fuel_air_1080_check.jpg]
writes {images,labels}/{train,val} at 1920 x 1080 and fuel.yaml (one class, "fuel"); --sheet draws the first frames' labels to check.
"""
import argparse, random, zlib
from pathlib import Path

import cv2
import numpy as np

from fuel_dataset import balls, smear, LO, HI

HALF = 6           # frames either side for the motion test (0.1 s at 60 fps)
TOP = 175          # the score bar's band: its animations move yellow (arrows, icons), so no motion labels above it
A_MIN, A_MAX = 25, 2400   # a ball's area in pixels at 1080p (balls at the far side about 30, close to the camera about 2000)


def yellow(img):
    return cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), LO, HI)


def moving(fr, k, win):
    """Round, ball-sized yellow blobs in fr[k] that are not in fr[k-win] or fr[k+win]: [(x, y, w, h)]."""
    y = yellow(fr[k])
    gone = cv2.dilate(cv2.bitwise_or(yellow(fr[k - win]), yellow(fr[k + win])), np.ones((5, 5), np.uint8))
    m = cv2.bitwise_and(y, cv2.bitwise_not(gone))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        x, yy, w, h, a = st[i]
        if A_MIN <= a <= A_MAX and 0.45 < w / max(h, 1) < 2.2 and a >= 0.4 * w * h:
            out.append((x + w / 2, yy + h / 2, w, h))
    return out


def air(fr):
    """Balls moving in the middle frame that also move 3 frames before and after, within a ball's travel (<= 90 px in 3 frames)."""
    k = len(fr) // 2
    now = moving(fr, k, HALF)
    if not now:
        return []
    before, after = moving(fr, k - 3, HALF - 3), moving(fr, k + 3, HALF - 3)
    near = lambda p, qs: any(2 < np.hypot(p[0] - q[0], p[1] - q[1]) <= 90 for q in qs)
    return [p for p in now if p[1] > TOP and near(p, before) and near(p, after)]


def on_carpet(img, x, y, r):
    """The ring around a ball is the grey carpet (not the dark stands, skin or clothes)."""
    H, W = img.shape[:2]
    R = int(r * 2.2) + 3
    x0, y0, x1, y1 = max(0, int(x - R)), max(0, int(y - R)), min(W, int(x + R)), min(H, int(y + R))
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    d = np.hypot(xx - x, yy - y)
    ring = (d > r * 1.4) & (d <= R) & (cv2.inRange(hsv, LO, HI) == 0)
    if ring.sum() < 10:
        return False
    s, v = hsv[..., 1][ring], hsv[..., 2][ring]
    return np.median(s) < 45 and 95 < np.median(v) < 235


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/fuel_air_1080")
    ap.add_argument("--library", default="data/match_library_1080")
    ap.add_argument("--tries", type=int, default=40, help="moments looked at in each match")
    ap.add_argument("--quiet", type=int, default=8, help="frames kept per match without a ball in the air")
    ap.add_argument("--videos", type=int, default=0, help="only the first n videos (a check)")
    ap.add_argument("--sheet", default="")
    ap.add_argument("--seed", type=int, default=2)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    vids = sorted(Path(a.library).rglob("*.mp4"))
    if a.videos:
        vids = vids[:: max(1, len(vids) // a.videos)][: a.videos]
    out = Path(a.out)
    for sp in ("train", "val"):
        (out / "images" / sp).mkdir(parents=True, exist_ok=True)
        (out / "labels" / sp).mkdir(parents=True, exist_ok=True)
    bank, made, n_air, n_floor, n_paste, sheet = [], 0, 0, 0, 0, []
    for vi, v in enumerate(vids):
        sp = "val" if zlib.crc32(v.name.encode()) % 10 == 0 else "train"
        cap = cv2.VideoCapture(str(v))
        N = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if N < 600:
            continue
        quiet = 0
        for k in sorted(rng.sample(range(int(N * 0.08), int(N * 0.97)), a.tries)):
            cap.set(cv2.CAP_PROP_POS_FRAMES, k - HALF)
            fr = [cap.read()[1] for _ in range(2 * HALF + 1)]
            if any(f is None for f in fr):
                continue
            img = fr[HALF].copy()
            fly = air(fr)
            if not fly:
                if quiet >= a.quiet:
                    continue
                quiet += 1
            H, W = img.shape[:2]
            boxes = [(x, y, w + 4, h + 4) for x, y, w, h in fly]
            for x, y, r in balls(img):
                if any(np.hypot(x - b[0], y - b[1]) < 3 * r for b in boxes) or not on_carpet(img, x, y, r):
                    continue
                boxes.append((x, y, 2 * r + 3, 2 * r + 3))
                q = int(r * 1.6)
                if q >= 5 and q <= x < W - q and q <= y < H - q and len(bank) < 600:
                    bank.append(img[int(y - q):int(y + q), int(x - q):int(x + q)].copy())
                n_floor += 1
            n_air += len(fly)
            for _ in range(rng.randint(1, 3) if len(bank) > 30 else 0):   # a few pasted balls in flight, over the stands and structures
                c = bank[rng.randrange(len(bank))]
                s = rng.uniform(0.7, 1.4)
                c = cv2.resize(c, (max(8, int(c.shape[1] * s)), max(8, int(c.shape[0] * s))))
                L, ang = rng.choice([0, 5, 9, 13]), rng.uniform(0, np.pi)
                c = smear(c, L, ang)
                h, w = c.shape[:2]
                x0, y0 = rng.randrange(0, W - w), rng.randrange(0, int(H * 0.55))
                m = np.zeros((h, w), np.float32)
                cv2.circle(m, (w // 2, h // 2), int(min(w, h) / 2 / 1.6) + 1, 1, -1)
                m = cv2.GaussianBlur(m, (0, 0), 1 + L / 3)[..., None]
                img[y0:y0 + h, x0:x0 + w] = (m * c + (1 - m) * img[y0:y0 + h, x0:x0 + w].astype(np.float32)).astype(np.uint8)
                d = min(w, h) / 1.6 + 3
                boxes.append((x0 + w / 2, y0 + h / 2, d + abs(np.cos(ang)) * L, d + abs(np.sin(ang)) * L))
                n_paste += 1
            name = f"{made:05d}"
            cv2.imwrite(str(out / "images" / sp / f"{name}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
            with open(out / "labels" / sp / f"{name}.txt", "w") as f:
                for x, y, w, h in boxes:
                    f.write(f"0 {x / W:.6f} {y / H:.6f} {min(w, W) / W:.6f} {min(h, H) / H:.6f}\n")
            if a.sheet and fly and len(sheet) < 6:
                g = img.copy()
                for x, y, w, h in boxes:
                    col = (0, 140, 255) if any(abs(x - p[0]) < 1 and abs(y - p[1]) < 1 for p in fly) else (0, 220, 0)
                    cv2.rectangle(g, (int(x - w / 2) - 3, int(y - h / 2) - 3), (int(x + w / 2) + 3, int(y + h / 2) + 3), col, 2)
                sheet.append(cv2.resize(g, (960, 540)))
            made += 1
        cap.release()
        print(f"[{vi + 1}/{len(vids)}] {made} frames, {n_air} in the air, {n_floor} on the carpet, {n_paste} pasted", flush=True)
    (out / "fuel.yaml").write_text(f"path: {out.resolve()}\ntrain: images/train\nval: images/val\nnames:\n  0: fuel\n")
    if sheet:
        while len(sheet) % 2:
            sheet.append(np.zeros_like(sheet[0]))
        cv2.imwrite(a.sheet, np.vstack([np.hstack(sheet[i:i + 2]) for i in range(0, len(sheet), 2)]))
    print(f"done: {made} frames, {n_air} balls in the air, {n_floor} on the carpet, {n_paste} pasted -> {out}/fuel.yaml")


if __name__ == "__main__":
    main()
