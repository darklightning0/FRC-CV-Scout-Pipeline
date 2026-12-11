# Competition CV runbook (RobotDetector → Hunter Eyes)

Scouts never run YOLO. Analysis is laptop/batch after YouTube upload. CV lives in Dexie `cvMatchTelemetry` and never overwrites human scout paths.

## 0. Prerequisites (analysis laptop)

- Python venv with project deps (`python3` / `.venv`, not bare `python` if missing)
- `ffmpeg` installed (`brew install ffmpeg`)
- Recent `yt-dlp` (`pip install -U yt-dlp`)
- TBA auth key in env (`TBA_AUTH_KEY` / `TBA_API_KEY` / `VITE_TBA_API_KEY`)
- If YouTube returns HTTP 403: `export YTDLP_BROWSER=chrome` (or safari/firefox), then retry

## 1. Deploy Hunter Eyes + cloud CV API (Goal 1)

1. Deploy the `web/` app to **Cloudflare Pages** (build: `npm run build`, output `dist`, root `web/`).
2. In Cloudflare Pages → Settings:
   - **Environment variables:** `CV_SYNC_API_KEY` = a long shared secret (same value on the laptop). Also set `TBA_API_KEY` / `NEXUS_API_KEY` for the TBA proxy.
   - **Functions → KV namespace bindings:** create/bind a KV namespace with variable name **`CV_TELEMETRY`** (required for CV sync storage).
3. After deploy, sanity-check:
   - `https://YOUR-PAGES-DOMAIN/cv-api?action=health`
   - Expect `{ "ok": true, "service": "robotdetector-cv-api-cloudflare", "kv_bound": true, ... }`

### Analyst laptop — point watcher at Cloudflare

```bash
export CV_SYNC_API_URL='https://YOUR-PAGES-DOMAIN/cv-api'
export CV_SYNC_API_KEY='same-as-pages-env'
python src/cv_event_watcher.py --event-key YOUR_EVENT
```

(Netlify still works if you host there: `…/.netlify/functions/cv-api` + Netlify Blobs.)

## 2. Analyst laptop — one watcher process

```bash
cd /path/to/RobotDetector
source .venv/bin/activate   # or your venv

export TBA_AUTH_KEY='…'
export CV_SYNC_API_URL='https://YOUR-PAGES-DOMAIN/cv-api'
export CV_SYNC_API_KEY='same-as-pages-env'
# optional if downloads 403:
# export YTDLP_BROWSER=chrome

python src/cv_event_watcher.py --event-key YOUR_EVENT
# example: --event-key 2026tuis2
```

What this does:

- Polls TBA for the event
- When a match has a YouTube video, runs `master_pipeline`
- Publishes `ai_scout_bundle.json` + heatmaps to Netlify Blobs

You do **not** need a local sync server for scouts when using Netlify.

### Optional: local LAN sync (same venue Wi‑Fi only)

```bash
# Terminal A
python src/cv_sync_server.py

# Terminal B — point watcher at local API instead of Netlify
export CV_SYNC_API_URL='http://LAPTOP_LAN_IP:8765'
python src/cv_event_watcher.py --event-key YOUR_EVENT --api-url "$CV_SYNC_API_URL"
```

## 3. Scouts (tablets / phones)

1. Open the deployed Hunter Eyes URL (any network with internet — NL analysis → TR scouts is fine).
2. Set the **same TBA event code** in the app.
3. Wait for background sync (about every 60s) or open **Team Stats → CV → Sync now**.
4. Per-team paths, zones, and heatmaps appear when that team’s matches are published.

No YOLO on devices. No second scout-side server.

## 4. Manual one-off match (debug / missed video)

```bash
python src/master_pipeline.py \
  --match-key YOUR_EVENT_qm12 \
  --event-key YOUR_EVENT \
  --url 'https://www.youtube.com/watch?v=…' \
  --out-dir outputs/YOUR_EVENT_qm12
```

