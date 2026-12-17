# Kickoff 2027: what carries over, what changes (2026-12-17)

The 2027 game is revealed at kickoff (about 9 January 2027). This list says, for every part of the pipeline, whether it carries over, needs new numbers, or needs new code. Nothing is changed ahead of time: the new game decides what the season-specific parts look like.

**Order on kickoff week:**
1. the field file;
2. the broadcast overlay;
3. the match periods;
4. the first video end to end with the robot tracks only (no game piece);
5. the game piece and scoring last.

Steps 1–4 give positions, speeds, zones and routes for every robot, which is most of what `robot_gym`'s profiles use. That should be possible in the first week.

## Carries over unchanged

| Part | File | Why |
|---|---|---|
| Robot detector | `models/best_8.pt` | Robots with bumpers look alike from year to year; check on the first videos (bumper colours, new robot shapes). |
| Bumper number OCR | `master_pipeline.run_ocr_on_crop` | Bumper rules rarely change. |
| Tracking, stitcher, identity | `stitcher.py`, `telemetry_clean.py` (ghosts, jumps, pigeonhole, parked) | Generic: robots on a floor. |
| Second camera view | `second_view.py` | Only if the broadcast keeps a second view below the main one. |
| Camera from AprilTags | `camera3d.py` | Generic; it takes the tag layout from the field file. |
| Speed, acceleration, cycles | `scout_profile.py` (the drive part) | Generic. |
| Scout file format | `export_scout.py`, `docs/TELEMETRY_FORMAT.md` | Bump the version only if a field's meaning changes. |

## New numbers (no new code)

| What | Where | 2026 value |
|---|---|---|
| Field size, tags, elements, zone lines | `config/fields/<id>.json` (from Ordinate 2D's `frc_fields.js` via `dev/export_fields.mjs`) and `telemetry_clean.DEFAULT_FIELD_ID`, `camera3d.field()` default | `2026-welded`, 16.541 × 8.069 m |
| Field size, duplicated | `homography.py` `FIELD_LENGTH_M`, `FIELD_WIDTH_M` | Should be read from the field file: do this on kickoff day, when the file changes anyway. |
| Floor calibration points | `homography.py` `BLUE_LINE_X`, `POINT_NAMES`, `DEFAULT_REAL_POINTS`; `config/homography_*.json` | The hub centre lines and tape points of 2026: new points from the new field's markings, clicked again per venue. |
| Tag size | `camera3d.TAG_SIZE` | 6.5 in |
| Match periods | `telemetry_clean` `AUTO_LEN`, `TELEOP_START`, `TELEOP_CLOCK`, `END_GAME_START`, `MATCH_LEN`; `export_scout.SHIFT_LEN` | 20 / 23 / 140 / 133 / 163 s; 25 s shifts |
| Fastest robot | `telemetry_clean.V_MAX` | 6 m/s |
| Overlay crops | `scoreboard.FIELDS`, `scoreboard.ARROWS`; `air_balls.ARROWS`, `ARROW_Y` (the same arrows in pixels, duplicated) | The 2026 overlay: scores at the top centre, the FUEL counters at the corners, the yellow hub arrows. Measure on one 1080p frame. |

## New code (game-specific)

| Part | File | 2026 meaning |
|---|---|---|
| What the counters mean | `scoreboard.py` (`SERIES`, the counter only rising) | The FUEL counter beside each alliance's flag; the hub arrow. The 2027 overlay may show other numbers. |
| Game piece in the air | `air_balls.py`, `models/fuel_air_1080.pt` | FUEL: a 15 cm foam ball, its drag, the hub's opening height and size. A new game piece needs a new detector (the 2026 sets were built without hand labels: `eb2b971`, `9ece005`). |
| Which robot scored | `track_credit.py`, `shots.py` | Balls traced back to robots, the hub's net, shooting speed, own-zone rule, preload 8. The tracing back carries over if 2027 has thrown pieces; the rules around it do not. |
| Roles | `scout_profile.py` (the role part: cycler, passer, stealer, defender) | REBUILT's roles. |

## In Ordinate 2D's `robot_gym` (for comparison)

- **Carries over:**
  - the swerve twin (`twin.py`), contact and defence (`defense.py`);
  - the bridge and the safety layer (`robot_bridge/`);
  - the training code (`train.py`, `policy.py`);
  - the scout reader's drive part (`game/scout.py` ghosts).
- **New for 2027:**
  - `game/` (the match, FUEL physics, hubs, tower, roles, the planner's role list);
  - `fields/` (from the new field drawings);
  - the FUEL tables in `game/real_profiles.py`.

## Needs from the owner then

- A yes before match videos are downloaded.
- A free The Blue Alliance key (for playoff match keys and rosters).
- Which events to process first (the team plays the Izmir and Ankara regionals).
