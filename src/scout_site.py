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
SPOT_UNSURE_MPS = 1.5    # m/s: a ball split between robots while this one drove faster is left off the shot map (place unknown)
SPOT_WINDOW = (-3.0, -0.3)   # s before a counter rise: where the robot was when its FUEL went in (shots.WINDOW)

ACCURACY = [
    ("Where it drives, speed, zones, routes", "Good", "Tracked 49–100 % of each match (\"Tracked\" per match). Positions within about 0.1–0.3 m. "
     "Top speed is the 95th percentile of its speed, so a tracking jump does not set it."),
    ("FUEL per robot", "Fair", "Each alliance's FUEL in each period (AUTO, transition, the four shifts, end game) is the field's exact count. "
     "How it is split between the three robots comes from the video: 77–81 % right rise by rise and 86–91 % for match totals "
     "against hand marks (2 matches marked)."),
    ("Shots and range", "Fair", "One dot per tracked ball that went in, where the robot was 1 s before (the flight); its distance is to the "
     "hub's centre. Not every ball is tracked (about 80 %), so count FUEL from the FUEL numbers, not the dots."),
    ("AUTO path", "Fair", "Same tracking. A robot hidden under its trench at the start gets its start inferred from its starting line "
     "(dashed); one first seen later has no start circle. A start on the other half is another robot's track and is not drawn."),
    ("Role", "Fair", "Written rules over 10 s stretches; 10 of 11 hand-marked robots agreed."),
    ("Climb, record, season ratings", "Exact / worked out", "Climbs and match results are the field's record (The Blue Alliance). "
     "FUEL rating and OPR are worked out: the field counts FUEL per alliance, not per robot."),
    ("Ratings 1–20", "Relative", "Each attribute ranked against every team with that number: video attributes against the robots read "
     "from video, season attributes against all teams at the Turkish regionals. 20 is the best of them, not a fixed standard. "
     "Climbing is rated against the best climber instead (most teams never climbed, so a rank would put one climb near the top)."),
    ("Shooter kind", "Only if marked", "Turret or fixed only when the team marked it; not detected from video."),
]


def _mirror(alliance, x, y, w, h):
    return (x, y) if alliance == "blue" else (w - x, h - y)


def _r(v, n=2):
    return None if v is None else round(float(v), n)


PERIODS = ["AUTO", "Transition", "Shift 1", "Shift 2", "Shift 3", "Shift 4", "End game"]   # the field's FUEL periods (TBA hubScore)
PERIOD_START = [0.0, 23.0, 33.0, 58.0, 83.0, 108.0, 133.0]   # match seconds; AUTO counts until TELEOP starts (balls still in the air)
HUB_OWN = (4.62559, 4.0345)     # m: the blue hub's centre (every robot is drawn from blue's side)
MOVING_MPS = 0.5                # a shot taken faster than this counts as on the move


def _period(sc, ai, t):
    """The field period a counter rise at t belongs to. A rise while the board shows the alliance's hub off is a ball the field
    counted for the shift beside it (it fell in during the grace or the counter lagged): the nearer one. Measured on the six matches
    against the field's per-period counts: off by 183 FUEL of 1651 before, 75 after."""
    i = max(j for j in range(7) if t >= PERIOD_START[j])
    if 2 <= i <= 5:
        frames = sc["frames"]
        k = min(max(int(t / sc.get("dt", 0.1)), 0), len(frames) - 1)
        if not frames[k]["a"][ai]:
            i = i - 1 if t - PERIOD_START[i] < PERIOD_START[i + 1] - t else i + 1
    return i


def _speed(frames, i, k, dt):
    """Robot i's speed around frame k (over 0.6 s), or None."""
    a, b = frames[max(k - 3, 0)]["r"][i], frames[min(k + 3, len(frames) - 1)]["r"][i]
    if not a or not b:
        return None
    return math.hypot(b[0] - a[0], b[1] - a[1]) / (6 * dt)


