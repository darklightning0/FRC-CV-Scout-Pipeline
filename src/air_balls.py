"""FUEL in the air: found in the broadcast, followed frame to frame, and fitted in 3D with the real flight (gravity and air drag), so each
ball's launch point and landing are known in the field, not just on the screen (2026-12-13).

Why 3D: tracked in the image alone, a ball's track starts wherever it first shows, and the robot nearest that spot on the screen gets the
credit, even one just driving past in front of the real shooter (the owner saw this in team 2102's Parallax video). A camera from
camera3d.py turns each pixel into a ray; a real flight has to follow gravity and drag through those rays, which fixes how far away the
ball was, so where it was launched (and how high) and where it comes down: into the hub (a shot) or onto the carpet (a pass, or a miss).

    python src/air_balls.py VIDEO --event youtube [--start 40 --seconds 20] [--out flights.json] [--draw overlay.jpg]   (default: the whole video)

Flight model: the same as robot_gym's FUEL (fuel.py): radius 2.955 in, 0.215 kg, drag coefficient 0.47.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import camera3d as C3  # noqa: E402

IN = 0.0254
R = 5.91 * IN / 2
MASS = 0.215
G = 9.81
K_DRAG = 0.5 * 1.2 * 0.47 * math.pi * R * R / MASS
HUB_TOP = 72 * IN
HUB_HEX = 41.7 * IN
MIN_IMAGE_G = 250.0     # px/s^2 a track must fall on screen (gravity is about 900 px/s^2 mid-field in a 1080p broadcast)
LAUNCH_Z = 0.7          # m: where a flight is traced back to (robots launch from about 0.4-1.1 m)


# --------------------------------------------------------------------------------------------------------------------- flight
def simulate(p0, v0, ts, h=0.004):
    """Positions at the times ts (s after p0, ascending, may start at 0) of a FUEL launched from p0 with v0."""
    p = np.array(p0, dtype=float); v = np.array(v0, dtype=float)
    out = np.empty((len(ts), 3)); t = 0.0; k = 0
    while k < len(ts):
        while k < len(ts) and ts[k] <= t + 1e-12:
            out[k] = p; k += 1
        if k >= len(ts):
            break
        dt = min(h, ts[k] - t)
        sp = math.sqrt(v @ v)
        a = -K_DRAG * sp * v; a[2] -= G
        p = p + v * dt + 0.5 * a * dt * dt; v = v + a * dt; t += dt
    return out


def back_to(p0, v0, z, t_max=3.0, h=0.004):
    """Runs a flight backwards from (p0, v0) until it comes down (going back in time) to height z: (position, time before p0)."""
    p = np.array(p0, dtype=float); v = np.array(v0, dtype=float); t = 0.0
    while t < t_max:
        if p[2] <= z and t > 0:
            return p, t
        sp = math.sqrt(v @ v)
        a = -K_DRAG * sp * v; a[2] -= G
        p = p - v * h + 0.5 * a * h * h; v = v - a * h; t += h
    return p, t


def forward_to(p0, v0, z, t_max=4.0, h=0.004):
    """Forward until the flight, coming down, crosses height z: (position, time)."""
    p = np.array(p0, dtype=float); v = np.array(v0, dtype=float); t = 0.0
    while t < t_max:
        sp = math.sqrt(v @ v)
        a = -K_DRAG * sp * v; a[2] -= G
        q = p + v * h + 0.5 * a * h * h; v = v + a * h; t += h
        if v[2] < 0 and q[2] <= z <= p[2]:
            f = (p[2] - z) / max(p[2] - q[2], 1e-12)
            return p + (q - p) * f, t
        p = q
    return p, t


def linear_flight(cam, ts, uv):
    """A flight without air drag through the pixels uv at times ts, exactly: each pixel says its ray passes the ball, which is two
    linear equations in (x0, y0, z0, vx, vy, vz) once gravity's known part is moved over; one least-squares solve, no guess needed."""
    P = cam.K @ np.c_[cam.R, cam.tvec.reshape(3, 1)]
    ts = np.asarray(ts, dtype=float)
    rows, rhs = [], []
    for t, (u, v) in zip(ts, uv):
        A = np.zeros((4, 6))
        A[0, 0] = A[1, 1] = A[2, 2] = 1.0
        A[0, 3] = A[1, 4] = A[2, 5] = t
        b = np.array([0.0, 0.0, -0.5 * G * t * t, 1.0])
        for e in (u * P[2] - P[0], v * P[2] - P[1]):
            rows.append(e @ A); rhs.append(-(e @ b))
    q, *_ = np.linalg.lstsq(np.array(rows), np.array(rhs), rcond=None)
    return q[:3], q[3:]


