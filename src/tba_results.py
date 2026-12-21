"""Match results from The Blue Alliance, cached in data/tba/<event>.json (2026-12-18).

Each match keeps what predictions and the scout site need: the teams, the score, the FUEL counted by the field per period (auto,
transition, the four shifts, end game), each robot's TOWER level in AUTO and at the end, foul points, and the times. TOWER levels are
per robot (FMS records them per driver station), so a robot's climbing is known exactly; FUEL is known per alliance only.

    python src/tba_results.py [EVENT ...]       # default: the 2026 Turkish regionals; fetches the ones not cached (--refresh: all)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import requests

from api_fetch import get_tba_auth_key

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "tba"
TURKEY_2026 = ["2026tuis", "2026tuis2", "2026tuis3", "2026tuis4", "2026tuis5", "2026tuhc", "2026tuak", "2026tuak2"]

# Game manual 6.5, table 63: TOWER points per robot
TOWER_AUTO = {"Level1": 15}
TOWER_END = {"Level1": 10, "Level2": 20, "Level3": 30}


def _get(path, key):
    r = requests.get(f"https://www.thebluealliance.com/api/v3/{path}", headers={"X-TBA-Auth-Key": key}, timeout=30)
    r.raise_for_status()
    return r.json()


def _alliance(a, b):
    teams = [t[3:] for t in a["team_keys"]]
    out = {"teams": teams, "score": a["score"], "dq": [t[3:] for t in a.get("dq_team_keys", [])],
           "surrogates": [t[3:] for t in a.get("surrogate_team_keys", [])]}
    if b:
        h = b.get("hubScore") or {}
        out.update({
            "fuel": h.get("totalCount"), "fuel_auto": h.get("autoCount"), "fuel_teleop": h.get("teleopCount"),
            "fuel_by_period": [h.get(k) for k in ("autoCount", "transitionCount", "shift1Count", "shift2Count", "shift3Count",
                                                  "shift4Count", "endgameCount")],
            "tower_auto": [b.get(f"autoTowerRobot{i}") for i in (1, 2, 3)],
            "tower_end": [b.get(f"endGameTowerRobot{i}") for i in (1, 2, 3)],
            "tower_points": b.get("totalTowerPoints"), "foul_points": b.get("foulPoints"), "rp": b.get("rp"),
        })
    return out


def fetch(event, key):
    info = _get(f"event/{event}/simple", key)
    ms = []
    for m in _get(f"event/{event}/matches", key):
        if m["alliances"]["red"]["score"] is None or m["alliances"]["red"]["score"] < 0:
            continue                                     # not played
        sb = m.get("score_breakdown") or {}
        ms.append({"key": m["key"], "level": m["comp_level"], "set": m["set_number"], "number": m["match_number"],
                   "time": m.get("actual_time") or m.get("time"), "winner": m.get("winning_alliance") or "",
                   "red": _alliance(m["alliances"]["red"], sb.get("red")),
                   "blue": _alliance(m["alliances"]["blue"], sb.get("blue")),
                   "videos": [v["key"] for v in m.get("videos", []) if v.get("type") == "youtube"]})
    ms.sort(key=lambda m: (m["time"] or 0, m["key"]))
    return {"event": event, "name": info.get("name"), "start": info.get("start_date"), "source": "The Blue Alliance API v3",
            "matches": ms}


def load(events=None):
    """{event: data} from the cache, in start-date order."""
    out = {}
    for p in sorted(CACHE.glob("*.json")):
        d = json.loads(p.read_text())
        if events is None or d["event"] in events:
            out[d["event"]] = d
    return dict(sorted(out.items(), key=lambda kv: kv[1]["start"] or ""))


TEAMS = CACHE / "teams"          # data/tba/teams/<event>.json: the teams at an event (kept apart from the match files load() reads)


def teams(events=None, key=None):
    """{team number: {name, city, country, rookie}} for every team at the events (TBA's team list), cached; fetched when missing."""
    TEAMS.mkdir(parents=True, exist_ok=True)
    out = {}
    for e in events or TURKEY_2026:
        p = TEAMS / f"{e}.json"
        if not p.exists():
            key = key or get_tba_auth_key()
            rows = [{"team": str(t["team_number"]), "name": t.get("nickname") or "", "city": t.get("city") or "",
                     "country": t.get("country") or "", "rookie": t.get("rookie_year")} for t in _get(f"event/{e}/teams", key)]
            p.write_text(json.dumps(rows, ensure_ascii=False, indent=0))
        for r in json.loads(p.read_text()):
            out[r["team"]] = {k: v for k, v in r.items() if k != "team"}
    return out


def robot_tower(al, i):
    """Robot i's TOWER points (AUTO + end) in this alliance record."""
    return TOWER_AUTO.get(al["tower_auto"][i], 0) + TOWER_END.get(al["tower_end"][i], 0)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("events", nargs="*", default=TURKEY_2026)
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args(argv)
    key = get_tba_auth_key().strip()
    CACHE.mkdir(parents=True, exist_ok=True)
    for e in a.events:
        p = CACHE / f"{e}.json"
        if p.exists() and not a.refresh:
            continue
        d = fetch(e, key)
        p.write_text(json.dumps(d, separators=(",", ":")))
        print(f"{e}: {d['name']} ({d['start']}), {len(d['matches'])} matches")


if __name__ == "__main__":
    main()
