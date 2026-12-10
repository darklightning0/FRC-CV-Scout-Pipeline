#!/usr/bin/env python3
"""Noise report for a telemetry file (old v1 or new v2), the review's metrics.

    python scripts/telemetry_report.py outputs/<key>/telemetry_<key>.json [--plot out.png]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from telemetry_clean import MATCH_LEN, load_field  # noqa: E402


def report(path: Path, plot: Path | None = None) -> list[dict]:
    d = json.loads(path.read_text())
    field = load_field(d.get("field_id", "2026-welded"))
    rows = []
    for team, recs in d["teams"].items():
        f = np.array([r["frame"] for r in recs])
        x = np.array([r["x_m"] for r in recs])
        y = np.array([r["y_m"] for r in recs])
        s = np.array([r["speed_mps"] for r in recs])
        df = np.diff(f)
        step = np.hypot(np.diff(x), np.diff(y))
        alliance = "blue" if team in map(str, d["blue_teams"]) else "red" if team in map(str, d["red_teams"]) else "?"
        q = d.get("quality", {}).get(team, {})
        rows.append({
            "team": team, "alliance": alliance,
            "coverage_pct": round(100 * len({int(r["time_sec"] * 10) for r in recs}) / (MATCH_LEN * 10), 1),
            "dup_frames": int(len(f) - len(set(f))),
            "jumps_gt_0.3m": int((step[df == 1] > 0.3).sum()),
            "speed_zero_pct": round(100 * float(np.mean(s == 0)), 1),
            "speed_p50": round(float(np.median(s)), 2),
            "speed_p99": round(float(np.percentile(s, 99)), 2),
            "id_ocr_pct": q.get("id_ocr_pct", "-"),
            "segments": q.get("segments", "-"),
        })
    cols = list(rows[0])
    print("| " + " | ".join(cols) + " |")
    print("|" + "---|" * len(cols))
    for r in rows:
        print("| " + " | ".join(str(r[c]) for c in cols) + " |")
    if d.get("cleaning"):
        for g in d["cleaning"]["ghost_tracks"]:
            print("ghost:", g)
    if d.get("clock"):
        print("clock:", d["clock"])
    if plot:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fdata = json.loads((Path(__file__).resolve().parents[1] / "config" / "fields" / f"{field.id}.json").read_text())
        fig, axs = plt.subplots(3, 2, figsize=(16, 12))
        for ax, (team, recs) in zip(axs.flat, d["teams"].items()):
            for e in fdata["elements"]:
                ax.add_patch(plt.Rectangle((e["x0"], e["y0"]), e["x1"] - e["x0"], e["y1"] - e["y0"],
                             fc="0.6" if e["kind"] == "solid" else "none", ec="k", lw=.5, alpha=.6))
            ax.scatter([r["x_m"] for r in recs], [r["y_m"] for r in recs],
                       c=[r.get("time_sec", 0) for r in recs], s=1, cmap="viridis")
            ax.plot([0, field.w, field.w, 0, 0], [0, 0, field.h, field.h, 0], "k", lw=.8)
            ax.set_title(f"{team}: {len(recs)} samples")
            ax.set_aspect("equal")
            ax.set_xlim(-.3, field.w + .3)
            ax.set_ylim(-.3, field.h + .3)
        plt.tight_layout()
        plt.savefig(plot, dpi=70)
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("telemetry")
    ap.add_argument("--plot", default=None)
    a = ap.parse_args()
    report(Path(a.telemetry), Path(a.plot) if a.plot else None)