def image_gravity(ts, uv):
    """The track's downward acceleration on screen (px/s^2, image v down), from a parabola fitted to v(t)."""
    t = np.asarray(ts, dtype=float) - ts[0]
    return 2.0 * np.polyfit(t, np.asarray(uv)[:, 1], 2)[0]


MAX_SPEED = 20.0        # m/s: no robot launches faster


def fit_flight(cam, ts, uv):
    """The flight (p0 at ts[0], v0) whose projection best follows the pixels uv (n, 2) at times ts: (p0, v0, rms px), or None. The
    drag-free solve (linear_flight) starts it; the drag is then fitted from there, inside what a robot can do."""
    from scipy.optimize import least_squares
    ts = np.asarray(ts, dtype=float) - ts[0]
    uv = np.asarray(uv, dtype=float)
    p0, v0 = linear_flight(cam, ts, uv)
    if not (np.all(np.isfinite(p0)) and np.linalg.norm(v0) < 2 * MAX_SPEED):
        return None

    def res(q):
        return (cam.project(simulate(q[:3], q[3:], ts)) - uv).ravel()

    lo = np.r_[-2.0, -2.0, 0.0, -MAX_SPEED, -MAX_SPEED, -MAX_SPEED]
    hi = np.r_[18.6, 10.1, 6.0, MAX_SPEED, MAX_SPEED, MAX_SPEED]
    q0 = np.clip(np.r_[p0, v0], lo + 1e-6, hi - 1e-6)
    s = least_squares(res, q0, bounds=(lo, hi), max_nfev=40)
    return s.x[:3], s.x[3:], math.sqrt(np.mean(s.fun ** 2))


def plausible(fld, d):
    """A real launch: from over the field at a robot's height, at a robot's speed, and the fit following the pixels."""
    x, y, z = d["launch"]
    lx, ly, lz = d["lands"]
    return (d["rms_px"] < 3.0 and 3.0 <= d["speed"] <= MAX_SPEED and -0.5 <= x <= fld["w"] + 0.5 and -0.5 <= y <= fld["h"] + 0.5
            and d["back_s"] < 1.5
            and abs(z - LAUNCH_Z) < 0.1                       # traced back to a robot's height (else the fit never got that low)
            and -1.0 <= lx <= fld["w"] + 1.0 and -1.0 <= ly <= fld["h"] + 1.0 and lz > 0)   # and it comes down on (or into) the field


def hubs(fld):
    return [e for e in fld["elements"] if e["name"] == "Hub"]


def in_hub(fld, x, y):
    """The hub whose top opening (x, y) is over, or None."""
    for e in hubs(fld):
        cx, cy = (e["x0"] + e["x1"]) / 2, (e["y0"] + e["y1"]) / 2
        dx, dy = x - cx, y - cy
        half = HUB_HEX / 2
        c30 = math.cos(math.pi / 6)
        if abs(dy) <= half and abs(dx * c30 + dy * 0.5) <= half and abs(dx * c30 - dy * 0.5) <= half:
            return "blue" if cx < fld["w"] / 2 else "red"
    return None


HUB_END_M = 0.55   # a track that ends this close to a hub's opening in the picture (in metres there) went in: the ball disappears inside


START_R = 1.5