def match_view(sc: dict, field: dict, balls: list | None = None, fm: dict | None = None) -> dict:
    """One match for the site. fm: the field's record of the match (TBA, tba_results): when given, each robot's FUEL is its share of
    its alliance's FUEL in each period (from the video's credits) times the field's exact count for that period."""
    w, h = field["w"], field["h"]
    teams = sc["teams"]
    frames = sc["frames"]
    dt = sc.get("dt", 0.1)
    out = {"key": sc.get("match_key"), "event": sc.get("event_key"), "result": sc.get("result") or {}, "robots": [], "fuel": []}
    for k in range(0, len(frames), int(round(1.0 / dt))):
        f = frames[k]
        out["fuel"].append([f["t"], f["f"][0], f["f"][1]])
    # FUEL per robot per period: the video's credits, then scaled to the field's count of that alliance and period
    vid = {str(t["team"]): [0.0] * 7 for t in teams}
    al_vid = {"blue": [0.0] * 7, "red": [0.0] * 7}
    for e in sc.get("events", []):
        if e.get("kind") != "fuel":
            continue
        ai = 0 if e["alliance"] == "blue" else 1
        i = _period(sc, ai, e["t"])
        al_vid[e["alliance"]][i] += e["delta"]
        for tm, c in (e.get("credit") or {}).items():    # credit: FUEL given to each robot (sums to delta)
            if tm in vid:
                vid[tm][i] += c
    al_cred = {a: [sum(vid[str(t["team"])][i] for t in teams if t["alliance"] == a) for i in range(7)] for a in ("blue", "red")}
    per = {}
    for t in teams:
        tm, a = str(t["team"]), t["alliance"]
        tot_al = sum(al_cred[a]) or 1.0
        share = sum(vid[tm]) / tot_al                       # its share of the alliance's video FUEL, for periods the video missed
        fp = (fm or {}).get(a, {}).get("fuel_by_period")
        if fp and all(v is not None for v in fp):
            per[tm] = [_r(fp[i] * (vid[tm][i] / al_cred[a][i] if al_cred[a][i] else share), 1) for i in range(7)]
        else:
            per[tm] = [_r(v, 1) for v in vid[tm]]
    hub = {}
    if fm:
        for a in ("blue", "red"):
            for j, tm in enumerate(fm[a]["teams"]):
                hub[tm] = (fm[a]["tower_auto"][j], fm[a]["tower_end"][j])
    for i, t in enumerate(teams):
        tm = str(t["team"])
        p, a, au = t.get("profile") or {}, t["alliance"], t.get("auto") or {}
        roles, q = t.get("roles") or {}, t.get("quality") or {}
        # its shots: each tracked ball credited to it (track_credit), the robot's place FLIGHT_S before the ball went in, its distance
        # to the hub centre and its speed then; without that file, its place in the 3 s before each counter rise it was credited with
        shots, spots_from = [], "rises"
        if balls is not None:
            spots_from = "balls"
            for b in balls:
                c = (b.get("share") or {}).get(tm, 0.0)
                if c <= 0:
                    continue
                k = int(round((b["t"] - FLIGHT_S) / dt))
                r = frames[k]["r"][i] if 0 <= k < len(frames) else None
                if not r:
                    continue
                mx, my = _mirror(a, r[0], r[1], w, h)
                sp = _speed(frames, i, k, dt)
                if c < 1.0 and sp is not None and sp > SPOT_UNSURE_MPS:
                    continue  # its FUEL still counts; only the dot is dropped
                shots.append([_r(mx), _r(my), _r(math.hypot(mx - HUB_OWN[0], my - HUB_OWN[1])), _r(sp), _period(sc, 0 if a == "blue" else 1, b["t"]), _r(c)])
        else:
            for e in sc.get("events", []):
                c = (e.get("credit") or {}).get(tm, 0.0)
                if c < 0.25:
                    continue
                k0, k1 = int(round((e["t"] + SPOT_WINDOW[0]) / dt)), int(round((e["t"] + SPOT_WINDOW[1]) / dt))
                pts = [frames[k]["r"][i] for k in range(max(0, k0), min(len(frames), k1 + 1)) if frames[k]["r"][i]]
                if pts:
                    x = sum(q2[0] for q2 in pts) / len(pts); y = sum(q2[1] for q2 in pts) / len(pts)
                    mx, my = _mirror(a, x, y, w, h)
                    shots.append([_r(mx), _r(my), _r(math.hypot(mx - HUB_OWN[0], my - HUB_OWN[1])), None, _period(sc, 0 if a == "blue" else 1, e["t"]), _r(c)])
        heat = defaultdict(int)
        for f in frames:
            r = f["r"][i]
            if r:
                mx, my = _mirror(a, r[0], r[1], w, h)
                heat[(int(mx // HEAT_CELL), int(my // HEAT_CELL))] += 1
        path = [[pt[0], *(_r(v) for v in _mirror(a, pt[1], pt[2], w, h))] for pt in au.get("path") or []]
        ta, te = hub.get(tm, (None, None))
        out["robots"].append({
            "team": tm, "alliance": a,
            "fuel": _r(sum(per[tm]), 1), "fuel_video": _r(p.get("fuel_est"), 1), "auto_fuel": per[tm][0], "periods": per[tm],
            "exact_alliance": bool(fm), "tower_auto": ta, "tower_end": te,
            "role": roles.get("role") or (t.get("role") or {}).get("role"), "secondary": roles.get("secondary"),
            "role_shares": roles.get("shares"), "idle_from": roles.get("idle_from"), "why": (t.get("role") or {}).get("why"),
            "timeline": [[w_["t0"], w_["t1"], w_["role"]] for w_ in roles.get("timeline") or []],
            "top_speed": p.get("top_speed_mps"), "accel": p.get("accel_mps2"), "moving": p.get("moving_pct"),
            "cycles": p.get("cycles"), "cycle_sec": p.get("cycle_sec_median"), "zones": p.get("zone_pct"),
            "zones_on": p.get("zone_pct_own_hub_active"), "opp_on": p.get("opp_zone_pct_their_hub_active"),
            "opp_off": p.get("opp_zone_pct_their_hub_inactive"), "routes": p.get("routes"),
            "coverage": q.get("coverage_pct"), "named_pct": q.get("id_ocr_pct"), "view2": q.get("view2_pct"),
            "observed": p.get("observed_sec"),
            "shooter": (t.get("shooter") or {}).get("kind"),
            "auto": {"start_side": au.get("start_side"), "distance": au.get("distance_m"), "furthest": au.get("furthest_zone"),
                     "crossings": au.get("crossings"), "coverage": au.get("coverage"), "suspect": au.get("start_suspect"),
                     "hidden": bool(au.get("start_hidden")), "path": path},
            "shots": shots, "spots_from": spots_from, "heat": [[x, y, n] for (x, y), n in heat.items()],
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
    ms = []      # every match, compact: [key, event, level, red teams, blue teams, red score, blue score, red FUEL, blue FUEL,
    #              red AUTO towers, red end towers, blue AUTO towers, blue end towers, winner]
    lv = {"Level1": 1, "Level2": 2, "Level3": 3}
    for e, m in P.ordered(events):
        r, b = m["red"], m["blue"]
        ms.append([m["key"], e, m["level"], r["teams"], b["teams"], r["score"], b["score"], r["fuel"], b["fuel"],
                   [lv.get(x, 0) for x in r["tower_auto"]], [lv.get(x, 0) for x in r["tower_end"]],
                   [lv.get(x, 0) for x in b["tower_auto"]], [lv.get(x, 0) for x in b["tower_end"]], m["winner"]])
    return {"teams": teams, "events": {e: d["name"] for e, d in events.items()}, "matches": ms, "info": T.teams(list(events)),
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
    """{TBA match key: the field's record of the match (tba_results)}."""
    import tba_results as T
    return {m["key"]: m for d in T.load().values() for m in d["matches"]}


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
        fm = fres.get(tba_key(sc.get("match_key", "")))
        if fm and {str(t["team"]) for t in sc["teams"]} != set(fm["red"]["teams"]) | set(fm["blue"]["teams"]):
            print(f"  {p}: the teams differ from the field's record of {fm['key']}: not scaled to it")
            fm = None
        mv = match_view(sc, field, balls, fm)
        mv["tba"] = fm["key"] if fm else None
        mv["field"] = {a: {"score": fm[a]["score"], "fuel": fm[a]["fuel"], "teams": fm[a]["teams"], "periods": fm[a]["fuel_by_period"],
                           "fouls": fm[a]["foul_points"], "tower": fm[a]["tower_points"]} for a in ("blue", "red")} if fm else None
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
    return {"field": {"w": field["w"], "h": field["h"], "elements": elems, "lines": field["lines"], "cell": HEAT_CELL, "hub": HUB_OWN},
            "periods": PERIODS, "built": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M"),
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
