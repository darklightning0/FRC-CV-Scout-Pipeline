"""
telemetry_clean.py — turn raw per-frame robot records into clean match telemetry.

Pure functions (no video, no models), so every step is unit-tested in
tests/test_telemetry_clean.py and can be re-run on a saved raw file:

    python src/telemetry_clean.py outputs/<key>/raw_tracks_<key>.json

Steps (review 2026-12-10, P0):
  1. Match time from the broadcast clock (AUTO and TELEOP offsets fitted
     separately; the real pause between them varies), records outside
     0..163 s dropped.
  2. Identity per record: OCR-confirmed track > master slot > provisional.
  3. Ghost tracks dropped: never OCR-confirmed and either standing still for
     the whole of their life or narrower than any robot.
  4. Points well outside the field dropped (the homography no longer clamps).
  5. One position per team per frame.
  6. Jumps faster than a robot can drive rejected; a jump that persists starts
     a new segment (an identity hand-over), and segments split at gaps.
  7. Position and velocity from a local linear fit in time, within a segment.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field as dc_field
from pathlib import Path
from typing import Iterable, Optional

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIELDS_DIR = PROJECT_ROOT / "config" / "fields"
DEFAULT_FIELD_ID = "2026-welded"

# 2026 match timeline (seconds from the start of AUTO), as in robot_gym.
AUTO_LEN = 20.0
TELEOP_START = 23.0
TELEOP_CLOCK = 140.0          # the broadcast clock shows 2:20 at TELEOP start
END_GAME_START = 133.0
MATCH_LEN = 163.0

# Cleaning parameters.
GHOST_MIN_SEC = 8.0           # judge a track only after it lived this long
                              # (robots park to shoot for a few seconds)
GHOST_MAX_EXTENT_M = 0.4      # ... and it never left a 0.4 m box
GHOST_MAX_WIDTH_M = 0.35      # narrower than any robot with bumpers
FIELD_MARGIN_M = 0.3          # tolerated overshoot past the walls
V_MAX = 6.0                   # m/s, faster than any 2026 robot
JUMP_SLACK_M = 0.3            # position noise allowed on top of V_MAX * dt
RESET_AFTER_SEC = 0.5         # a jump that persists this long is a hand-over
GAP_SPLIT_SEC = 0.5           # no smoothing across gaps longer than this
FIT_HALF_SEC = 0.15           # local linear fit window: +-0.15 s
COURSE_MIN_SPEED = 0.3        # below this the direction of travel is noise

ID_RANK = {"ocr": 0, "master": 1, "provisional": 2, "pigeonhole": 2, "view2": 3, "parked": 4}   # view2: second_view.py; parked: below

# A static track is not always a ghost: a robot can park all match (8151 at Yeditepe sat under the trench). Before dropping it, it is
# given to a robot of its alliance that has almost no data otherwise.
UNNAMED_MIN_SEC = 30.0        # an unnamed main-view track that lived this long can be pigeonholed (pigeonhole_unnamed)
PARKED_MIN_SEC = 30.0         # the static track lived this long
PARKED_WALL_M = 0.4           # its centre is this far inside the walls (a robot with bumpers can't be nearer)
PARKED_MAX_COV = 0.2          # the robot it is given to has under this share of the match otherwise


# ---------------------------------------------------------------------------
# Field
# ---------------------------------------------------------------------------

@dataclass
class Field:
    id: str
    w: float
    h: float
    blue_zone_x: float          # blue alliance zone: x < blue_zone_x
    red_zone_x: float           # red alliance zone: x > red_zone_x
    hub_x: tuple                # hub centre lines (blue, red)
    trench_y: tuple             # trench lanes: y < trench_y[0] or y > trench_y[1]
    bumps_y: list = dc_field(default_factory=list)   # [(y0, y1), ...]

    def zone(self, x: float) -> str:
        if x < self.blue_zone_x:
            return "blue"
        if x > self.red_zone_x:
            return "red"
        return "neutral"

    def lane(self, y: float) -> str:
        """What a robot crossing the hub line at this y drives through."""
        if y < self.trench_y[0] or y > self.trench_y[1]:
            return "trench"
        for y0, y1 in self.bumps_y:
            if y0 <= y <= y1:
                return "bump"
        return "other"

    def inside(self, x: float, y: float, margin: float = 0.0) -> bool:
        return -margin <= x <= self.w + margin and -margin <= y <= self.h + margin


def load_field(field_id: str = DEFAULT_FIELD_ID) -> Field:
    data = json.loads((FIELDS_DIR / f"{field_id}.json").read_text())
    w, h = data["w"], data["h"]
    lines = {(l.get("alliance") or ""): l["x"] for l in data.get("lines", [])}
    els = data["elements"]

    def blue_side(name):
        return [e for e in els if e["name"].startswith(name) and (e["x0"] + e["x1"]) / 2 < w / 2]

    hub = blue_side("Hub")[0]
    hub_blue = (hub["x0"] + hub["x1"]) / 2
    legs = sorted(blue_side("Trench leg"), key=lambda e: e["y0"])
    bumps = sorted((e["y0"], e["y1"]) for e in blue_side("Bump"))
    return Field(
        id=data["id"], w=w, h=h,
        blue_zone_x=lines.get("blue", 4.0287),
        red_zone_x=lines.get("red", w - 4.0287),
        hub_x=(hub_blue, w - hub_blue),
        trench_y=(legs[0]["y0"], legs[-1]["y1"]),
        bumps_y=bumps,
    )


# ---------------------------------------------------------------------------
# Match clock
# ---------------------------------------------------------------------------

_CLOCK_RE = re.compile(r"^(\d{1,2})[:.;]?(\d{2})$")


def parse_clock(texts: Iterable[str]) -> Optional[int]:
    """'1:52' / '152' / ['1', ':52'] -> 112 seconds; None if unreadable."""
    s = "".join(texts).replace(" ", "")
    m = _CLOCK_RE.match(s)
    if not m:
        return None
    mins, secs = int(m.group(1)), int(m.group(2))
    if secs >= 60 or mins > 2:
        return None
    total = mins * 60 + secs
    return total if total <= TELEOP_CLOCK else None


def _best_offset(intervals: list[tuple[float, float]]) -> tuple[Optional[float], int]:
    """The point covered by the most (lo, hi] intervals: (midpoint, votes)."""
    if not intervals:
        return None, 0
    ev = sorted([(lo, 1) for lo, _ in intervals] + [(hi, -1) for _, hi in intervals],
                key=lambda e: (e[0], e[1]))
    best, cur, best_lo, best_hi = 0, 0, None, None
    for i, (x, d) in enumerate(ev):
        cur += d
        if cur > best and i + 1 < len(ev):
            best, best_lo, best_hi = cur, x, ev[i + 1][0]
    if best_lo is None:
        return None, 0
    return (best_lo + best_hi) / 2, best


@dataclass
class ClockSync:
    off_auto: Optional[float]   # video_t - match_t during AUTO
    off_tele: Optional[float]   # video_t - match_t during TELEOP
    votes_auto: int = 0
    votes_tele: int = 0

    @property
    def source(self) -> str:
        if self.off_auto is None and self.off_tele is None:
            return "video"
        return "scoreboard"

    def _ab(self):
        a = self.off_auto if self.off_auto is not None else self.off_tele
        b = self.off_tele if self.off_tele is not None else self.off_auto
        return (a or 0.0), (b or 0.0)

    def match_time(self, video_t: float) -> float:
        if self.source == "video":
            return video_t
        a, b = self._ab()
        if video_t - a <= AUTO_LEN:
            return video_t - a
        if video_t - b >= TELEOP_START:
            return video_t - b
        span = (b + TELEOP_START) - (a + AUTO_LEN)
        if span <= 0:
            return AUTO_LEN
        return AUTO_LEN + (TELEOP_START - AUTO_LEN) * (video_t - (a + AUTO_LEN)) / span

    def video_time(self, match_t: float) -> float:
        if self.source == "video":
            return match_t
        a, b = self._ab()
        if match_t <= AUTO_LEN:
            return match_t + a
        if match_t >= TELEOP_START:
            return match_t + b
        f = (match_t - AUTO_LEN) / (TELEOP_START - AUTO_LEN)
        return (a + AUTO_LEN) + f * ((b + TELEOP_START) - (a + AUTO_LEN))

    def to_json(self) -> dict:
        return {
            "source": self.source,
            "auto_offset_sec": None if self.off_auto is None else round(self.off_auto, 3),
            "teleop_offset_sec": None if self.off_tele is None else round(self.off_tele, 3),
            "votes": {"auto": self.votes_auto, "teleop": self.votes_tele},
        }


def fit_clock(readings: list[tuple[float, Optional[int]]], min_votes: int = 3) -> ClockSync:
    """Fit video->match time from (video_t, clock seconds shown) samples.

    The broadcast clock counts AUTO down from 0:20 and TELEOP from 2:20 and
    shows the ceiling of the time left, so a reading c at video time t puts
    the match time in a 1 s interval. The offset is the value most intervals
    agree on; misreads simply lose the vote. Readings of 0:20 / 2:20 (held
    before a period starts) and 0:00 (held after) carry no timing.
    """
    readings = sorted((t, c) for t, c in readings if c is not None)
    first_tele = next((t for t, c in readings if c > AUTO_LEN), None)
    auto_iv, tele_iv = [], []
    for t, c in readings:
        if c <= 0:
            continue
        if c > AUTO_LEN or (first_tele is not None and t >= first_tele):
            if c >= TELEOP_CLOCK:
                continue
            m_lo = TELEOP_START + (TELEOP_CLOCK - c)          # match_t in [m_lo, m_lo + 1)
            tele_iv.append((t - m_lo - 1, t - m_lo))
        elif c < AUTO_LEN:
            m_lo = AUTO_LEN - c
            auto_iv.append((t - m_lo - 1, t - m_lo))
    oa, va = _best_offset(auto_iv)
    ot, vt = _best_offset(tele_iv)
    if va < min_votes:
        oa, va = None, va
    if vt < min_votes:
        ot, vt = None, vt
    return ClockSync(oa, ot, va, vt)


# ---------------------------------------------------------------------------
# Tracks
# ---------------------------------------------------------------------------

def confirmed_tracks(correction_events: list[dict]) -> dict:
    """BoT-SORT track id -> team, by majority of OCR confirmations."""
    votes: dict = defaultdict(Counter)
    for ev in correction_events:
        if ev.get("track_id") is not None and ev.get("team"):
            votes[ev["track_id"]][str(ev["team"])] += 1
    return {tid: c.most_common(1)[0][0] for tid, c in votes.items()}


def _group_key(rec: dict):
    tid = rec.get("track_id")
    return ("t", tid) if tid is not None else ("m", rec.get("master_id"))


def find_ghosts(records: list[dict], confirmed: dict, fps: float) -> dict:
    """Groups (BoT-SORT tracks) that are not robots -> reason."""
    groups: dict = defaultdict(list)
    for r in records:
        groups[_group_key(r)].append(r)
    ghosts = {}
    for key, recs in groups.items():
        if key[0] == "t" and key[1] in confirmed:
            continue
        if any(r.get("source") == "view2" for r in recs):
            continue          # already tracklets given to a robot (second_view.py)
        frames = [r["frame"] for r in recs]
        life = (max(frames) - min(frames)) / fps
        xs = np.array([r["x_m"] for r in recs])
        ys = np.array([r["y_m"] for r in recs])
        widths = [r["width_m"] for r in recs if r.get("width_m") is not None]
        if widths and len(widths) >= 10 and float(np.median(widths)) < GHOST_MAX_WIDTH_M:
            ghosts[key] = f"narrow ({float(np.median(widths)):.2f} m)"
            continue
        if life >= GHOST_MIN_SEC:
            ext = max(np.percentile(xs, 95) - np.percentile(xs, 5),
                      np.percentile(ys, 95) - np.percentile(ys, 5))
            if ext < GHOST_MAX_EXTENT_M:
                ghosts[key] = f"static for {life:.0f} s (moved {ext:.2f} m)"
    return ghosts


def rescue_parked(ghosts: dict, ghost_recs: dict, by_team: dict, rosters: dict, field) -> dict:
    """Static tracks that are a parked robot: {group key: team}. A static (not narrow) track that lived PARKED_MIN_SEC or more, well
    inside the walls, on a side whose roster has a robot with under PARKED_MAX_COV of the match otherwise, goes to that robot: the
    one its pigeonhole names voted for, or the only one missing on that side. Ambiguous cases stay dropped."""
    def cov(team):
        return len({int(r["_m"] * 10) for r in by_team.get(team, [])}) / (MATCH_LEN * 10)
    out, taken = {}, set()
    cands = []
    for key, reason in ghosts.items():
        rs = ghost_recs.get(key) or []
        if not reason.startswith("static") or not rs:
            continue
        life = max(r["_m"] for r in rs) - min(r["_m"] for r in rs)
        x, y = float(np.median([r["x_m"] for r in rs])), float(np.median([r["y_m"] for r in rs]))
        if life < PARKED_MIN_SEC or not (PARKED_WALL_M <= x <= field.w - PARKED_WALL_M and PARKED_WALL_M <= y <= field.h - PARKED_WALL_M):
            continue
        side = Counter((r.get("master_id") or "").split("_")[0] for r in rs).most_common(1)[0][0]
        cands.append((life, key, side, Counter(str(r["provisional_team"]) for r in rs if r.get("provisional_team"))))
    for life, key, side, votes in sorted(cands, key=lambda c: c[0], reverse=True):
        missing = [t for t in sorted(rosters.get(side, ())) if t not in taken and cov(t) < PARKED_MAX_COV]
        named = [t for t, _ in votes.most_common() if t in missing]
        team = named[0] if named else (missing[0] if len(missing) == 1 else None)
        if team:
            out[key] = team
            taken.add(team)
    return out


def pigeonhole_unnamed(unnamed: dict, by_team: dict, rosters: dict) -> dict:
    """Main-view tracks no name ever reached (no bumper read, no slot name, no provisional team): {master id: team} when a side has
    exactly one such track living UNNAMED_MIN_SEC or more and exactly one roster robot with no main-view sample of its own. That robot
    is the only one it can be: each side has three robots and three slots. 2026-12-16: 8725 in Bosphorus Final 1 shot all match from
    beside the left wall, its bumper never read; its slot red_3 (9522 samples) was skipped and the second view placed 8725 3.4 m away,
    so its balls went to 7632 and 11166 (hand-marked 168.5 FUEL, credited 2)."""
    out = {}
    for side, roster in rosters.items():
        tracks = [m for m, rs in unnamed.items() if m.split("_")[0] == side
                  and max(r["_m"] for r in rs) - min(r["_m"] for r in rs) >= UNNAMED_MIN_SEC]
        missing = [t for t in sorted(roster) if not any(r.get("_id") != "view2" for r in by_team.get(t, []))]
        if len(tracks) == 1 and len(missing) == 1:
            out[tracks[0]] = missing[0]
    return out


def _local_fit(t: np.ndarray, v: np.ndarray, half: float):
    """Local linear fit at every sample: (value, slope)."""
    lo = np.searchsorted(t, t - half, side="left")
    hi = np.searchsorted(t, t + half, side="right")
    c = lambda a: np.concatenate([[0.0], np.cumsum(a)])
    tc = t - t[0]
    St, Stt = c(tc), c(tc * tc)
    Sv, Stv = c(v), c(tc * v)
    k = hi - lo
    st, stt = St[hi] - St[lo], Stt[hi] - Stt[lo]
    sv, stv = Sv[hi] - Sv[lo], Stv[hi] - Stv[lo]
    den = k * stt - st * st
    ok = (k >= 3) & (np.abs(den) > 1e-12)
    slope = np.where(ok, (k * stv - st * sv) / np.where(ok, den, 1.0), 0.0)
    icpt = np.where(ok, (sv - slope * st) / np.maximum(k, 1), v)
    val = np.where(ok, icpt + slope * tc, v)
    return val, slope


def clean_records(
    raw_records: list[dict],
    correction_events: list[dict],
    fps: float,
    clock: Optional[ClockSync] = None,
    field: Optional[Field] = None,
    rosters: Optional[dict] = None,
    parked: bool = True,
) -> tuple[dict, dict, dict]:
    """Raw per-frame records -> (teams, quality, report).

    parked: give a parked robot's static track to it (rescue_parked) instead of dropping it as a ghost. clean_with_view2's first
    pass turns it off, so the second view still sees that robot as missing and fills it from its own view first.

    rosters: {"red": [...], "blue": [...]}. A name from the other alliance is
    refused: BoT-SORT track ids ignore the class, so a red box can inherit a
    blue robot's track id and with it a blue team number.

    teams:   team -> [{frame, time_sec, video_sec, x_m, y_m, speed_mps,
                       vx_mps, vy_mps, course_deg, seg, id}]
    quality: team -> counts and percentages
    report:  ghosts and global counts
    """
    clock = clock or ClockSync(None, None)
    field = field or load_field()
    confirmed = confirmed_tracks(correction_events)

    # 1. match window
    recs = []
    for r in raw_records:
        m = clock.match_time(r["frame"] / fps)
        if 0.0 <= m <= MATCH_LEN:
            recs.append({**r, "_m": m})

    # 3. ghosts (judged before naming, on whole tracks)
    ghosts = find_ghosts(recs, confirmed, fps)
    ghost_recs: dict = defaultdict(list)
    for r in recs:
        if _group_key(r) in ghosts:
            ghost_recs[_group_key(r)].append(r)
    ghost_n = sum(len(v) for v in ghost_recs.values())
    recs = [r for r in recs if _group_key(r) not in ghosts]

    # 2. identity
    master_votes: dict = defaultdict(Counter)
    for r in recs:
        if r.get("track_id") in confirmed and r.get("master_id"):
            master_votes[r["master_id"]][confirmed[r["track_id"]]] += 1
    master_team = {m: c.most_common(1)[0][0] for m, c in master_votes.items()}
    by_team: dict = defaultdict(list)
    rosters = {k: {str(t) for t in v} for k, v in (rosters or {}).items() if v}
    unnamed: dict = defaultdict(list)
    cross = 0
    for r in recs:
        tid, mid = r.get("track_id"), r.get("master_id")
        if r.get("source") == "view2":
            team, src = str(r["provisional_team"]), "view2"
        elif tid in confirmed:
            team, src = confirmed[tid], "ocr"
        elif mid in master_team:
            team, src = master_team[mid], "master"
        elif r.get("provisional_team"):
            team, src = str(r["provisional_team"]), "provisional"
        else:
            if mid and r.get("source") != "view2":
                unnamed[mid].append(r)
            continue
        side = (mid or "").split("_")[0]
        if side in rosters and team not in rosters[side]:
            cross += 1
            continue
        by_team[team].append({**r, "_id": src})

    pigeon = pigeonhole_unnamed(unnamed, by_team, rosters)
    for mid, team in pigeon.items():
        by_team[team].extend({**r, "_id": "pigeonhole"} for r in unnamed[mid])

    parked = rescue_parked(ghosts, ghost_recs, by_team, rosters, field) if parked else {}
    for key, team in parked.items():
        by_team[team].extend({**r, "_id": "parked"} for r in ghost_recs[key])
        ghost_n -= len(ghost_recs[key])
        del ghosts[key]

    teams, quality = {}, {}
    for team, rs in by_team.items():
        q = Counter()
        # 4. outside the field
        kept = []
        for r in rs:
            if field.inside(r["x_m"], r["y_m"], FIELD_MARGIN_M):
                kept.append(r)
            else:
                q["out_of_field"] += 1
        # 5 + 6. one per frame, jump gate, segments
        frames: dict = defaultdict(list)
        for r in kept:
            frames[r["frame"]].append(r)
        out, seg = [], 0
        last = None          # last accepted record
        prev_m = None        # match time of the last record seen (accepted or not)
        reject_since = None
        for f in sorted(frames):
            cands = frames[f]
            if len(cands) > 1:
                q["duplicates"] += len(cands) - 1
            if last is None:
                cand = min(cands, key=lambda r: ID_RANK[r["_id"]])
            else:
                cand = min(cands, key=lambda r: (ID_RANK[r["_id"]],
                           math.hypot(r["x_m"] - last["x_m"], r["y_m"] - last["y_m"])))
            gap = prev_m is not None and cand["_m"] - prev_m > GAP_SPLIT_SEC
            prev_m = cand["_m"]
            if last is not None:
                dt = cand["_m"] - last["_m"]
                d = math.hypot(cand["x_m"] - last["x_m"], cand["y_m"] - last["y_m"])
                if gap:
                    seg += 1
                    reject_since = None
                elif d > V_MAX * dt + JUMP_SLACK_M:
                    if reject_since is None:
                        reject_since = cand["_m"]
                    if cand["_m"] - reject_since < RESET_AFTER_SEC:
                        q["jumps"] += 1
                        continue
                    seg += 1          # the jump persisted: a new segment from here
                    q["handovers"] += 1
                reject_since = None
            out.append({**cand, "_seg": seg})
            last = cand
        # 7. local linear fit per segment
        result = []
        by_seg: dict = defaultdict(list)
        for r in out:
            by_seg[r["_seg"]].append(r)
        for s, rs2 in sorted(by_seg.items()):
            t = np.array([r["_m"] for r in rs2])
            x, vx = _local_fit(t, np.array([r["x_m"] for r in rs2]), FIT_HALF_SEC)
            y, vy = _local_fit(t, np.array([r["y_m"] for r in rs2]), FIT_HALF_SEC)
            for i, r in enumerate(rs2):
                sp = float(math.hypot(vx[i], vy[i]))
                result.append({
                    "frame": r["frame"],
                    "time_sec": round(float(t[i]), 3),
                    "video_sec": round(r["frame"] / fps, 3),
                    "x_m": round(float(x[i]), 3),
                    "y_m": round(float(y[i]), 3),
                    "speed_mps": round(sp, 2),
                    "vx_mps": round(float(vx[i]), 2),
                    "vy_mps": round(float(vy[i]), 2),
                    "course_deg": round(math.degrees(math.atan2(vy[i], vx[i])), 1)
                    if sp >= COURSE_MIN_SPEED else None,
                    "seg": s,
                    "id": r["_id"],
                })
        teams[team] = result
        ids = Counter(r["id"] for r in result)
        quality[team] = {
            "samples": len(result),
            # share of the match's 0.1 s steps with a sample (the second view runs at 10-20 Hz)
            "coverage_pct": round(100.0 * len({int(r["time_sec"] * 10) for r in result})
                                  / (MATCH_LEN * 10), 1),
            "segments": len(by_seg),
            "id_ocr_pct": round(100.0 * ids["ocr"] / len(result), 1) if result else 0.0,
            "id_provisional_pct": round(100.0 * ids["provisional"] / len(result), 1) if result else 0.0,
            "view2_pct": round(100.0 * ids["view2"] / len(result), 1) if result else 0.0,
            "parked_pct": round(100.0 * ids["parked"] / len(result), 1) if result else 0.0,
            "pigeonhole_pct": round(100.0 * ids["pigeonhole"] / len(result), 1) if result else 0.0,
            "dropped_duplicates": q["duplicates"],
            "dropped_jumps": q["jumps"],
            "dropped_out_of_field": q["out_of_field"],
            "handovers": q["handovers"],
        }
    report = {
        "pigeonhole_tracks": [{"master": m, "team": t, "samples": len(unnamed[m])} for m, t in pigeon.items()],
        "ghost_tracks": [{"track": list(k), "reason": v} for k, v in ghosts.items()],
        "ghost_samples_dropped": ghost_n,
        "parked_tracks": [{"track": list(k), "team": t} for k, t in parked.items()],
        "cross_alliance_names_dropped": cross,
        "confirmed_tracks": len(confirmed),
    }
    return teams, quality, report


def clean_with_view2(raw_records: list[dict], correction_events: list[dict], fps: float,
                     clock: ClockSync, field: Field, rosters: dict,
                     view2_frames: Optional[list] = None, view2_cfg: Optional[dict] = None):
    """clean_records, then (if the video has a second view) a second pass with
    the second view's tracklets filling what the main view missed."""
    if not view2_frames or not view2_cfg:
        return clean_records(raw_records, correction_events, fps, clock, field, rosters)
    teams, quality, report = clean_records(raw_records, correction_events, fps, clock, field, rosters, parked=False)
    import second_view
    cfg = {**view2_cfg, "halves": [{**h, "H": np.asarray(h["H"], dtype=float)} for h in view2_cfg["halves"]]}
    alliance_of = {str(t): a for a in ("red", "blue") for t in rosters.get(a, [])}
    m0, m1 = clock.video_time(0.0) * fps, clock.video_time(MATCH_LEN) * fps
    frames = [f for f in view2_frames if m0 <= f["frame"] <= m1]
    extra, v2 = second_view.merge_records(frames, cfg, teams, alliance_of, fps, field)
    teams, quality, report = clean_records(raw_records + extra, correction_events, fps, clock, field, rosters)
    report["view2"] = v2
    return teams, quality, report