Then re-run the watcher, or publish the bundle from `outputs/.../ai_scout_bundle.json` via the watcher publish path / API.

## 5. Day-of checklist

- [ ] Pages site live; `/cv-api?action=health` OK with `kv_bound: true`
- [ ] `CV_SYNC_API_KEY` set on Pages **and** laptop; KV bound as `CV_TELEMETRY`
- [ ] TBA key works (`event` matches Hunter Eyes event code)
- [ ] `ffmpeg` + updated `yt-dlp` on laptop
- [ ] Watcher running with correct `--event-key`
- [ ] One test match published; scout tablet shows CV tab data
- [ ] Heatmap visible for a team that played that match
- [ ] Confirm scout auto/teleop paths unchanged after CV import

### Clear local CV data before reprocessing

```bash
# Wipe all local CV artifacts + watcher state for an event (recommended after the shared-video bug)
python scripts/clear_cv_event.py --event-key 2026tuis2

# Or one match only
python scripts/clear_cv_event.py --event-key 2026tuis2 --match-key 2026tuis2_qm12

# Keep downloaded source videos, clear telemetry/heatmaps/state only
python scripts/clear_cv_event.py --event-key 2026tuis2 --keep-videos
```

Also delete the legacy shared download if present: `rm -f outputs/temp_1080p_match.mp4`

Tablets: Clear Data / event clear in the app if you need to wipe Dexie CV rows (or re-sync after republish).

### Reprocess for phase paths + stacked alliance heatmaps

After pulling the latest code:

1. Stop the watcher (`Ctrl+C`).
2. Clear local CV artifacts (keep videos if downloads are slow):
   ```bash
   python scripts/clear_cv_event.py --event-key 2026tuis2 --keep-videos
   rm -f outputs/temp_1080p_match.mp4
   ```
3. Restart the watcher so each match re-exports `teleop_path_waypoints` / `endgame_path_waypoints` / `match_path_waypoints` and generates `*_team_alliance_{blue,red}_heatmap.png`.
4. On tablets: Team Stats → CV → Sync now (or wait ~60s).

New Match Strategy UI: enable **CV trails** on Field Strategy; stacked 3-color heatmaps + defense hot zones appear in the CV panel. Pick Lists can sort/filter by CV opponent zone % and crossings.

### Clean telemetry (since 2026-12-10)

- **Times are match seconds.** The pipeline reads the broadcast clock (top centre of the FIRST 2026 overlay) and fits AUTO and TELEOP separately. If the log says "Scoreboard clock unreadable", times are video seconds and the bundle says `time_base: "video"`.
- **Each run also writes `raw_tracks_<key>.json`.** Tune the clean-up and rebuild without inference:
  ```bash
  python src/telemetry_clean.py outputs/<key>/raw_tracks_<key>.json
  python src/export_ai_telemetry.py --telemetry outputs/<key>/telemetry_<key>.json --output outputs/<key>/ai_scout_bundle_<key>.json
  ```
- **The noise report:**
  ```bash
  python scripts/telemetry_report.py outputs/<key>/telemetry_<key>.json --plot /tmp/tracks.png
  ```
  It reports coverage, duplicates, jumps, speeds, OCR share and segments per team.
- **The camera check (since P1).**
  - Each calibration keeps a reference frame, `config/homography_<event>_ref.jpg`, and every video is compared with it:
    - `Camera matches`: nothing to do;
    - `Camera moved … corrected`: automatic;
    - `THIS VIDEO'S CAMERA DOES NOT MATCH`: re-run with `--event-key <new name>` and click the 10 points for this camera.
  - The `youtube` reference is the Yeditepe camera, which Bosphorus matches. Haliç and other venues need their own calibration.
- **Position check:**
  ```bash
  python scripts/ground_check.py outputs/<key>/telemetry_<key>.json
  ```
  It reports the share of samples past a guardrail or inside the hub or a trench leg, which should stay well under 1 %.