def opening_dist(cam, fld, u, v):
    """{hub: distance of pixel (u, v) from that hub's opening centre, in opening radii (HUB_END_M), on its projected ellipse}."""
    out = {}
    for e in hubs(fld):
        cx, cy = (e["x0"] + e["x1"]) / 2, (e["y0"] + e["y1"]) / 2
        c, ex, ey = cam.project(np.array([[cx, cy, HUB_TOP], [cx + HUB_END_M, cy, HUB_TOP], [cx, cy + HUB_END_M, HUB_TOP]]))
        if np.all(np.isfinite([c, ex, ey])):
            out["blue" if cx < fld["w"] / 2 else "red"] = float(math.hypot(*np.linalg.solve(np.column_stack([ex - c, ey - c]),
                                                                                              np.array([u, v]) - c)))
    return out


def ends_in_hub(cam, fld, uv):
    """The hub a track ends at in the picture: its last point within the opening (HUB_END_M around the centre, 1.83 m up, as projected),
    falling. One camera puts a ball's depth half a metre off (2026-12-14: shots crossing 0.7-1.4 m from the centre in 3D), but where it
    vanishes in the picture is exact."""
    u, v = uv[-1]
    if len(uv) < 3 or uv[-1][1] < uv[-3][1]:   # still rising on screen at the end: it was lost, not swallowed
        return None
    for e in hubs(fld):
        cx, cy = (e["x0"] + e["x1"]) / 2, (e["y0"] + e["y1"]) / 2
        c, ex, ey = cam.project(np.array([[cx, cy, HUB_TOP], [cx + HUB_END_M, cy, HUB_TOP], [cx, cy + HUB_END_M, HUB_TOP]]))
        if not np.all(np.isfinite([c, ex, ey])):
            continue
        # the opening is a flat ellipse on screen (Bosphorus: 72 px across, 21 px deep): the last point in it, with a ball's width spare
        M = np.column_stack([ex - c, ey - c])
        ab = np.linalg.solve(M, np.array([u, v]) - c)
        pad = 12.0 / max(1.0, min(np.linalg.norm(ex - c), np.linalg.norm(ey - c)))
        if math.hypot(*ab) <= 1.0 + pad:
            return "blue" if cx < fld["w"] / 2 else "red"
    return None


def describe(cam, fld, ts, uv):
    """One flight: its fit, launch point (traced back to LAUNCH_Z), and where it comes down (a shot into a hub, else the carpet)."""
    f = fit_flight(cam, ts, uv)
    if f is None:
        return None
    p0, v0, rms = f
    launch, back = back_to(p0, v0, LAUNCH_Z)
    top, t_top = forward_to(p0, v0, HUB_TOP)
    hub = (in_hub(fld, top[0], top[1]) if top[2] <= HUB_TOP + 0.05 else None) or ends_in_hub(cam, fld, uv)
    land, t_land = forward_to(p0, v0, R)
    return {"t0": float(ts[0]), "rms_px": round(rms, 2), "launch": [round(float(v), 2) for v in launch], "back_s": round(float(back), 3),
            "launch_t": round(float(ts[0] - back), 3), "speed": round(float(np.linalg.norm(v0)), 2),
            "kind": "shot" if hub else "pass", "hub": hub,
            "lands": [round(float(v), 2) for v in (top if hub else land)], "n": len(ts)}


# ------------------------------------------------------------------------------------------------------------------- detection
YELLOW_LO, YELLOW_HI = (18, 90, 110), (40, 255, 255)   # HSV (OpenCV's 0-180 hue)


def moving_yellow(frames, k, win=6, min_area=3, max_area=260):
    """Yellow blobs in frame k that were not there win frames before and after (balls on the floor stay; balls in the air move)."""
    import cv2
    hsv = cv2.cvtColor(frames[k], cv2.COLOR_BGR2HSV)
    y = cv2.inRange(hsv, YELLOW_LO, YELLOW_HI)
    a = cv2.inRange(cv2.cvtColor(frames[max(0, k - win)], cv2.COLOR_BGR2HSV), YELLOW_LO, YELLOW_HI)
    b = cv2.inRange(cv2.cvtColor(frames[min(len(frames) - 1, k + win)], cv2.COLOR_BGR2HSV), YELLOW_LO, YELLOW_HI)
    m = cv2.bitwise_and(y, cv2.bitwise_not(cv2.bitwise_or(cv2.dilate(a, None), cv2.dilate(b, None))))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m)
    return [tuple(cen[i]) for i in range(1, n) if min_area <= st[i, cv2.CC_STAT_AREA] <= max_area]


