"""
second_view.py — the broadcast's second camera view, merged into the field.

The FIRST 2026 broadcast at Yeditepe shows, under the main view, a band with
two half views from cameras at the centre line: the left half looks at the
red end, the right half at the blue end. Robots the main camera loses behind a
referee or the hub are often clear there (8151 at the red hub).

How it is used:
  1. each half has its own pixel -> field homography (config/homography_*_view2.json),
     fitted from the data (scripts/calibrate_view2.py): every band box is paired
     with every robot of its alliance the main view places in that frame, and
     RANSAC keeps the one homography most pairs agree on (`fit_from_pairs`),
     then `refine()` re-fits on unambiguous nearest pairs. No landmarks: a
     hand-picked set got the camera's orientation wrong;
  2. every band detection becomes a field point (box bottom centre; the fit
     maps it straight to the robot's centre);
  3. points the main view already explains are dropped; the rest are chained
     into tracklets per alliance and each tracklet goes to the one robot of
     that alliance that is missing from the main view there and could have
     reached it (or has no main-view data at all);
  4. the assigned points join the raw records as id "view2", the lowest rank:
     clean_records keeps a main-view record whenever there is one.
Pure functions, tested in tests/test_second_view.py.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Optional

import numpy as np

EXPLAIN_M = 1.2          # a band point this close to a main-view robot is that robot
EXPLAIN_DT = 0.2         # s
LINK_DT = 0.6            # s, largest gap inside a tracklet
LINK_BASE_M = 0.9
V_MAX = 6.0
MIN_TRACKLET_SEC = 1.0
MIN_TRACKLET_PTS = 5
MAX_MAIN_OVERLAP = 0.2   # share of a tracklet's span where the team was in the main view
REACH_SLACK_M = 1.5


FRAME = "wpilib"   # as homography.FRAME; configs without it (before 2026-12-11) are mirrored in y on load


def load_view2(path, field_width: float = 8.069) -> Optional[dict]:
    p = Path(path)
    if not p.exists():
        return None
    cfg = json.loads(p.read_text())
    legacy = cfg.get("frame") != FRAME
    R = np.array([[1.0, 0, 0], [0, -1.0, field_width], [0, 0, 1.0]])
    for h in cfg["halves"]:
        h["H"] = np.array(h["H"], dtype=float)
        if legacy:
            h["H"] = R @ h["H"]
    cfg["frame"] = FRAME
    return cfg


def save_view2(path, cfg: dict) -> None:
    out = {**cfg, "frame": FRAME, "halves": [{**h, "H": np.asarray(h["H"]).tolist()} for h in cfg["halves"]]}
    Path(path).write_text(json.dumps(out, indent=1))


def project(H: np.ndarray, px: float, py: float) -> tuple[float, float]:
    q = H @ np.array([px, py, 1.0])
    return float(q[0] / q[2]), float(q[1] / q[2])


def band_points(frames: list[dict], cfg: dict, field) -> list[dict]:
    """frames: [{frame, dets: [{cls, conf, box (band pixels)}]}] -> field points.

    Box coordinates are in the band (y from band_y0, x over the full width).
    A box belongs to the half its bottom centre is in; points outside that
    half's field range or outside the field are dropped.
    """
    out = []
    for fr in frames:
        for d in fr["dets"]:
            x1, y1, x2, y2 = d["box"]
            cx, by = (x1 + x2) / 2, y2
            for h in cfg["halves"]:
                if h["x0"] <= cx < h["x1"]:
                    x, y = project(h["H"], cx - h["x0"], by)
                    lo, hi = h.get("field_x", (-1, field.w + 1))
                    if lo <= x <= hi and field.inside(x, y, 0.3):
                        out.append({"frame": fr["frame"], "alliance": d["cls"], "x": x, "y": y,
                                    "conf": d["conf"], "box": d["box"], "half": h["name"]})
                    break
    return out


def _main_index(teams: dict, alliance_of: dict, fps: float):
    """alliance -> sorted array of (video_t, x, y, team_idx) from clean telemetry."""
    idx = {}
    names = {}
    for a in ("red", "blue"):
        rows = []
        for team, recs in teams.items():
            if alliance_of.get(team) != a:
                continue
            k = names.setdefault(team, len(names))
            rows += [(r["frame"] / fps, r["x_m"], r["y_m"], k) for r in recs]
        idx[a] = np.array(sorted(rows)) if rows else np.zeros((0, 4))
    return idx, {v: k for k, v in names.items()}


def unexplained(points: list[dict], teams: dict, alliance_of: dict, fps: float) -> list[dict]:
    idx, _ = _main_index(teams, alliance_of, fps)
    out = []
    for p in points:
        a = idx.get(p["alliance"])
        if a is None:
            continue
        t = p["frame"] / fps
        if len(a):
            lo, hi = np.searchsorted(a[:, 0], [t - EXPLAIN_DT, t + EXPLAIN_DT])
            near = a[lo:hi]
            if len(near) and np.min(np.hypot(near[:, 1] - p["x"], near[:, 2] - p["y"])) <= EXPLAIN_M:
                continue
        out.append(p)
    return out


def tracklets(points: list[dict], fps: float) -> list[list[dict]]:
    """Greedy nearest-neighbour chaining per alliance."""
    out = []
    for a in ("red", "blue"):
        pts = sorted((p for p in points if p["alliance"] == a), key=lambda p: p["frame"])
        open_: list[list[dict]] = []
        for p in pts:
            t = p["frame"] / fps
            best, bd = None, None
            for tr in open_:
                q = tr[-1]
                dt = t - q["frame"] / fps
                if dt <= 0 or dt > LINK_DT:
                    continue
                d = math.hypot(p["x"] - q["x"], p["y"] - q["y"])
                if d <= LINK_BASE_M + V_MAX * dt and (bd is None or d < bd):
                    best, bd = tr, d
            if best is None:
                open_.append([p])
            else:
                best.append(p)
            still = []
            for tr in open_:
                (still if t - tr[-1]["frame"] / fps <= LINK_DT else out).append(tr)
            open_ = still
        out += open_
    return [tr for tr in out
            if len(tr) >= MIN_TRACKLET_PTS and (tr[-1]["frame"] - tr[0]["frame"]) / fps >= MIN_TRACKLET_SEC]


def assign(tracks: list[list[dict]], teams: dict, alliance_of: dict, fps: float) -> list[dict]:
    """Tracklets -> raw records for the robot each one most plausibly is."""
    times = {team: np.array(sorted(r["frame"] / fps for r in recs)) for team, recs in teams.items()}
    pos = {team: sorted(((r["frame"] / fps, r["x_m"], r["y_m"]) for r in recs)) for team, recs in teams.items()}
    taken: dict = {team: [] for team in alliance_of}
    records = []
    for tr in sorted(tracks, key=len, reverse=True):
        a = tr[0]["alliance"]
        t0, t1 = tr[0]["frame"] / fps, tr[-1]["frame"] / fps
        best, best_cost = None, None
        for team, al in alliance_of.items():
            if al != a or any(not (t1 < s0 or t0 > s1) for s0, s1 in taken[team]):
                continue
            ts = times.get(team, np.zeros(0))
            # share of the tracklet's span where the main view already has this robot
            grid = np.arange(t0, t1 + 1e-9, 0.1)
            if len(ts):
                k = np.clip(np.searchsorted(ts, grid), 0, len(ts) - 1)
                k0 = np.clip(k - 1, 0, len(ts) - 1)
                seen = (np.abs(ts[k] - grid) < 0.1) | (np.abs(ts[k0] - grid) < 0.1)
                if seen.mean() > MAX_MAIN_OVERLAP:
                    continue
            cost, ok = 0.0, True
            ps = pos.get(team, [])
            before = [p for p in ps if p[0] <= t0]
            after = [p for p in ps if p[0] >= t1]
            for ref, end in ((before[-1] if before else None, tr[0]),
                             (after[0] if after else None, tr[-1])):
                if ref is None:
                    cost += 1.0                     # nothing to check against
                    continue
                dt = abs(end["frame"] / fps - ref[0])
                d = math.hypot(end["x"] - ref[1], end["y"] - ref[2])
                reach = V_MAX * dt + REACH_SLACK_M
                if d > reach:
                    ok = False
                    break
                cost += d / reach
            if ok and (best_cost is None or cost < best_cost):
                best, best_cost = team, cost
        if best is None:
            continue
        taken[best].append((t0, t1))
        for p in tr:
            records.append({"frame": p["frame"], "master_id": f"{a}_v2", "track_id": None,
                            "provisional_team": best, "source": "view2",
                            "x_m": round(p["x"], 3), "y_m": round(p["y"], 3),
                            "conf": p["conf"], "box": p["box"]})
    return records


def merge_records(frames: list[dict], cfg: dict, teams: dict, alliance_of: dict,
                  fps: float, field) -> tuple[list[dict], dict]:
    """All of steps 2-4: (extra raw records, a small report)."""
    pts = band_points(frames, cfg, field)
    free = unexplained(pts, teams, alliance_of, fps)
    trs = tracklets(free, fps)
    recs = assign(trs, teams, alliance_of, fps)
    per_team: dict = {}
    for r in recs:
        per_team[r["provisional_team"]] = per_team.get(r["provisional_team"], 0) + 1
    return recs, {"band_points": len(pts), "unexplained": len(free), "tracklets": len(trs),
                  "assigned_points": len(recs), "per_team": per_team}


# ---------------------------------------------------------------------------
# Calibration refinement against the main view
# ---------------------------------------------------------------------------

def _pairs(half: dict, frames: list[dict], idx: dict, fps: float, min_conf: float):
    for fr in frames:
        t = fr["frame"] / fps
        for d in fr["dets"]:
            if d["conf"] < min_conf:
                continue
            x1, y1, x2, y2 = d["box"]
            cx = (x1 + x2) / 2
            if not (half["x0"] <= cx < half["x1"]):
                continue
            a = idx.get(d["cls"])
            if a is None or not len(a):
                continue
            lo, hi = np.searchsorted(a[:, 0], [t - 0.4 / fps, t + 0.4 / fps])   # this frame only
            for row in a[lo:hi]:
                yield (cx - half["x0"], y2), (row[1], row[2])


def fit_from_pairs(half: dict, frames: list[dict], teams: dict, alliance_of: dict, fps: float,
                   thresh_m: float = 0.4, min_conf: float = 0.5):
    """All same-frame, same-alliance (band box, main-view robot) pairs -> RANSAC homography.

    Most pairs are wrong (each box is paired with all its alliance's robots),
    but the right ones agree on one homography and the wrong ones do not.
    Returns (H or None, stats).
    """
    import cv2
    idx, _ = _main_index(teams, alliance_of, fps)
    pairs = list(_pairs(half, frames, idx, fps, min_conf))
    if len(pairs) < 50:
        return None, {"pairs": len(pairs)}
    src = np.float32([p[0] for p in pairs])
    dst = np.float32([p[1] for p in pairs])
    cv2.setRNGSeed(0)
    H, inl = cv2.findHomography(src, dst, cv2.RANSAC, thresh_m, maxIters=200000, confidence=0.9999)
    if H is None:
        return None, {"pairs": len(pairs)}
    return H, {"pairs": len(pairs), "inliers": int(inl.sum()),
               "inlier_pct": round(100.0 * float(inl.mean()), 1)}


def refine(H: np.ndarray, half: dict, frames: list[dict], teams: dict, alliance_of: dict,
           fps: float, gates=(2.5, 1.5, 1.0, 0.7)) -> tuple[np.ndarray, dict]:
    """Re-fit one half's homography on robots both views see at the same moment.

    Pairs: a band box (bottom centre) and the main-view robot of the same
    alliance nearest to its current projection, if within the gate and no
    other main-view robot of that alliance is nearly as close (ambiguous
    pairs are skipped). The gate tightens each round.
    """
    import cv2
    idx, _ = _main_index(teams, alliance_of, fps)
    stats = {}
    for g in gates:
        src, dst = [], []
        for fr in frames:
            t = fr["frame"] / fps
            for d in fr["dets"]:
                x1, y1, x2, y2 = d["box"]
                cx = (x1 + x2) / 2
                if not (half["x0"] <= cx < half["x1"]):
                    continue
                a = idx.get(d["cls"])
                if a is None or not len(a):
                    continue
                lo, hi = np.searchsorted(a[:, 0], [t - 0.4 / fps, t + 0.4 / fps])   # this frame only
                near = a[lo:hi]
                if not len(near):
                    continue
                px, py = cx - half["x0"], y2
                x, y = project(H, px, py)
                dist = np.hypot(near[:, 1] - x, near[:, 2] - y)
                o = np.argsort(dist)
                if dist[o[0]] > g or (len(o) > 1 and dist[o[1]] < dist[o[0]] + 1.0):
                    continue
                src.append((px, py))
                dst.append((near[o[0], 1], near[o[0], 2]))
        if len(src) < 12:
            stats[g] = {"pairs": len(src)}
            break
        Hn, inl = cv2.findHomography(np.float32(src), np.float32(dst), cv2.RANSAC, 0.5)
        if Hn is None:
            break
        H = Hn
        res = np.array([math.hypot(*np.subtract(project(H, *s), q)) for s, q in zip(src, dst)])
        stats[g] = {"pairs": len(src), "inliers": int(inl.sum()),
                    "median_err_m": round(float(np.median(res)), 3),
                    "p90_err_m": round(float(np.percentile(res, 90)), 3)}
    return H, stats
