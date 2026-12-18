"""Every match video of an event through the whole pipeline, then the scout site (2026-12-18).

The match library (data/match_library_1080, 1080p, already downloaded) has the event's videos named by their YouTube titles
("Qualification 33 - Bosphorus Regional", "Match 12 (R4) - ...", "Final 2 - ..."). Each title gives the TBA match key, so the roster
comes from TBA, not OCR. For each match, in outputs/batch/<key>/:

    1. src/master_pipeline.py  --video V --match-key K --event-key CAM  (tracks, telemetry; no heat maps, no dual-view video)
    2. src/air_balls.py        V --event CAM --out entries_K.json      (balls into the hubs)
    3. src/track_credit.py     telemetry entries --apply               (which robot shot them)
    4. src/export_scout.py     telemetry                                (the scout file)

Then each match is checked against the field's record (data/tba): its six teams, and each alliance's FUEL within 8 % (or 10).
A step whose output exists is skipped, so the run can be stopped and started again. A failed match is recorded in
outputs/batch/status.json and the run goes on. Matches already processed elsewhere (--skip-dir, default outputs/bosphorus_*) are
skipped; their scout files go into the site too.

    python scripts/batch_run.py                      # every Bosphorus match not done yet, then the site
    python scripts/batch_run.py --limit 1            # one match (a test)
    python scripts/batch_run.py --site-only          # rebuild the site from what is done
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def match_key(title: str, event: str) -> str | None:
    """The TBA key of a library title, or None if the title is not a match of this event's kind."""
    name = title.split(" - ", 1)[0].strip()
    m = re.fullmatch(r"Qualification (\d+)", name)
    if m:
        return f"{event}_qm{int(m.group(1))}"
    m = re.fullmatch(r"Match (\d+) \(R\d\)", name)          # double elimination: TBA keeps them as sf<N>m1
    if m:
        return f"{event}_sf{int(m.group(1))}m1"
    m = re.fullmatch(r"Final (\d+)", name)
    if m:
        return f"{event}_f1m{int(m.group(1))}"
    return None


def short(key: str) -> str:
    """2026tuis2_qm30 -> qm30, 2026tuis2_sf5m1 -> sf5, 2026tuis2_f1m1 -> f1 (the names of the matches processed by hand)."""
    s = key.split("_", 1)[1]
    m = re.fullmatch(r"sf(\d+)m1", s)
    if m:
        return f"sf{m.group(1)}"
    m = re.fullmatch(r"f1m(\d+)", s)
    if m:
        return f"f{m.group(1)}"
    return s


def matches(library: Path, title: str, event: str) -> list[tuple[str, Path]]:
    out = {}
    for v in sorted(library.rglob("*.mp4")):
        if not v.stem.endswith(" - " + title):
            continue
        k = match_key(v.stem, event)
        if k:
            out[k] = v
    def order(k):
        s = k.split("_", 1)[1]
        lvl = {"qm": 0, "sf": 1, "f1": 2}[re.match(r"qm|sf|f1", s).group(0)]
        return (lvl, [int(x) for x in re.findall(r"\d+", s)])
    return [(k, out[k]) for k in sorted(out, key=order)]


def steps(key: str, video: Path, d: Path, cam: str):
    tel = d / f"telemetry_{key}.json"
    ent = d / f"entries_{key}.json"
    return [
        ("pipeline", tel, [PY, "src/master_pipeline.py", "--video", str(video), "--match-key", key, "--event-key", cam,
                           "--out-dir", str(d), "--skip-heatmaps", "--skip-dual-view"]),
        ("air_balls", ent, [PY, "src/air_balls.py", str(video), "--event", cam, "--out", str(ent)]),
        ("track_credit", d / f"track_credit_{key}.json",
         [PY, "src/track_credit.py", str(tel), str(ent), "--event", cam, "--apply", "--out", str(d / f"track_credit_{key}.json")]),
        ("scout", d / f"scout_{key}.json", [PY, "src/export_scout.py", str(tel)]),
    ]


def run_match(key, video, d, cam, log):
    d.mkdir(parents=True, exist_ok=True)
    took = {}
    for name, out, cmd in steps(key, video, d, cam):
        if out.exists() and out.stat().st_size > 0:
            continue
        t0 = time.time()
        with open(d / "batch.log", "a") as fh:
            fh.write(f"\n=== {name}: {' '.join(cmd)}\n"); fh.flush()
            r = subprocess.run(cmd, cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT)
        took[name] = round(time.time() - t0)
        if r.returncode != 0 or not out.exists():
            return {"ok": False, "failed": name, "code": r.returncode, "took": took}
        log(f"    {name} {took[name]} s")
    return {"ok": True, "took": took}