DETECTOR = Path(__file__).resolve().parent.parent / "models" / "fuel_air_1080.pt"   # the 1080p FUEL detector (changelog 2026-12-14 (1))
DET_CONF = 0.15        # its threshold: 97-98 % of the balls moving above the field on two held-out matches, few other boxes
STILL_PX = 4.0         # a box within this many pixels of a box win kept frames before and after is a ball lying still


def detected(frames, model=DETECTOR, conf=DET_CONF, batch=8, device=None):
    """Ball centres in each frame from the FUEL detector, at full 1080p scale (it was trained on 640 px tiles of 1920 x 1080 frames)."""
    from ultralytics import YOLO
    m = YOLO(str(model))
    if device is None:
        import torch
        device = "mps" if torch.backends.mps.is_available() else "cpu"
    out = []
    for i in range(0, len(frames), batch):
        for r in m.predict(frames[i:i + batch], imgsz=1920, conf=conf, device=device, verbose=False):
            b = r.boxes.xywh.cpu().numpy()
            out.append([(float(x), float(y)) for x, y, w, h in b])
    return out


def moving_detected(dets, k, win=4, still=STILL_PX):
    """Frame k's detections that were not at the same spot win frames before and after: a ball lying on the carpet stays put."""
    def at(j, p):
        return any(abs(p[0] - q[0]) <= still and abs(p[1] - q[1]) <= still for q in dets[j])
    a, b = max(0, k - win), min(len(dets) - 1, k + win)
    return [p for p in dets[k] if not (at(a, p) and at(b, p))]


def _guess(tr, k):
    """Where track tr should be at frame k: a parabola once it has three points (a flight is one on screen too, nearly), else a line."""
    a = np.array(tr[-6:], dtype=float)
    if len(a) >= 3:
        deg = 2
    elif len(a) == 2:
        deg = 1
    else:
        return a[0, 1], a[0, 2]
    return (float(np.polyval(np.polyfit(a[:, 0], a[:, 1], deg), k)), float(np.polyval(np.polyfit(a[:, 0], a[:, 2], deg), k)))


def link(dets, fps, start_gate=30.0, gate=(30.0, 12.0, 5.0), max_miss=2, min_len=8, max_res=1.5):
    """Tracks from per-frame detections [(frame, [(u, v)])]. A track takes the detection nearest its guess (_guess), within a gate that
    tightens as it grows (any ball once, a line twice, then a parabola): with many balls moving, a loose gate let tracks hop from ball
    to ball. Longer tracks choose first. Kept: tracks that moved and that a parabola follows within max_res px."""
    live, done = [], []
    for k, pts in dets:
        pts = list(pts)
        for tr in sorted(live, key=len, reverse=True):
            if not pts:
                break
            gu, gv = _guess(tr, k)
            d = [math.hypot(u - gu, v - gv) for u, v in pts]
            j = int(np.argmin(d))
            g = gate[min(len(tr), 3) - 1] if len(tr) > 1 else start_gate
            if d[j] < g * max(1, k - tr[-1][0]) ** (1 if len(tr) < 3 else 0.5):
                tr.append((k, *pts.pop(j)))
        for tr in [t for t in live if k - t[-1][0] > max_miss]:
            live.remove(tr); done.append(tr)
        live += [[(k, u, v)] for u, v in pts]
    done += live
    out = []
    for tr in done:
        if len(tr) < min_len:
            continue
        a = np.array(tr, dtype=float)
        if math.hypot(a[-1, 1] - a[0, 1], a[-1, 2] - a[0, 2]) < 25:     # it hardly moved: not a flight
            continue
        t = a[:, 0]
        res = max(np.std(np.polyval(np.polyfit(t, a[:, i], 2), t) - a[:, i]) for i in (1, 2))
        if res > max_res:
            continue
        out.append(a)
    return out


