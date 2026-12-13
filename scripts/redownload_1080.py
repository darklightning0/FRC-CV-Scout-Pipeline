"""The match library again at 1080p60 (2026-12-13): data/match_library's videos are 640 x 360, a FUEL ball about 5 px across.

Each video is found on YouTube by its exact title (the library's file name), video only (no audio, ~113 MB a match), H.264 so OpenCV
reads it, saved to data/match_library_1080/ with the same sub-folder and name. Already-downloaded files are skipped, so it can be
run again after a stop. A title with no exact match is listed and skipped, never guessed.

    python scripts/redownload_1080.py [--limit N]
"""
import argparse, json, sys, time
from pathlib import Path

import yt_dlp
import yt_dlp.utils

SRC, DST = Path("data/match_library"), Path("data/match_library_1080")
BASE = {"quiet": True, "no_warnings": True, "js_runtimes": {"deno": {}}, "remote_components": ["ejs:github"], "retries": 10, "noprogress": True,
        "fragment_retries": 10}


def find(title):
    with yt_dlp.YoutubeDL({**BASE, "skip_download": True, "extract_flat": True}) as y:
        r = y.extract_info(f"ytsearch5:{title}", download=False)
    for e in r.get("entries") or []:
        if (e.get("title") or "").strip().lower() == title.strip().lower():
            return e["id"]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    vids = sorted(SRC.rglob("*.mp4"))[: a.limit or None]
    log = DST / "sources.json"
    DST.mkdir(parents=True, exist_ok=True)
    src = json.loads(log.read_text()) if log.exists() else {}
    ok, missing, failed = 0, [], []
    for i, v in enumerate(vids, 1):
        out = DST / v.relative_to(SRC)
        if out.exists() and out.stat().st_size > 1e6:
            ok += 1
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            vid = src.get(str(v.relative_to(SRC))) or find(v.stem)
            if not vid:
                missing.append(v.stem); print(f"[{i}/{len(vids)}] no exact title: {v.stem}", flush=True); continue
            src[str(v.relative_to(SRC))] = vid
            log.write_text(json.dumps(src, indent=1))
            opts = {**BASE, "outtmpl": str(out), "format": "299/bestvideo[height=1080][vcodec^=avc1]/bestvideo[height=1080]"}
            for t in range(4):   # YouTube answers 403 after a few quick downloads: wait longer each time
                try:
                    with yt_dlp.YoutubeDL(opts) as y:
                        y.download([f"https://www.youtube.com/watch?v={vid}"])
                    break
                except yt_dlp.utils.DownloadError as e:
                    if "403" not in str(e) or t == 3:
                        raise
                    print(f"    403, waiting {120 * (t + 1)} s", flush=True); time.sleep(120 * (t + 1))
            time.sleep(15)
            ok += 1
            print(f"[{i}/{len(vids)}] {out.stat().st_size / 1e6:.0f} MB  {v.stem}", flush=True)
        except Exception as e:   # one bad video does not stop the rest
            failed.append(v.stem); print(f"[{i}/{len(vids)}] failed: {v.stem}: {str(e)[:120]}", flush=True)
    print(f"done: {ok} of {len(vids)} at 1080p; no exact title {len(missing)}; failed {len(failed)}")
    if missing or failed:
        print("missing:", missing, "\nfailed:", failed)


if __name__ == "__main__":
    sys.exit(main())
