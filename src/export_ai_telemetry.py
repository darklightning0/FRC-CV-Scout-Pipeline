#!/usr/bin/env python3
"""
export_ai_telemetry.py — clean CV telemetry -> Maneuver AI scout bundle.

Schema 2 keeps every schema 1 field (the web app reads them unchanged) and
adds: field_id, time_base, clock, per-team quality, lane "other" crossings and
course statistics. Zones, the hub lines, trench and bump lanes come from the
field file (config/fields/<field_id>.json), and the phases are the 2026
match's: AUTO 0-20 s, TELEOP to 133 s, END GAME to 163 s.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from telemetry_clean import AUTO_LEN, DEFAULT_FIELD_ID, END_GAME_START, load_field  # noqa: E402

SAMPLE_DT = 0.5          # waypoint spacing (seconds)
MOVING_MPS = 0.3         # average speed counts samples above this


def _infer_alliance(records, red, blue, team_id, field) -> str:
    if team_id in red:
        return "red"
    if team_id in blue:
        return "blue"
    early = [r for r in records if r.get("time_sec", 0) <= 5.0] or records[:30]
    if not early:
        return "unknown"
    xs = sorted(r["x_m"] for r in early)
    return "blue" if xs[len(xs) // 2] < field.w / 2 else "red"


def _relative_zone(x: float, alliance: str, field) -> str:
    z = field.zone(x)
    if z == "neutral":
        return "neutral"
    if alliance in ("blue", "red"):
        return "alliance" if z == alliance else "opponent"
    return "alliance" if x < field.w / 2 else "opponent"


def team_summary(records: list[dict], alliance: str, field) -> dict:
    records = sorted(records, key=lambda r: r.get("frame", 0))
    counts = {"alliance": 0, "neutral": 0, "opponent": 0}
    paths = {"auto": [], "teleop": [], "endgame": [], "match": []}
    crossings = {"trench": 0, "bump": 0, "other": 0}
    dist = 0.0
    prev = None
    for r in records:
        x, y, t = r["x_m"], r["y_m"], float(r.get("time_sec", 0) or 0)
        counts[_relative_zone(x, alliance, field)] += 1
        pt = {"x_m": round(x, 2), "y_m": round(y, 2),
              "x": round(x / field.w, 4), "y": round(y / field.h, 4), "timeSec": round(t, 2)}
        phase = "auto" if t <= AUTO_LEN else ("teleop" if t < END_GAME_START else "endgame")
        for key in ("match", phase):
            b = paths[key]
            if not b or pt["timeSec"] - b[-1]["timeSec"] >= SAMPLE_DT:
                b.append(pt)
        if prev is not None and prev.get("seg") == r.get("seg"):
            dist += math.hypot(x - prev["x_m"], y - prev["y_m"])
            for hx in field.hub_x:
                if (prev["x_m"] - hx) * (x - hx) < 0:
                    crossings[field.lane((prev["y_m"] + y) / 2)] += 1
        prev = r
    n = len(records)
    speeds = [r.get("speed_mps", 0.0) for r in records]
    moving = [s for s in speeds if s > MOVING_MPS]
    return {
        "max_speed_mps": round(sorted(speeds)[int(0.99 * (n - 1))], 2) if n else 0.0,
        "avg_speed_mps": round(sum(moving) / len(moving), 2) if moving else 0.0,
        "moving_pct": round(100.0 * len(moving) / n, 1) if n else 0.0,
        "total_distance_m": round(dist, 1),
        "zone_occupancy_pct": {k: round(100.0 * v / n, 1) if n else 0 for k, v in counts.items()},
        "trench_crossings": crossings["trench"],
        "bump_crossings": crossings["bump"],
        "other_crossings": crossings["other"],
        "auto_path_waypoints": paths["auto"],
        "teleop_path_waypoints": paths["teleop"],
        "endgame_path_waypoints": paths["endgame"],
        "match_path_waypoints": paths["match"],
        "sample_count": n,
    }


def process_ai_telemetry(
    telemetry_file: str,
    output_file: Optional[str] = None,
    red_teams: Optional[list[str]] = None,
    blue_teams: Optional[list[str]] = None,
):
    if not os.path.exists(telemetry_file):
        print(f"Error: Telemetry file {telemetry_file} does not exist.")
        return None
    with open(telemetry_file) as f:
        data = json.load(f)

    field = load_field(data.get("field_id", DEFAULT_FIELD_ID))
    match_key = data.get("match_key", "unknown_match")
    red = set(str(t) for t in (red_teams or data.get("red_teams") or []))
    blue = set(str(t) for t in (blue_teams or data.get("blue_teams") or []))
    time_base = data.get("time_base", "video")
    if time_base != "match":
        print("  ! times are video seconds (no scoreboard clock): the phase split is approximate")

    bundle = {
        "schema_version": 2,
        "match_key": match_key,
        "event_key": match_key.split("_")[0] if "_" in match_key else match_key,
        "processed_at": data.get("processed_at") or datetime.now(timezone.utc).isoformat(),
        "field_id": field.id,
        "field_dimensions_m": {"length": field.w, "width": field.h},
        "time_base": time_base,
        "clock": data.get("clock"),
        "red_teams": sorted(red),
        "blue_teams": sorted(blue),
        "teams_telemetry": {},
    }
    if "scoreboard_final" in data:       # P2: the broadcast scoreboard
        bundle["scoreboard_final"] = data["scoreboard_final"]
        bundle["fuel_unattributed"] = data.get("shots", {}).get("unattributed", {})
    shots = data.get("shots", {}).get("per_team", {})
    quality = data.get("quality", {})
    print(f"Processing AI Telemetry for Match {match_key} across {len(data.get('teams', {}))} teams...")
    for team_id, records in data.get("teams", {}).items():
        if not records:
            continue
        team_id = str(team_id)
        alliance = _infer_alliance(records, red, blue, team_id, field)
        summary = team_summary(records, alliance, field)
        bundle["teams_telemetry"][team_id] = {
            "team_id": team_id, "alliance": alliance, **summary,
            "quality": quality.get(team_id, {}),
        }
        if team_id in shots:
            bundle["teams_telemetry"][team_id]["shots"] = shots[team_id]
        print(f"  • Team {team_id} ({alliance}): p99 {summary['max_speed_mps']:.1f} m/s | "
              f"dist {summary['total_distance_m']:.1f} m | trench {summary['trench_crossings']} "
              f"bump {summary['bump_crossings']}")

    if not output_file:
        output_file = f"outputs/ai_scout_bundle_{match_key}.json"
    os.makedirs(os.path.dirname(output_file) or ".", exist_ok=True)
    with open(output_file, "w") as f:
        json.dump(bundle, f, indent=2)
    print(f"✅ Exported AI scout bundle → {output_file}")
    return output_file


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Convert clean telemetry to the Maneuver AI scout bundle")
    parser.add_argument("--telemetry", type=str, required=True, help="Path to telemetry JSON")
    parser.add_argument("--output", type=str, default=None, help="Output bundle path")
    parser.add_argument("--red", nargs="*", default=None, help="Red alliance team numbers")
    parser.add_argument("--blue", nargs="*", default=None, help="Blue alliance team numbers")
    args = parser.parse_args()
    process_ai_telemetry(args.telemetry, args.output, args.red, args.blue)
