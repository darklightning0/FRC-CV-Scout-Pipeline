"""
stitcher.py — assign each frame's robot boxes to the alliance's 3 slots, in field metres.

Replaces the pixel greedy stitcher (review 2026-12-10, P1):
  * every slot carries a constant-velocity Kalman filter in field metres, so
    a robot that disappears behind a referee is looked for where it is going,
    not where it was;
  * the gate is in metres and grows with the time lost (a robot drives at
    most ~5 m/s), the same on the near and far side of the field;
  * one optimal assignment per frame (Hungarian) instead of greedy pairs;
  * identity evidence keeps its priority: the same BoT-SORT track id, and
    above all an OCR-confirmed team, beat plain distance.

Pure numpy/scipy, no video: tested in tests/test_stitcher.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from scipy.optimize import linear_sum_assignment

# Motion model.
ACCEL_SD = 4.0          # m/s^2, robots brake and turn hard
MEAS_SD = 0.12          # m, homography + box noise at the ground point
# Gate: how far from the prediction a box may be and still be this robot.
GATE_BASE_M = 0.9
GATE_SPEED = 5.0        # m/s, plus this much per second lost
GATE_MAX_M = 4.0
FORGET_SEC = 2.0        # lost longer than this: the slot is open to anyone
# Costs in metres. Identity evidence wins over distance.
BONUS_SAME_TRACK = 3.0
BONUS_SAME_TEAM = 6.0
OPEN_SLOT_COST = 5.0    # taking an empty or forgotten slot
BIG = 1e6


@dataclass
class Slot:
    """One alliance slot ("red_1"): a Kalman filter on [x, y, vx, vy]."""
    mid: str
    x: Optional[np.ndarray] = None            # state
    P: Optional[np.ndarray] = None            # covariance
    last_seen: Optional[float] = None         # time of the last update (s)
    last_track: Optional[int] = None          # BoT-SORT id of the last update
    history: list = field(default_factory=list)

    def is_open(self, t: float) -> bool:
        return self.x is None or self.last_seen is None or t - self.last_seen > FORGET_SEC

    def predict(self, dt: float):
        if self.x is None or dt <= 0:
            return
        F = np.eye(4)
        F[0, 2] = F[1, 3] = dt
        q = ACCEL_SD ** 2
        G = np.array([[dt * dt / 2, 0], [0, dt * dt / 2], [dt, 0], [0, dt]])
        self.x = F @ self.x
        self.P = F @ self.P @ F.T + G @ G.T * q

    def update(self, z: np.ndarray, t: float, track_id: Optional[int]):
        if self.x is None or self.is_open(t):
            self.x = np.array([z[0], z[1], 0.0, 0.0])
            self.P = np.diag([MEAS_SD ** 2, MEAS_SD ** 2, 4.0, 4.0])
        else:
            H = np.array([[1.0, 0, 0, 0], [0, 1.0, 0, 0]])
            R = np.eye(2) * MEAS_SD ** 2
            y = z - H @ self.x
            S = H @ self.P @ H.T + R
            K = self.P @ H.T @ np.linalg.inv(S)
            self.x = self.x + K @ y
            self.P = (np.eye(4) - K @ H) @ self.P
        self.last_seen = t
        self.last_track = track_id

    @property
    def pos(self) -> Optional[np.ndarray]:
        return None if self.x is None else self.x[:2]

    @property
    def vel(self) -> Optional[np.ndarray]:
        return None if self.x is None else self.x[2:]


class FieldStitcher:
    """Three slots per alliance; call step() once per frame per alliance."""

    def __init__(self, alliances=("red", "blue")):
        self.slots = {a: [Slot(f"{a}_{i}") for i in (1, 2, 3)] for a in alliances}
        self.t: dict = {a: None for a in alliances}

    def gate(self, slot: Slot, t: float) -> float:
        lost = 0.0 if slot.last_seen is None else max(0.0, t - slot.last_seen)
        return min(GATE_MAX_M, GATE_BASE_M + GATE_SPEED * lost)

    def step(self, alliance: str, t: float, dets: list[dict],
             slot_team: Optional[dict] = None) -> list[tuple[int, str]]:
        """Assign detections to slots.

        dets: [{"xy": (x, y) in field metres, "track_id": int | None,
                "team": OCR team of that track or None}]
        slot_team: mid -> team currently believed for that slot.
        Returns [(det index, mid)].
        """
        slot_team = slot_team or {}
        slots = self.slots[alliance]
        prev = self.t[alliance]
        dt = 0.0 if prev is None else t - prev
        self.t[alliance] = t
        for s in slots:
            s.predict(dt)
        if not dets:
            return []
        cost = np.full((len(dets), len(slots)), BIG)
        for i, d in enumerate(dets):
            z = np.asarray(d["xy"], float)
            for j, s in enumerate(slots):
                bonus = 0.0
                if d.get("track_id") is not None and d["track_id"] == s.last_track:
                    bonus += BONUS_SAME_TRACK
                if d.get("team") and slot_team.get(s.mid) == d["team"]:
                    bonus += BONUS_SAME_TEAM
                if s.is_open(t):
                    cost[i, j] = OPEN_SLOT_COST - bonus
                    continue
                dist = float(np.hypot(*(z - s.pos)))
                if dist <= self.gate(s, t) or bonus > 0:
                    # the same BoT-SORT track (it followed the box frame by
                    # frame) or the slot's OCR team may continue from anywhere
                    cost[i, j] = dist - bonus
        rows, cols = linear_sum_assignment(cost)
        out = []
        for i, j in zip(rows, cols):
            if cost[i, j] >= BIG / 2:
                continue
            s = slots[j]
            s.update(np.asarray(dets[i]["xy"], float), t, dets[i].get("track_id"))
            out.append((int(i), s.mid))
        return out

    def slot(self, mid: str) -> Slot:
        a = mid.split("_")[0]
        return next(s for s in self.slots[a] if s.mid == mid)
