#!/usr/bin/env python3
"""Where the field says a robot cannot be: a ground-truth-free position check.

A robot's centre is at least ~0.35 m from a guardrail (half its width with
bumpers) and never inside the hub or a trench leg. The share of samples that
break this, and how far the extremes reach, compare ground-point methods and
calibrations. "depth" is the distance from the near (camera-side) guardrail:
y = 8.069 is the near side in the field file's frame (telemetry "frame":
"wpilib", since 2026-12-11); older files had the near side at y = 0.

    python scripts/telemetry_report.py ... (noise)   vs   this (position)
    python scripts/ground_check.py a.json b.json ...
"""
import json
import sys
from pathlib import Path

import numpy as np

HALF = 0.35          # metres, the least a centre can be from a wall
SHRINK = 0.10        # ignore grazing the edge of a solid


def check(path: Path) -> dict:
    d = json.loads(path.read_text())
    F = json.loads((Path(__file__).resolve().parents[1] / "config" / "fields" /
                    f"{d.get('field_id', '2026-welded')}.json").read_text())
    W, H = F["w"], F["h"]
    solids = [e for e in F["elements"] if e["kind"] == "solid" and e.get("zmin", 0) == 0
              and e["name"] in ("Hub", "Trench leg")]
    xs = np.concatenate([[r["x_m"] for r in v] for v in d["teams"].values()])
    ys = np.concatenate([[r["y_m"] for r in v] for v in d["teams"].values()])
    inside = np.zeros(len(xs), bool)
    for e in solids:
        inside |= ((xs > e["x0"] + SHRINK) & (xs < e["x1"] - SHRINK) &
                   (ys > e["y0"] + SHRINK) & (ys < e["y1"] - SHRINK))
    depth = H - ys if d.get("frame") == "wpilib" else ys     # metres from the camera-side guardrail
    near_wall = depth < HALF
    far_wall = depth > H - HALF
    end_wall = (xs < HALF) | (xs > W - HALF)
    return {
        "file": str(path.parent.name) + "/" + path.name,
        "ground_mode": d.get("ground_mode"),
        "samples": int(len(xs)),
        "in_solid_pct": round(100 * inside.mean(), 2),
        "past_near_wall_pct": round(100 * near_wall.mean(), 2),
        "past_far_wall_pct": round(100 * far_wall.mean(), 2),
        "past_end_wall_pct": round(100 * end_wall.mean(), 2),
        "depth_p0.5": round(float(np.percentile(depth, 0.5)), 2),
        "depth_p99.5": round(float(np.percentile(depth, 99.5)), 2),
        "far_limit": round(H - HALF, 2),
    }


if __name__ == "__main__":
    rows = [check(Path(p)) for p in sys.argv[1:]]
    cols = list(rows[0])
    print("| " + " | ".join(cols) + " |")
    print("|" + "---|" * len(cols))
    for r in rows:
        print("| " + " | ".join(str(r[c]) for c in cols) + " |")
