"""The broadcast camera in 3D: its lens (focal length, centre) and where it stands on the field, from the field's AprilTags and the
hand-clicked floor homography (2026-12-13, after team 2102's Parallax calibrates from the tags).

Why both: a broadcast at 1080p shows few tags (about 15 px wide; in the Bosphorus final only the hubs' tags 2, 11, 21 and the outpost's
32 were found at all), too few to solve a camera alone. The homography (homography.py) already fixes the floor; the tags, 1.12 m up on the
hubs, fix what a floor cannot: the height of things, so the lens. With the camera in 3D a pixel becomes a ray, which is what tracking a
ball in the air needs (its flight fitted in 3D, then traced to the robot that launched it), and a robot's box can be put on the carpet at
its real height instead of with a fixed guess.

    python src/camera3d.py scan VIDEO --out tags.json [--step 20]     # tags in the main view, every step-th frame (about 9 min a match)
    python src/camera3d.py fit tags.json --event youtube [--save]       # the camera; prints how well tags and floor agree

The camera file (config/camera_<event>.json, format "robotdetector-camera"): K (3x3), rvec, tvec (field frame of config/fields, metres),
the main view's height in the broadcast frame, and the fit's errors in pixels.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

TAG_SIZE = 6.5 * 0.0254          # the tags' black square, 6.5 in (2026 game manual)
MAIN_H = 720                     # the main camera's part of the broadcast frame (the second view below it)
FLOOR_STEP = 0.75                # m between floor points taken from the homography
FLOOR_SD = 4.0                   # px: how far a clicked homography is trusted, against a tag corner's
TAG_SD = 1.0


def field(name="2026-welded"):
    with open(ROOT / "config" / "fields" / f"{name}.json", encoding="utf-8") as f:
        return json.load(f)


def tag_corners(tag, size=TAG_SIZE):
    """A tag's four corners in the field frame, in the detector's order (top-left, top-right, bottom-right, bottom-left, as seen from in
    front of it). The tags stand upright, facing along their yaw."""
    n = np.array([math.cos(tag["yaw"]), math.sin(tag["yaw"]), 0.0])
    right = np.array([-n[1], n[0], 0.0])              # a viewer facing the tag has this on their right
    up = np.array([0.0, 0.0, 1.0])
    c = np.array([tag["x"], tag["y"], tag["z"]])
    h = size / 2
    return np.array([c - right * h + up * h, c + right * h + up * h, c + right * h - up * h, c - right * h - up * h])


# ------------------------------------------------------------------------------------------------------------------------ scan
def detector():
    import cv2
    p = cv2.aruco.DetectorParameters()
    p.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_APRILTAG
    p.adaptiveThreshWinSizeMin, p.adaptiveThreshWinSizeMax, p.adaptiveThreshWinSizeStep = 3, 33, 4
    p.minMarkerPerimeterRate = 0.003
    return cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11), p)


def scan(video, step=20, main_h=MAIN_H, scales=(2, 3)):
    """{tag id: [(frame, [[x, y] x 4])]} over the video's main view, upscaled (the tags are too small for the detector at 1x)."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    det = detector()
    hits = collections.defaultdict(list)
    for k in range(0, n, step):
        cap.set(cv2.CAP_PROP_POS_FRAMES, k)
        ok, f = cap.read()
        if not ok:
            break
        g = cv2.cvtColor(f[:main_h], cv2.COLOR_BGR2GRAY)
        for s in scales:
            corners, ids, _ = det.detectMarkers(cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC))
            if ids is None:
                continue
            for c, i in zip(corners, ids.ravel()):
                hits[int(i)].append((k, (c[0] / s).tolist()))
    return dict(hits)