# ---------------------------------------------------------------------------
# Re-run on a saved raw file
# ---------------------------------------------------------------------------

def reproject(records: list[dict], M, mode: str) -> list[dict]:
    """Recompute x_m / y_m from each record's box with another ground method."""
    from homography import box_point
    out = []
    for r in records:
        if r.get("box"):
            x, y = box_point(M, r["box"], mode)
            r = {**r, "x_m": round(x, 3), "y_m": round(y, 3)}
        out.append(r)
    return out


def legacy_raw_to_wpilib(raw: dict) -> dict:
    """A raw file written before 2026-12-11 (near guardrail at y = 0) -> the field file's frame (y mirrored)."""
    if raw.get("frame") == "wpilib":
        return raw
    h = float((raw.get("field_dimensions_m") or {}).get("width") or 8.069)
    R = np.array([[1.0, 0, 0], [0, -1.0, h], [0, 0, 1.0]])
    for r in raw.get("records", []):
        r["y_m"] = round(h - r["y_m"], 3)
    if raw.get("homography"):
        raw["homography"] = (R @ np.array(raw["homography"])).tolist()
    cfg = raw.get("view2_config")
    if cfg and cfg.get("frame") != "wpilib":
        for half in cfg["halves"]:
            half["H"] = (R @ np.array(half["H"])).tolist()
        cfg["frame"] = "wpilib"
    raw["frame"] = "wpilib"
    return raw