- **The scoreboard and shots (since P2).** The pipeline reads the scores, the FUEL counters and the active-hub arrows twice a second. The log ends with a line like "Scoreboard: … | FUEL per robot (estimate): …". A FUEL count per robot is an estimate (see `docs/TELEMETRY_FORMAT.md`).
- **The second camera view (since P2).** If `config/homography_<event>_view2.json` exists, the bottom band is detected every 3 frames and merged where the main view lost a robot (log: "Second view: …"). To calibrate it for a new event or broadcast layout, no clicking is needed:
  1. run the match once (main view only);
  2. collect band boxes over that match: `python scripts/band_dets.py outputs/<key>/<key>_source.mp4 band_dets.json`;
  3. run:
     ```bash
     python scripts/calibrate_view2.py --event <event> --band-dets band_dets.json \
         --telemetry outputs/<key>/telemetry_<key>.json --overlay frame.png
     ```
  4. check `view2_overlay.jpg`: the hubs, bumps and towers should sit on the real ones.
- **For Ordinate 2D (since P3).**
  - The scout file for the Field tab and `robot_gym` ghosts:
    ```bash
    python src/export_scout.py outputs/<key>/telemetry_<key>.json
    ```
    It also prints each robot's measured profile and role.
  - **Camera side:** positions are in the field file's frame, and the broadcast camera stands on the high-y side. For a new venue, check it:
    ```bash
    python scripts/check_frame.py <video> --event <event>
    ```
    It should say AGREES.
- **Video quality and team lists** (learned on Bosphorus, 2026-12-11):
  - use 1080p (the pipeline's `--url` download gets 1080p60). At 360p no bumper number is read;
  - give the TBA match key (e.g. `--match-key 2026tuis2_sf5m1`, with the TBA key in `web/.env`). The screen fallback can misread a logo as a digit, and in playoffs it can't tell which three of an alliance's four played;
  - for another event in the same arena and camera, `--event-key youtube` reuses the calibration. The camera check corrects a few pixels of movement.
- **Checking FUEL per robot and roles by hand.**
  1. Open `scripts/mark_shots.html` in a browser (double-click it).
  2. Load the match video and `outputs/<key>/telemetry_<key>.json`. Gold ticks on the timeline are the scoreboard's FUEL rises.
  3. Press a robot's key (1–3 red, 4–6 blue) when it starts shooting and again when it stops. Pick each robot's role, then Save.
  4. Compare:
     ```bash
     python scripts/compare_marks.py outputs/<key>/telemetry_<key>.json marks_<key>.json --scout outputs/<key>/scout_<key>.json
     ```
     It prints the FUEL per robot from your marks against the estimate, and your roles against the classified ones.
  5. With marks for two or more matches (keep them in `data/marks/`), `python scripts/tune_shots.py telemetry.json:marks.json ...` scores `shots.py`'s settings on all of them, and checks each by leaving its match out.
- **Parked robots** (since 2026-12-11): a static track that lives 30 s or more, well inside the walls, is no longer dropped as a ghost when a robot of its alliance has almost no data otherwise. It goes to that robot (id source `parked`).
- **Tests:** `python -m pytest tests`.
- **Further reading:** the format is in `docs/TELEMETRY_FORMAT.md`, and why it changed is in `docs/REVIEW-2026-12-10.md`.

## 6. YouTube 403 mitigations

1. `brew install ffmpeg` / ensure ffmpeg on PATH  
2. `pip install -U yt-dlp`  
3. `export YTDLP_BROWSER=chrome` and retry  
4. Re-queue failed matches (delete that match from watcher state under `outputs/cv-sync/` / state file if present, or re-run pipeline for that match key)

## 7. What not to do

- Do not merge CV into scout scoring / `autoPath` / `teleopPath`
- Do not hardcode a single match key (e.g. `2026tuis2_qm48`) as product identity
- Do not expect scouts to run the Python pipeline
