#!/usr/bin/env python3
"""
reread_scoreboard.py — read a run's scoreboard again (after a change to scoreboard.py's crops or parsing) and rebuild its telemetry,
without detection and tracking again.

    python scripts/reread_scoreboard.py outputs/<key>/raw_tracks_<key>.json [--video outputs/<key>/<key>_source.mp4]

The raw file's clock is kept (it was fitted from the same overlay); only the scores, FUEL counters and hub arrows are replaced.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import master_pipeline as MP  # noqa: E402
import telemetry_clean as T  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("raw")
    ap.add_argument("--video", default=None)
    a = ap.parse_args(argv)
    raw_path = Path(a.raw)
    raw = json.loads(raw_path.read_text())
    key = raw["match_key"]
    video = Path(a.video) if a.video else raw_path.with_name(f"{key}_source.mp4")
    _, board = MP.read_scoreboard(video, MP.init_ocr(), raw["fps"])
    raw["scoreboard_readings"] = board
    raw_path.write_text(json.dumps(raw))
    out = T.reclean_file(raw_path)
    tel = json.loads(out.read_text())
    print(f"{key}: final {tel.get('scoreboard_final')}; FUEL per robot "
          + ", ".join(f"{t} {v['fuel_est']}" for t, v in (tel.get('shots') or {}).get('per_team', {}).items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
