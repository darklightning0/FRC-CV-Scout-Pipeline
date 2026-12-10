# Telemetry formats

All positions are in metres on the 2026 field (`config/fields/2026-welded.json`, 16.541 × 8.069; it's the same file Ordinate 2D's `robot_gym` uses):
- the blue alliance wall is at x = 0;
- the near guardrail (the camera side) is at y = 0.

Times are **match seconds**:
- AUTO is 0–20;
- TELEOP runs from 23;
- END GAME is from 133;
- the match ends at 163.

When `time_base` is `"video"`, the clock could not be read and times are video seconds.

## `raw_tracks_<key>.json` (one per run, before clean-up)

```text
match_key, event_key, fps, roster_source, red_teams, blue_teams, processed_at,
field_id, clock {source, auto_offset_sec, teleop_offset_sec, votes},
camera_check {verdict same|moved|different|reference_saved, inliers, shift_px},
homography (3x3, pixels -> field, the camera correction included), ground_mode,
correction_events [{frame, track_id, team}],      # OCR confirmations
records [{frame, master_id, track_id, provisional_team, x_m, y_m, width_m, conf, box}]
```

`box` is [x1, y1, x2, y2] in pixels of the cropped frame. With `homography`, it lets `telemetry_clean.py --ground ground|body70` recompute the positions:
- `ground` (the default since P1): the bottom edge of the box plus half a robot (0.45 m), away from the camera;
- `body70`: the old point, 70 % down the box.

- One record per box per video frame.
- Positions are not clamped to the field.
- `width_m` is the box width at the ground point.
- The clock offsets are `video_t - match_t`.

## `telemetry_<key>.json` (`telemetry_version: 2`)

```text
... the meta above, plus
field_dimensions_m {length, width}, time_base "match" | "video",
ground_mode, camera_check,
teams { "<team>": [ {frame, time_sec, video_sec, x_m, y_m, speed_mps,
                     vx_mps, vy_mps, course_deg, seg, id} ] },
quality { "<team>": {samples, coverage_pct, segments, id_ocr_pct,
                     id_provisional_pct, dropped_duplicates, dropped_jumps,
                     dropped_out_of_field, handovers} },
cleaning {ghost_tracks [{track, reason}], ghost_samples_dropped, confirmed_tracks}
```

- There is at most one sample per team per video frame.
- `seg` changes at a gap over 0.5 s or a persisting jump (an identity hand-over). Don't draw or differentiate across segments.
- `id`:
  - `ocr`: the track's bumper was read;
  - `master`: the stitcher slot that held a read track;
  - `provisional`: the pigeonhole rule only. Treat it with care.
- `course_deg` is the direction of travel (0 = +x, counter-clockwise), or null below 0.3 m/s. A swerve robot's heading can differ from its course.

## `ai_scout_bundle_<key>.json` (`schema_version: 2`)

The schema 1 fields are unchanged in name, so the web app's `cvTelemetryAdapter` still reads them. Their meaning is now correct:
- the zones use the 2026 starting lines (4.03 / 12.51 m);
- crossings are counted at the hub lines and split by the real trench and bump lanes;
- the phases are AUTO, TELEOP and END GAME by match time;
- `max_speed_mps` is now the 99th percentile, so a single bad frame can't set it.

**New fields:**
- top level: `field_id`, `time_base`, `clock`;
- per team: `moving_pct`, `other_crossings`, and `quality` (copied from the telemetry).