ARROWS = {"red": (300, 347), "blue": (1570, 1617)}   # x of the yellow arrow box beside each score while that hub is active (2026
ARROW_Y = (72, 110)                                   # broadcast overlay, 1920 x 1080): both in auto, the transition and the endgame,
GRACE_S = 2.0                                         # one at a time in the four 25 s shifts. A ball in the air at a switch: 2 s grace


def active_hubs(frame):
    """The hubs the score board shows active, as a set; None when the frame has no arrows at all (another overlay, or before the match),
    so nothing is filtered then. Checked on Qualification 55, Bosphorus: both 6-41 s, then blue, red, blue, red every 25 s, both from
    141 s, the same as the alliances' scores rise."""
    import cv2
    out = set()
    for hub, (x0, x1) in ARROWS.items():
        roi = frame[ARROW_Y[0]:ARROW_Y[1], x0:x1]
        if roi.size and cv2.inRange(cv2.cvtColor(roi, cv2.COLOR_BGR2HSV), YELLOW_LO, YELLOW_HI).mean() / 255 > 0.3:
            out.add(hub)
    return out or None


def hub_entries(dets, cam, fld, fps, start, active=None):
    """Balls that go into a hub, counted in the picture: every track of 3 or more points (no fit needed) whose last point is in a hub's
    opening, falling. On Qualification 55, Bosphorus, 40-60 s: 22 such tracks against 20 points on the score board, in the same two
    bursts (the board counts 1-2 s later, when the ball has gone through). Short tracks fail the 3D checks, so these are many more
    than the fitted shots (4 there)."""
    out = []
    for tr in link(dets, fps, max_miss=4, min_len=3, max_res=99.0):
        hub = ends_in_hub(cam, fld, tr[:, 1:])
        # a track that starts within 1.5 opening radii of the opening is a ball bouncing in the hub's clear funnel after it went in
        # (2026-12-14: the blue endgame on Qualification 55 counted about double); 1.5 was best of 0-5 against the ball counters
        if hub and opening_dist(cam, fld, *tr[0, 1:])[hub] >= START_R:
            k = int(tr[-1, 0])
            # active: the score board's arrow for that hub at the ball's end or up to GRACE_S before (None: no arrows, not known)
            on = None
            if active:
                seen = [a for j, a in active.items() if k - GRACE_S * fps <= j <= k and a is not None]
                on = any(hub in a for a in seen) if seen else None
            out.append({"t": round(float(start + k / fps), 3), "hub": hub, "px": [round(float(v), 1) for v in tr[-1, 1:]],
                        "n": len(tr), "active": on, "start_r": round(opening_dist(cam, fld, *tr[0, 1:])[hub], 2),
                        "track": [[round(float(start + q[0] / fps), 4), round(float(q[1]), 1), round(float(q[2]), 1)] for q in tr]})
    # one ball whose track broke: the short piece that also ends at the opening, within 0.1 s of a longer track's end there
    keep = []
    for e in sorted(out, key=lambda e: -e["n"]):
        if e["n"] <= 4 and any(k["hub"] == e["hub"] and abs(k["t"] - e["t"]) <= 0.1 for k in keep):
            continue
        keep.append(e)
    return sorted(keep, key=lambda e: e["t"])


