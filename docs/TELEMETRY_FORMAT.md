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
scoreboard_readings [{t, clock, red_score, blue_score, red_fuel, blue_fuel,
                      red_arrow, blue_arrow}],       # raw overlay OCR, twice a second (P2)
view2_config {band_y0, band_y1, halves [{name, x0, x1, H, field_x}], calibration} | null,
view2_frames [{frame, dets [{cls, conf, box}]}],   # second-view boxes, band pixels (P2)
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
                     id_provisional_pct, view2_pct, dropped_duplicates, dropped_jumps,
                     dropped_out_of_field, handovers} },
cleaning {ghost_tracks [{track, reason}], ghost_samples_dropped, confirmed_tracks,
          view2 {band_points, unexplained, tracklets, assigned_points, per_team}},
scoreboard {t [], red_score [], blue_score [], red_fuel [], blue_fuel [],
            red_active [], blue_active []},             # 2 Hz, match time (P2)
scoreboard_final {red_score, blue_score, red_fuel, blue_fuel},
fuel_events [{t, alliance, delta, active}],
shots {method {window_s, range_m, max_speed_mps},
       per_team {"<team>": {fuel_est, scoring_windows, median_spot_m,
                            median_distance_to_hub_m}},
       fuel_total {red, blue}, unattributed {red?, blue?},
       events [{t, alliance, delta, active, credit {team: fuel}}]}
```

- There is at most one sample per team per video frame.
- `seg` changes at a gap over 0.5 s or a persisting jump (an identity hand-over). Don't draw or differentiate across segments.
- `id`:
  - `ocr`: the track's bumper was read;
  - `master`: the stitcher slot that held a read track;
  - `provisional`: the pigeonhole rule only. Treat it with care;
  - `view2`: from the second camera view (P2): a tracklet the main view could not explain, given to the one robot of that alliance missing there. It is used only where the main view has no sample, at 10–20 Hz.
- `coverage_pct` is the share of the match's 0.1 s steps with a sample.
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

**P2 fields:**
- top level: `scoreboard_final` and `fuel_unattributed`;
- per team: `shots` (from `telemetry.shots.per_team`).

## The scoreboard and shots (P2)

- `red_fuel` / `blue_fuel` are the counters beside each alliance's flag: **FUEL scored**. They equal the score in AUTO; later the score runs above them by the non-FUEL points (the tower, fouls). Scores and counters only rise, so a reading that breaks that is a misread and is dropped.
- `*_active` is the yellow arrow by the counter: that alliance's hub is active.
- `shots.per_team.fuel_est` is **an estimate**. Each counter rise is shared among the alliance's robots that were within 7 m of their own hub and at 1.5 m/s or slower in the 3.0–0.3 s before it. A rise with no such robot stays `unattributed`. A robot parked near its hub gets an equal share whether or not it shoots.
