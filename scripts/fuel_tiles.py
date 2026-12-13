"""Cuts data/fuel_air's 1280 px frames into 640 px tiles (balls kept at full size), so the FUEL detector trains at 640 on this Mac
(1280 px with ~130 balls a frame needed 34 GB and 48 s a step). Writes data/fuel_tiles and its fuel.yaml."""
import sys
from pathlib import Path
import cv2
src, dst, T = Path(sys.argv[1] if len(sys.argv) > 1 else "data/fuel_air"), Path(sys.argv[2] if len(sys.argv) > 2 else "data/fuel_tiles"), 640
for sp in ("train", "val"):
    (dst / "images" / sp).mkdir(parents=True, exist_ok=True); (dst / "labels" / sp).mkdir(parents=True, exist_ok=True)
    for f in sorted((src / "images" / sp).glob("*.jpg")):
        img = cv2.imread(str(f)); H, W = img.shape[:2]
        L = [list(map(float, l.split()))[1:] for l in open(src / "labels" / sp / (f.stem + ".txt"))]
        nx, ny = -(-W // T), -(-H // T)   # tiles across and down, spread evenly (1280 x 720: 2 x 2 ... 1920 x 1080: 3 x 2)
        for ty in sorted({round(i * (H - T) / max(1, ny - 1)) for i in range(ny)}):
            for tx in sorted({round(i * (W - T) / max(1, nx - 1)) for i in range(nx)}):
                out = []
                for x, y, w, h in L:
                    cx, cy = x * W - tx, y * H - ty
                    if 0 <= cx < T and 0 <= cy < T:
                        out.append(f"0 {cx / T:.6f} {cy / T:.6f} {w * W / T:.6f} {h * H / T:.6f}")
                n = f"{f.stem}_{tx}_{ty}"
                cv2.imwrite(str(dst / "images" / sp / f"{n}.jpg"), img[ty:ty + T, tx:tx + T], [cv2.IMWRITE_JPEG_QUALITY, 92])
                (dst / "labels" / sp / f"{n}.txt").write_text("\n".join(out) + ("\n" if out else ""))
(dst / "fuel.yaml").write_text(f"path: {dst.resolve()}\ntrain: images/train\nval: images/val\nnames:\n  0: fuel\n")
print("tiles written:", sum(1 for _ in (dst / "images" / "train").glob("*.jpg")), "train")