def reclean_file(raw_path: Path, out_path: Optional[Path] = None,
                 ground: Optional[str] = None) -> Path:
    """Rebuild telemetry_<key>.json from raw_tracks_<key>.json without inference.

    ground: recompute positions from the saved boxes ("ground" or "body70");
    None keeps the positions the run wrote.
    """
    raw = legacy_raw_to_wpilib(json.loads(Path(raw_path).read_text()))
    if ground and ground != raw.get("ground_mode") and raw.get("homography"):
        raw["records"] = reproject(raw["records"], np.array(raw["homography"]), ground)
        raw["ground_mode"] = ground
    field = load_field(raw.get("field_id", DEFAULT_FIELD_ID))
    clock = ClockSync(raw["clock"].get("auto_offset_sec"), raw["clock"].get("teleop_offset_sec"))
    teams, quality, report = clean_with_view2(
        raw["records"], raw["correction_events"], raw["fps"], clock, field,
        {"red": raw.get("red_teams", []), "blue": raw.get("blue_teams", [])},
        raw.get("view2_frames"), raw.get("view2_config"))
    meta = {k: v for k, v in raw.items() if k not in ("records", "view2_frames", "scoreboard_readings")}
    out = build_telemetry(meta, teams, quality, report, clock, field)
    add_game_events(out, raw.get("scoreboard_readings", []), clock, field)
    out_path = Path(out_path) if out_path else Path(raw_path).with_name(
        Path(raw_path).name.replace("raw_tracks_", "telemetry_"))
    out_path.write_text(json.dumps(out, indent=1))
    return out_path


