"""scout_site.py — the scout files as one web page: a page per team and per match (2026-12-17).

    python src/scout_site.py outputs/*/scout_*.json [--out outputs/scout_site/index.html]

Every number comes from the "ordinate2d-scout" files (export_scout.py). This script only adds them up across matches and draws them:
  * per team: FUEL per match (all of it and in AUTO), role, speed, cycles, zones, routes; its AUTO paths, where it was when its FUEL
    went in (shooting spots), and where it spent the match (a heat map), every match drawn from the robot's own side (red turned 180°);
  * per match: the score, each robot's line, the six AUTO paths and both alliances' FUEL over time.
Season numbers (every 2026 Turkish regional: matches, wins, climbs, FUEL and OPR ratings) and a match predictor come from The Blue
Alliance's results (tba_results.py, predict.py), with the predictor's backtest. What is not detected (a shooter's kind unless the team
marked it) says so on the page. The accuracy notes are the hand-mark
checks recorded in RobotDetector's docs and Ordinate 2D's changelog.

The page is one HTML file with its data inside: open it from disk, or publish it as it is. Routes: #team-<number>, #match-<key>,
#predict, #season.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path(__file__).resolve().parent / "scout_site_template.html"
HEAT_CELL = 0.5          # m: heat map cell
FLIGHT_S = 1.0            # s: a shot's flight into the hub (the robot's place this long before the ball went in)
SPOT_CELL = 0.4           # m: shots from within one cell drawn as one circle
SPOT_WINDOW = (-3.0, -0.3)   # s before a counter rise: where the robot was when its FUEL went in (shots.WINDOW)

ACCURACY = [
    ("Where it drives, speed, zones, routes", "Good", "Tracked 49–100 % of each match (coverage per match below). Positions within about 0.1–0.3 m."),
    ("FUEL per robot", "Fair", "The alliance's FUEL is the score board's (exact); the split between its robots matches hand marks 77–81 % "
     "rise by rise and 86–91 % for match totals (2 matches marked)."),
    ("AUTO path and AUTO FUEL", "Fair", "Same tracking; a robot hidden at the start has no start spot. A start on the other half is flagged: "
     "it is another robot's track."),
    ("Shooting spots", "Approximate", "Where the robot was in the 3 s before each FUEL it was credited with."),
    ("Role", "Fair", "Written rules; 10 of 11 hand-marked robots agreed."),
    ("Climb", "Exact (field)", "From the field system's record of each driver station's TOWER level (The Blue Alliance), not from video."),
    ("Season numbers and predictions", "Fair", "From every 2026 Turkish regional's results (The Blue Alliance). FUEL is counted per alliance, "
     "so a robot's FUEL rating is a share worked out over its matches; the prediction's backtest is on the page."),
    ("Shooter kind", "Only if marked", "Turret or fixed only when the team marked it; not detected from video."),
]


def _mirror(alliance, x, y, w, h):
    return (x, y) if alliance == "blue" else (w - x, h - y)


def _r(v, n=2):
    return None if v is None else round(float(v), n)


def match_view(sc: dict, field: dict, balls: list | None = None) -> dict:
    w, h = field["w"], field["h"]
    teams = sc["teams"]
    frames = sc["frames"]
    dt = sc.get("dt", 0.1)
    out = {"key": sc.get("match_key"), "event": sc.get("event_key"), "result": sc.get("result") or {}, "robots": [], "fuel": []}
    for k in range(0, len(frames), int(round(1.0 / dt))):
        f = frames[k]
        out["fuel"].append([f["t"], f["f"][0], f["f"][1]])
    for i, t in enumerate(teams):
        p, a, au = t.get("profile") or {}, t["alliance"], t.get("auto") or {}
        roles = t.get("roles") or {}
        # where it shot from: each tracked ball credited to it (track_credit), the robot's place FLIGHT_S before the ball went in;
        # without that file, its place in the 3 s before each counter rise it was credited with (smeared along its path)
        spots, spots_from = [], "rises"
        if balls is not None:
            spots_from = "balls"
            cells = defaultdict(float)
            for b in balls:
                c = (b.get("share") or {}).get(str(t["team"]), 0.0)
                if c <= 0:
                    continue
                k = int(round((b["t"] - FLIGHT_S) / dt))
                q = frames[k]["r"][i] if 0 <= k < len(frames) else None
                if q:
                    mx, my = _mirror(a, q[0], q[1], w, h)
                    cells[(round(mx / SPOT_CELL), round(my / SPOT_CELL))] += c
            spots = [[_r(cx * SPOT_CELL), _r(cy * SPOT_CELL), _r(n, 1)] for (cx, cy), n in cells.items()]
        for e in (sc.get("events", []) if balls is None else []):
            c = (e.get("credit") or {}).get(str(t["team"]), 0.0)
            if c < 0.25:
                continue
            k0, k1 = int(round((e["t"] + SPOT_WINDOW[0]) / dt)), int(round((e["t"] + SPOT_WINDOW[1]) / dt))
            pts = [frames[k]["r"][i] for k in range(max(0, k0), min(len(frames), k1 + 1)) if frames[k]["r"][i]]
            if pts:
                x = sum(q[0] for q in pts) / len(pts); y = sum(q[1] for q in pts) / len(pts)
                mx, my = _mirror(a, x, y, w, h)
                spots.append([_r(mx), _r(my), _r(c, 1)])
        heat = defaultdict(int)
        for f in frames:
            q = f["r"][i]
            if q:
                mx, my = _mirror(a, q[0], q[1], w, h)
                heat[(int(mx // HEAT_CELL), int(my // HEAT_CELL))] += 1
        path = [[pt[0], *(_r(v) for v in _mirror(a, pt[1], pt[2], w, h))] for pt in au.get("path") or []]
        out["robots"].append({
            "team": str(t["team"]), "alliance": a,
            "fuel": _r(p.get("fuel_est"), 1), "auto_fuel": au.get("fuel"),
            "role": roles.get("role") or (t.get("role") or {}).get("role"), "secondary": roles.get("secondary"),
            "idle_from": roles.get("idle_from"), "why": (t.get("role") or {}).get("why"),
            "top_speed": p.get("top_speed_mps"), "accel": p.get("accel_mps2"), "cycles": p.get("cycles"),
            "cycle_sec": p.get("cycle_sec_median"), "zones": p.get("zone_pct"), "routes": p.get("routes"),
            "coverage": (t.get("quality") or {}).get("coverage_pct"), "named_pct": (t.get("quality") or {}).get("id_ocr_pct"),
            "shooter": (t.get("shooter") or {}).get("kind"),
            "auto": {"start_side": au.get("start_side"), "distance": au.get("distance_m"), "furthest": au.get("furthest_zone"),
                     "crossings": au.get("crossings"), "coverage": au.get("coverage"), "suspect": au.get("start_suspect"),
                     "hidden": bool(au.get("start_hidden")),
                     "path": path},
            "spots": spots, "spots_from": spots_from, "heat": [[x, y, n] for (x, y), n in heat.items()],
        })
    return out


def season() -> dict | None:
    """Every team's season numbers from the cached TBA results (tba_results.py), the predictor's ratings at the end of the season,
    and its backtest; None when nothing is cached."""
    import predict as P
    import tba_results as T
    events = T.load()
    if not events:
        return None
    opr, parts = P.Opr(), P.Parts()
    rec = defaultdict(lambda: {"events": [], "played": 0, "won": 0, "fuel": [], "auto_l1": 0, "end": {"Level1": 0, "Level2": 0, "Level3": 0}})
    for e, m in P.ordered(events):
        opr.update(m); parts.update(m)
        for c, o in (("red", "blue"), ("blue", "red")):
            al = m[c]
            for i, t in enumerate(al["teams"]):
                r = rec[t]
                if e not in r["events"]:
                    r["events"].append(e)
                r["played"] += 1
                r["won"] += m["winner"] == c
                r["fuel"].append(al["fuel"])
                r["auto_l1"] += al["tower_auto"][i] == "Level1"
                lv = al["tower_end"][i]
                if lv in r["end"]:
                    r["end"][lv] += 1
    teams = {}
    for t, r in rec.items():
        teams[t] = {"events": r["events"], "played": r["played"], "won": r["won"], "alliance_fuel": round(sum(r["fuel"]) / len(r["fuel"]), 1),
                    "auto_l1": r["auto_l1"], "end": r["end"], "opr": round(float(opr.x[opr.idx[t]]), 1),
                    "fuel_rating": round(parts._f(t), 1), "tower_rating": round(parts._t(t), 1)}
    first, second = P.halves(events)
    sig = P.sigmas(events)
    bt, _ = P.backtest([P.Opr(), P.Parts(), P.Blend()], events, set(second), sig)
    return {"teams": teams, "events": {e: d["name"] for e, d in events.items()},
            "model": {"opr_mean": round(float(opr.mean), 1), "fuel_mean": round(parts.sum_f / parts.n_f, 1),
                      "tower_mean": round(parts.sum_t / parts.n_t, 1), "foul_mean": round(parts.sum_foul / parts.n_foul, 1),
                      "sigma": sig["blend"]},
            "backtest": {"tuned_on": [events[e]["name"] for e in first], "tested_on": [events[e]["name"] for e in second], "models": bt}}


ALIASES = {"bosphorus": "2026tuis2", "youtube_w4VFZhjdEAE": "2026tuis4_sf9m1"}   # the names used before the batch runner (TBA lists that video for sf9)


def tba_key(key: str) -> str:
    """The TBA match key of a scout file's match key (bosphorus_qm30 -> 2026tuis2_qm30, bosphorus_sf5 -> 2026tuis2_sf5m1)."""
    if key in ALIASES:
        return ALIASES[key]
    ev, _, rest = key.partition("_")
    ev = ALIASES.get(ev, ev)
    m = re.fullmatch(r"sf(\d+)", rest)
    if m:
        rest = f"sf{m.group(1)}m1"
    m = re.fullmatch(r"f(\d+)", rest)
    if m:
        rest = f"f1m{m.group(1)}"
    return f"{ev}_{rest}"