def run(video, cam, fld, start, seconds, main_h=C3.MAIN_H, source="detector", model=DETECTOR):
    """Flights in [start, start+seconds] of a 1080p broadcast. source: "detector" (the FUEL detector, default) or "colour" (yellow that
    moves, the first method: it also picks up shirts, signs and the score bar)."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 60.0
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(start * fps))
    frames, idx, prev = [], [], None
    for i in range(int(seconds * fps)):
        ok, f = cap.read()
        if not ok:
            break
        g = cv2.cvtColor(cv2.resize(f[:main_h], (480, 240)), cv2.COLOR_BGR2GRAY).astype(np.int16)
        if prev is not None and np.abs(g - prev).mean() < 0.6:   # a repeated frame (the stream doubled up to 30 fps, 13-70 % of
            continue                                             # Bosphorus' frames; Parallax saw the same): a ball would look still
        prev = g
        frames.append(f[:main_h]); idx.append(i)
    if source == "detector":
        raw = detected(frames, model=model)
        dets = [(idx[k], moving_detected(raw, k)) for k in range(len(frames))]   # each frame at its real time
    else:
        dets = [(idx[k], moving_yellow(frames, k, win=4)) for k in range(len(frames))]
    flights = []
    for tr in link(dets, fps, max_miss=4):   # in frames: a kept frame is often 2 apart
        ts = start + tr[:, 0] / fps
        if image_gravity(ts, tr[:, 1:]) < MIN_IMAGE_G:      # not falling on screen: a rolling ball, a hopper on a moving robot
            continue
        d = describe(cam, fld, ts, tr[:, 1:])
        if d is not None and plausible(fld, d):
            d["px"] = tr[:, 1:].round(1).tolist()
            d["t"] = [round(float(t), 4) for t in ts]
            flights.append(d)
    active = {idx[k]: active_hubs(frames[k]) for k in range(len(frames))}
    if any(v is not None for v in active.values()):   # the overlay has arrows: a frame without any is before or after the match
        active = {k: (v if v is not None else set()) for k, v in active.items()}
    run.entries = hub_entries(dets, cam, fld, fps, start, active)   # the count in the picture (main() prints and saves it)
    return frames, flights


def draw(frame, flights, cam, path):
    import cv2
    img = frame.copy()
    for f in flights:
        col = (0, 200, 255) if f["kind"] == "shot" else (255, 200, 0)
        pts = np.array(f["px"], dtype=np.int32)
        cv2.polylines(img, [pts], False, col, 2)
        lu = cam.project(np.array([f["launch"]]))[0]
        if not np.all(np.isfinite(lu)):
            continue
        cv2.circle(img, (int(lu[0]), int(lu[1])), 7, col, 2)
        cv2.putText(img, f"{f['kind']} {f['speed']}m/s", (int(lu[0]) + 8, int(lu[1])), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1)
    cv2.imwrite(str(path), img)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("video"); ap.add_argument("--event", default="youtube"); ap.add_argument("--field", default="2026-welded")
    ap.add_argument("--model", default=str(DETECTOR), help="the FUEL detector (default: models/fuel_air_1080.pt)")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--seconds", type=float, default=1e5, help="default: to the end of the video")
    ap.add_argument("--out"); ap.add_argument("--draw")
    ap.add_argument("--source", choices=("detector", "colour"), default="detector")
    a = ap.parse_args(argv)
    cam = C3.Camera.load(a.event)
    fld = C3.field(a.field)
    frames, flights = run(a.video, cam, fld, a.start, a.seconds, source=a.source, model=a.model)
    shots = sum(f["kind"] == "shot" for f in flights)
    ent = getattr(run, "entries", [])
    scored = [e for e in ent if e["active"] is not False]   # the hub was active (or the broadcast does not show it)
    print(f"balls into an active hub: {sum(e['hub'] == 'blue' for e in scored)} blue, {sum(e['hub'] == 'red' for e in scored)} red"
          f" (into an inactive hub, not counted: {len(ent) - len(scored)})  at {[e['t'] for e in scored][:30]}")
    print(f"{len(flights)} flights: {shots} into a hub, {len(flights) - shots} onto the carpet")
    for f in flights[:40]:
        print(f"  t {f['t0']:.2f}  {f['kind']:4s} {f['hub'] or '':4s} from {f['launch']} at {f['speed']} m/s  lands {f['lands']}  rms {f['rms_px']} px  n {f['n']}")
    if a.out:
        with open(a.out, "w") as fh:
            json.dump({"flights": flights, "hub_entries": ent}, fh)
    if a.draw and frames:
        draw(frames[len(frames) // 2], flights, cam, a.draw)


if __name__ == "__main__":
    main()