def add_game_events(out: dict, board_readings: list, clock: ClockSync, field: Field) -> dict:
    """Scoreboard timeline, FUEL events and the per-robot shot estimate (P2)."""
    if not board_readings:
        return out
    import scoreboard
    import shots
    tl = scoreboard.build_timeline(board_readings, clock.match_time)
    events = scoreboard.fuel_events(tl)
    alliance_of = {str(t): "red" for t in out.get("red_teams", [])}
    alliance_of.update({str(t): "blue" for t in out.get("blue_teams", [])})
    out["scoreboard"] = tl
    out["scoreboard_final"] = scoreboard.summary(tl)
    out["fuel_events"] = events
    out["shots"] = shots.attribute(events, out["teams"], alliance_of, field)
    return out


def build_telemetry(meta: dict, teams: dict, quality: dict, report: dict,
                    clock: ClockSync, field: Field) -> dict:
    return {
        "telemetry_version": 2,
        "match_key": meta.get("match_key"),
        "event_key": meta.get("event_key"),
        "fps": meta.get("fps"),
        "roster_source": meta.get("roster_source"),
        "red_teams": meta.get("red_teams", []),
        "blue_teams": meta.get("blue_teams", []),
        "processed_at": meta.get("processed_at"),
        "field_id": field.id,
        "frame": "wpilib",          # the field file's frame (robot_gym's); see homography.py
        "field_dimensions_m": {"length": field.w, "width": field.h},
        "time_base": "match" if clock.source == "scoreboard" else "video",
        "ground_mode": meta.get("ground_mode"),
        "camera_check": meta.get("camera_check"),
        "clock": clock.to_json(),
        "teams": teams,
        "quality": quality,
        "cleaning": report,
        "correction_events": meta.get("correction_events", []),
    }


if __name__ == "__main__":
    import argparse
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    ap = argparse.ArgumentParser(description="Rebuild telemetry from raw_tracks files")
    ap.add_argument("raw", nargs="+")
    ap.add_argument("--ground", choices=["ground", "body70"], default=None,
                    help="recompute positions from the boxes with this method")
    ap.add_argument("--out", default=None, help="output path (one raw file only)")
    a = ap.parse_args()
    for p in a.raw:
        print("wrote", reclean_file(Path(p), a.out, a.ground))