def field_results() -> dict:
    """{TBA match key: the field's score and FUEL per alliance}."""
    import tba_results as T
    out = {}
    for d in T.load().values():
        for m in d["matches"]:
            out[m["key"]] = {a: {"score": m[a]["score"], "fuel": m[a]["fuel"], "teams": m[a]["teams"]} for a in ("blue", "red")}
    return out


def build(paths: list[str]) -> dict:
    field = json.loads((ROOT / "config" / "fields" / "2026-welded.json").read_text())
    matches = []
    fres = field_results()
    for p in paths:
        sc = json.loads(Path(p).read_text())
        if sc.get("format") != "ordinate2d-scout":
            continue
        tc = Path(p).with_name(Path(p).name.replace("scout_", "track_credit_"))
        balls = json.loads(tc.read_text()).get("credited") if tc.exists() else None
        mv = match_view(sc, field, balls)
        mv["field"] = fres.get(tba_key(mv["key"]))
        matches.append(mv)
    keys = [m["key"] for m in matches]
    if len(set(keys)) != len(keys):
        raise SystemExit(f"the same match twice: {keys}")
    teams = defaultdict(list)
    for m in matches:
        for r in m["robots"]:
            teams[r["team"]].append(m["key"])
    elems = [{"name": e["name"], "kind": e["kind"], "x0": e["x0"], "x1": e["x1"], "y0": e["y0"], "y1": e["y1"]}
             for e in field["elements"] if e["name"] in ("Hub", "Bump", "Trench leg", "Tower floor plate", "Depot")]
    return {"field": {"w": field["w"], "h": field["h"], "elements": elems, "lines": field["lines"], "cell": HEAT_CELL},
            "matches": matches, "teams": dict(teams), "accuracy": ACCURACY, "season": season()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("scouts", nargs="+")
    ap.add_argument("--out", default=str(ROOT / "outputs" / "scout_site" / "index.html"))
    a = ap.parse_args(argv)
    data = build(a.scouts)
    html = TEMPLATE.read_text().replace("/*DATA*/null", json.dumps(data, separators=(",", ":")))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    print(f"{out}: {len(data['matches'])} matches, {len(data['teams'])} teams, {len(html) // 1024} KB")


if __name__ == "__main__":
    main()
