"""A FUEL detector's training set without hand labels (2026-12-13, plan: a ball detector for FUEL in the air, reports/12 in Ordinate2D).

Two kinds of labels, both from the match videos in data/match_library:
  1. real balls: yellow blobs of one ball's size, round and alone (no other yellow next to them), in random frames. Piles are not labelled
     (a pile's balls touch, so they are one big blob): the detector learns single balls, which is what a ball in the air is.
  2. pasted balls: crops of those real balls pasted elsewhere in other frames, scaled 0.7-1.4x and smeared along a random direction
     (a ball in flight is blurred by its speed), some over the crowd and the field's structures, where air balls are seen.

    python scripts/fuel_dataset.py --frames 3000 --out data/fuel_air
writes data/fuel_air/{images,labels}/{train,val} and data/fuel_air/fuel.yaml (one class, "fuel").
"""
import argparse, random
from pathlib import Path

import cv2
import numpy as np

LO, HI = (18, 90, 110), (40, 255, 255)   # the same yellow as src/air_balls.py


def balls(img):
    """Round, lone, ball-sized yellow blobs: [(x, y, r)]."""
    m = cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), LO, HI)
    n, lab, st, cen = cv2.connectedComponentsWithStats(m)
    s = img.shape[1] / 1920
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if not (12 * s * s <= a <= 700 * s * s) or not (0.5 < w / max(h, 1) < 2.0) or a < 0.45 * w * h:
            continue
        r = max(w, h) / 2
        x0, y0, x1, y1 = int(max(0, x - r)), int(max(0, y - r)), int(x + w + r), int(y + h + r)
        if np.count_nonzero(m[y0:y1, x0:x1]) > 2.2 * a:   # other yellow close by: part of a pile, or a yellow field mark
            continue
        out.append((x + w / 2, y + h / 2, r))
    return out


def smear(crop, length, ang):
    if length < 2:
        return crop
    k = np.zeros((length, length), np.float32)
    c = length // 2
    dx, dy = np.cos(ang), np.sin(ang)
    for t in np.linspace(-c, c, length * 2):
        k[int(round(c + dy * t)) % length, int(round(c + dx * t)) % length] = 1
    return cv2.filter2D(crop, -1, k / k.sum())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=3000)
    ap.add_argument("--out", default="data/fuel_air")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    vids = sorted(Path("data/match_library").rglob("*.mp4"))
    val = set(v for v in vids if hash(v.name) % 10 == 0)   # whole videos held out
    out = Path(a.out)
    for sp in ("train", "val"):
        (out / "images" / sp).mkdir(parents=True, exist_ok=True)
        (out / "labels" / sp).mkdir(parents=True, exist_ok=True)
    bank, made, nreal, npaste = [], 0, 0, 0
    per = max(1, a.frames // len(vids) + 1)
    for v in vids:
        cap = cv2.VideoCapture(str(v))
        N = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if N < 100:
            continue
        for _ in range(per):
            cap.set(cv2.CAP_PROP_POS_FRAMES, rng.randrange(int(N * 0.05), int(N * 0.95)))
            ok, img = cap.read()
            if not ok:
                continue
            img = cv2.resize(img, (a.width, int(img.shape[0] * a.width / img.shape[1])))
            H, W = img.shape[:2]
            found = balls(img)
            for x, y, r in found[:6]:
                q = int(r * 1.6)
                if q < 4 or x - q < 0 or y - q < 0 or x + q >= W or y + q >= H:
                    continue
                bank.append(img[int(y - q):int(y + q), int(x - q):int(x + q)].copy())
            bank = bank[-400:]
            boxes = [(x, y, 2 * r + 2, 2 * r + 2) for x, y, r in found]
            nreal += len(boxes)
            for _ in range(rng.randint(2, 6) if len(bank) > 20 else 0):   # pasted balls in flight
                c = bank[rng.randrange(len(bank))]
                k = rng.uniform(0.7, 1.4)
                c = cv2.resize(c, (max(6, int(c.shape[1] * k)), max(6, int(c.shape[0] * k))))
                L = rng.choice([0, 0, 3, 5, 7, 9])
                ang = rng.uniform(0, np.pi)
                c = smear(c, L, ang)
                h, w = c.shape[:2]
                x0, y0 = rng.randrange(0, W - w), rng.randrange(0, int(H * 0.8) - h)
                m = np.zeros((h, w), np.float32)
                cv2.circle(m, (w // 2, h // 2), int(min(w, h) / 2 / 1.6) + 1, 1, -1)
                m = cv2.GaussianBlur(m, (0, 0), 1 + L / 3)[..., None]
                roi = img[y0:y0 + h, x0:x0 + w].astype(np.float32)
                img[y0:y0 + h, x0:x0 + w] = (m * c + (1 - m) * roi).astype(np.uint8)
                d = 2 * min(w, h) / 2 / 1.6 + 2
                boxes.append((x0 + w / 2, y0 + h / 2, d + abs(np.cos(ang)) * L, d + abs(np.sin(ang)) * L))
                npaste += 1
            sp = "val" if v in val else "train"
            name = f"{made:05d}"
            cv2.imwrite(str(out / "images" / sp / f"{name}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
            with open(out / "labels" / sp / f"{name}.txt", "w") as f:
                for x, y, w, h in boxes:
                    f.write(f"0 {x / W:.6f} {y / H:.6f} {w / W:.6f} {h / H:.6f}\n")
            made += 1
        cap.release()
    (out / "fuel.yaml").write_text(f"path: {out.resolve()}\ntrain: images/train\nval: images/val\nnames:\n  0: fuel\n")
    print(f"{made} frames, {nreal} real balls, {npaste} pasted balls in flight -> {out}/fuel.yaml")


if __name__ == "__main__":
    main()