def check(key: str, scout: Path) -> dict:
    """The scout file against the field's record (data/tba, tba_results.py): the teams, and each alliance's FUEL (the video's counter
    stops a few balls short: the field counts for 3 s more)."""
    sys.path.insert(0, str(ROOT / "src"))
    import tba_results as T
    ev = T.load([key.split("_")[0]])
    m = next((x for e in ev.values() for x in e["matches"] if x["key"] == key), None)
    if not m or not scout.exists():
        return {"checked": False}
    sc = json.loads(scout.read_text())
    res = sc.get("result") or {}
    out = {"checked": True}
    for a in ("blue", "red"):
        seen = sorted(t["team"] for t in sc["teams"] if t["alliance"] == a)
        out[f"{a}_teams_ok"] = seen == sorted(m[a]["teams"])
        out[f"{a}_fuel"] = [res.get(f"{a}_fuel"), m[a]["fuel"]]
    out["ok"] = out["blue_teams_ok"] and out["red_teams_ok"] and all(
        v[0] is not None and v[1] is not None and abs(v[0] - v[1]) <= max(10, 0.08 * v[1]) for v in (out["blue_fuel"], out["red_fuel"]))
    return out


def scout_files(out_root: Path, skip_glob: str) -> list[Path]:
    files = sorted(out_root.glob("*/scout_*.json"))
    # each hand-processed folder's own file only (scout_<folder>.json): some folders also hold an older copy under the TBA name
    files += [p for p in sorted(ROOT.glob(skip_glob + "/scout_*.json")) if p.name == f"scout_{p.parent.name}.json"]
    files += sorted(ROOT.glob("outputs/youtube_w4VFZhjdEAE_p3/scout_*.json"))
    return files


WEB_COPY = ROOT / "web" / "public" / "scout" / "index.html"   # the Hunter Eyes app's Video Scout page (web/src/core/pages/VideoScoutPage.tsx)


def build_site(files):
    r = subprocess.run([PY, "src/scout_site.py", *map(str, files)], cwd=ROOT, capture_output=True, text=True)
    print(r.stdout[-2000:], r.stderr[-2000:])
    if r.returncode == 0:
        WEB_COPY.parent.mkdir(parents=True, exist_ok=True)
        WEB_COPY.write_bytes((ROOT / "outputs" / "scout_site" / "index.html").read_bytes())
        print(f"copied into the app: {WEB_COPY.relative_to(ROOT)}")
    return r.returncode == 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--library", default="data/match_library_1080")
    ap.add_argument("--title", default="Bosphorus Regional", help="the event's name in the video titles")
    ap.add_argument("--event", default="2026tuis2", help="its TBA event key")
    ap.add_argument("--camera", default="youtube", help="the saved camera calibration (config/homography_<camera>.json)")
    ap.add_argument("--out", default="outputs/batch")
    ap.add_argument("--skip-dir", default="outputs/bosphorus_*", help="matches processed by hand (by their short name)")
    ap.add_argument("--only", help="comma-separated match keys")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--site-only", action="store_true")
    a = ap.parse_args(argv)

    out_root = ROOT / a.out
    out_root.mkdir(parents=True, exist_ok=True)
    status_path = out_root / "status.json"
    status = json.loads(status_path.read_text()) if status_path.exists() else {}
    done_by_hand = {p.name.split("_", 1)[1] for p in ROOT.glob(a.skip_dir) if p.is_dir()}

    def log(s):
        print(s, flush=True)

    if not a.site_only:
        todo = [(k, v) for k, v in matches(ROOT / a.library, a.title, a.event) if short(k) not in done_by_hand]
        if a.only:
            want = set(a.only.split(","))
            todo = [(k, v) for k, v in todo if k in want]
        todo = [(k, v) for k, v in todo if not (out_root / k / f"scout_{k}.json").exists()]
        if a.limit:
            todo = todo[: a.limit]
        log(f"{len(todo)} matches to process ({len(done_by_hand)} done by hand: {sorted(done_by_hand)})")
        for i, (k, v) in enumerate(todo, 1):
            log(f"[{i}/{len(todo)}] {k}  ({v.name})")
            t0 = time.time()
            try:
                r = run_match(k, v, out_root / k, a.camera, log)
            except Exception as e:  # a crash in one match must not stop the night
                r = {"ok": False, "failed": "runner", "error": repr(e)}
            r["seconds"] = round(time.time() - t0)
            if r["ok"]:
                r["field_check"] = check(k, out_root / k / f"scout_{k}.json")
                log(f"    field check: {r['field_check']}")
            r["video"] = str(v.relative_to(ROOT))
            status[k] = r
            status_path.write_text(json.dumps(status, indent=1))
            log(f"    {'done' if r['ok'] else 'FAILED at ' + r['failed']} in {r['seconds']} s")

    files = scout_files(out_root, a.skip_dir)
    log(f"site from {len(files)} scout files")
    build_site(files)


if __name__ == "__main__":
    main()