def tag_observations(hits, fld, min_seen=2, max_spread=2.0, shift=0):
    """Each tag's corners: the median over its detections, if seen min_seen times and steady (a moving camera, or a false detection,
    spreads them). [(id, 3D corners (4, 3), pixel corners (4, 2), times seen)]."""
    tags = {t["id"]: t for t in fld["tags"]}
    out = []
    for k, v in hits.items():
        k = int(k)
        if k not in tags or len(v) < min_seen:
            continue
        px = np.array([d[-1] for d in v], dtype=float)                 # (n, 4, 2)
        med = np.median(px, axis=0)
        if np.median(np.abs(px - med)) > max_spread:
            continue
        out.append((k, np.roll(tag_corners(tags[k]), -shift, axis=0), med, len(v)))
    return out


# ------------------------------------------------------------------------------------------------------------------------- fit
def floor_points(H_px2f, fld, width=1920, main_h=MAIN_H, step=FLOOR_STEP):
    """Points on the carpet and where the homography puts them in the image (only those inside the main view)."""
    G = np.linalg.inv(H_px2f)
    xs = np.arange(0.3, fld["w"] - 0.2, step)
    ys = np.arange(0.3, fld["h"] - 0.2, step)
    X = np.array([(x, y, 0.0) for x in xs for y in ys])
    p = (G @ np.c_[X[:, :2], np.ones(len(X))].T).T
    uv = p[:, :2] / p[:, 2:3]
    ok = (p[:, 2] > 0) & (uv[:, 0] >= 0) & (uv[:, 0] < width) & (uv[:, 1] >= 0) & (uv[:, 1] < main_h)
    return X[ok], uv[ok]


def project(params, X):
    import cv2
    f, cx, cy = params[:3]
    K = np.array([[f, 0, cx], [0, f, cy], [0, 0, 1.0]])
    uv, _ = cv2.projectPoints(np.asarray(X, dtype=np.float64), params[3:6], params[6:9], K, None)
    return uv.reshape(-1, 2)


def fit(obs, Xf, uvf, width=1920, main_h=MAIN_H, use_tags=True, use_floor=True):
    """The camera (f, cx, cy, rvec, tvec) that best agrees with the floor points (FLOOR_SD) and the tags' corners (TAG_SD)."""
    import cv2
    from scipy.optimize import least_squares
    Xt = np.concatenate([o[1] for o in obs]) if obs else np.zeros((0, 3))
    uvt = np.concatenate([o[2] for o in obs]) if obs else np.zeros((0, 2))
    X = np.concatenate(([Xf] if use_floor else []) + ([Xt] if use_tags and len(Xt) else []))
    uv = np.concatenate(([uvf] if use_floor else []) + ([uvt] if use_tags and len(uvt) else []))
    best = None
    for f0 in np.geomspace(600, 8000, 40):              # a first guess of the lens, then the pose for it
        K = np.array([[f0, 0, width / 2], [0, f0, main_h / 2], [0, 0, 1.0]])
        ok, rv, tv = cv2.solvePnP(X, uv, K, None, flags=cv2.SOLVEPNP_ITERATIVE)
        if not ok:
            continue
        p = np.r_[f0, width / 2, main_h / 2, rv.ravel(), tv.ravel()]
        e = np.median(np.linalg.norm(project(p, X) - uv, axis=1))
        if best is None or e < best[0]:
            best = (e, p)

    def res(p):
        r = []
        if use_floor:
            r.append(((project(p, Xf) - uvf) / FLOOR_SD).ravel())
        if use_tags and len(Xt):
            r.append(((project(p, Xt) - uvt) / TAG_SD).ravel())
        return np.concatenate(r)

    sol = least_squares(res, best[1])          # plain squares: a robust loss threw the few tags out as outliers
    return sol.x


def report(p, obs, Xf, uvf):
    R = _rot(p[3:6])
    C = -R.T @ p[6:9]
    out = {"f": float(p[0]), "cx": float(p[1]), "cy": float(p[2]), "camera_xyz": [round(float(v), 2) for v in C],
           "floor_rms_px": float(np.sqrt(np.mean(np.sum((project(p, Xf) - uvf) ** 2, axis=1)))), "tags": {}}
    for k, X3, uv, n in obs:
        out["tags"][k] = {"seen": n, "err_px": round(float(np.mean(np.linalg.norm(project(p, X3) - uv, axis=1))), 2)}
    return out


def _rot(rvec):
    import cv2
    return cv2.Rodrigues(np.asarray(rvec, dtype=np.float64))[0]


class Camera:
    """A fitted camera: project field points to pixels, and pixels to rays in the field frame."""

    def __init__(self, d):
        self.K = np.array(d["K"], dtype=float)
        self.rvec = np.array(d["rvec"], dtype=float)
        self.tvec = np.array(d["tvec"], dtype=float)
        self.R = _rot(self.rvec)
        self.C = -self.R.T @ self.tvec

    @classmethod
    def load(cls, event):
        with open(ROOT / "config" / f"camera_{event}.json", encoding="utf-8") as f:
            d = json.load(f)
        if d.get("format") != "robotdetector-camera":
            raise ValueError("not a camera file")
        return cls(d)

    def project(self, X):
        p = np.r_[self.K[0, 0], self.K[0, 2], self.K[1, 2], self.rvec, self.tvec]
        return project(p, X)

    def ray(self, u, v):
        """The camera's position and the unit direction through pixel (u, v), in the field frame."""
        d = self.R.T @ np.linalg.solve(self.K, np.array([u, v, 1.0]))
        return self.C, d / np.linalg.norm(d)

    def on_plane(self, u, v, z=0.0):
        """Where the ray through (u, v) meets the horizontal plane at height z (a robot's bumper top, a ball's centre)."""
        c, d = self.ray(u, v)
        if abs(d[2]) < 1e-9:
            return None
        s = (z - c[2]) / d[2]
        return None if s <= 0 else c + s * d


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("scan")
    a.add_argument("video"); a.add_argument("--out", required=True); a.add_argument("--step", type=int, default=20)
    b = sub.add_parser("fit")
    b.add_argument("tags"); b.add_argument("--event", default="youtube"); b.add_argument("--field", default="2026-welded")
    b.add_argument("--save", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "scan":
        hits = scan(args.video, args.step)
        with open(args.out, "w") as f:
            json.dump(hits, f)
        print({k: len(v) for k, v in sorted(hits.items())})
        return
    from homography import HomographyEngine
    fld = field(args.field)
    H = HomographyEngine(args.event).matrix
    with open(args.tags) as f:
        hits = json.load(f)
    Xf, uvf = floor_points(H, fld)
    # the detector's first corner is not the same for every tag family (OpenCV's AprilTags came out turned half a turn against the
    # order of tag_corners): the order with the smallest error
    best = None
    for shift in range(4):
        o = tag_observations(hits, fld, shift=shift)
        p = fit(o, Xf, uvf)
        e = np.mean([np.mean(np.linalg.norm(project(p, X3) - uv, axis=1)) for _, X3, uv, _ in o]) if o else 0.0
        if best is None or e < best[0]:
            best = (e, shift, o, p)
    _, shift, obs, both = best
    print("corner order shifted by", shift)
    floor_only = fit(obs, Xf, uvf, use_tags=False)
    print("floor only (the homography's camera), tags checked against it:")
    print(json.dumps(report(floor_only, obs, Xf, uvf), indent=1))
    print("floor and tags:")
    rep = report(both, obs, Xf, uvf)
    print(json.dumps(rep, indent=1))
    if args.save:
        K = [[both[0], 0, both[1]], [0, both[0], both[2]], [0, 0, 1]]
        d = {"format": "robotdetector-camera", "version": 1, "event": args.event, "field": args.field, "main_h": MAIN_H,
             "K": K, "rvec": both[3:6].tolist(), "tvec": both[6:9].tolist(), "corner_shift": shift, "fit": rep}
        p = ROOT / "config" / f"camera_{args.event}.json"
        with open(p, "w") as f:
            json.dump(d, f, indent=1)
        print("saved", p)


if __name__ == "__main__":
    main()
