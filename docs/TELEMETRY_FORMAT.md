# Telemetry formats

All positions are in metres on the 2026 field (`config/fields/2026-welded.json`, 16.541 × 8.069; it's the same file Ordinate 2D's `robot_gym` uses), **in that file's frame** (WPILib's), marked `"frame": "wpilib"`:
- the blue alliance wall is at x = 0;
- y = 0 is on the right of a blue driver looking at red. The broadcast camera stands on the high-y side, so the near guardrail is y = 8.069.

**Before 2026-12-11** the near guardrail was y = 0, so files without `"frame": "wpilib"` are mirrored in y. `telemetry_clean.py` converts an old raw file when it re-cleans it, and `scripts/check_frame.py` checks a camera's side from the AprilTags it sees. Zones, lanes, crossings and hub distances are symmetric in y, so they didn't change.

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
                     id_provisional_pct, view2_pct, parked_pct, pigeonhole_pct, dropped_duplicates, dropped_jumps,
                     dropped_out_of_field, handovers} },
cleaning {ghost_tracks [{track, reason}], ghost_samples_dropped, confirmed_tracks,
          pigeonhole_tracks [{master, team, samples}],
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
  - `pigeonhole`: a main-view slot no name ever reached (no bumper read, no slot name, no provisional team), given to the one robot of its alliance with no main-view sample of its own, when it is the only such slot on that side and lived 30 s or more (`pigeonhole_unnamed`, 2026-12-16). Written only by files cleaned from then on;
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

## `scout_<key>.json`: "ordinate2d-scout" v1 (P3, for Ordinate 2D)

`python src/export_scout.py outputs/<key>/telemetry_<key>.json` writes it. Ordinate 2D's Field tab draws it ("Match replay"), and `robot_gym` plays its robots as ghosts (`python -m robot_gym.game.play --scout scout.json --red ghost,ghost,ghost`).

```text
format "ordinate2d-scout", version 1, field, frame "wpilib", dt 0.1,
match_key, event_key, time_base, source {tool, telemetry_version, processed_at, clock, camera_check, shots_method},
teams [{team, alliance, quality {...}, profile {...}, role {role, why}, drive {maxSpeed, maxAccel}}],
frames [{t, p, a [blue, red], s [blue, red], f [blue, red],
         r [per team in teams' order: [x, y, course, q] | null]}],     # 10 Hz, 0-163 s
events [{t, kind "fuel", alliance, delta, credit {team: FUEL}}],
result {blue, red, blue_fuel, red_fuel}
```

- `p` is `robot_gym`'s period: `auto`, `pause`, `transition`, `shift1`…`shift4`, `endgame`.
- `a`, `s` and `f` are the hub lights, the scores and the FUEL counters from the broadcast.
- `course` is in radians, or null below 0.3 m/s.
- `q` is the identity source: 0 OCR, 1 slot, 2 pigeonhole (`provisional` or `pigeonhole`), 3 second camera, 4 a parked robot's static track (`rescue_parked`).
- `null` means no sample within 0.05 s.
- `profile` (`src/scout_profile.py`):
  - `top_speed_mps` (p95) and `accel_mps2` (p95);
  - `moving_pct`;
  - `zone_pct` {own, neutral, opp}, also while its own hub was active;
  - `opp_zone_pct_their_hub_active` and `opp_zone_pct_their_hub_inactive`;
  - `routes` {trench, bump, other} past the hub lines;
  - `cycles` (back home after 2 s or more out) and `cycle_sec_median`;
  - `fuel_est`, `fuel_share`, `shooting_spot_m` and `shooting_distance_m`.
- `role` uses `robot_gym`'s names, by written rules (`classify`):
  - idle below 25 % moving;
  - stealer: 20 % or more in the opponent's zone while their hub is off;
  - defender: the same while their hub is on;
  - passer: 55 % or more in the neutral zone and under 20 % of its alliance's FUEL;
  - otherwise cycler.

  The rules agree with the owner's hand marks for 10 of 11 robots (2026-12-11).
- `roles` (added 2026-12-11; a reader that does not know it can ignore it), a primary and a secondary role, because a robot often does two things (a defender that passes between, a passer that blocks the trench):
  - `role`: the primary, the same as `role.role` above;
  - `secondary`: the commonest other label of the 10 s stretches, if it holds 20 % of them, else null;
  - `shares`: each label's share of the stretches;
  - `idle_from`: the match time from which it stood still to the end (three or more idle stretches at the end: broken, stuck), else null;
  - `timeline`: [{t0, t1, role, why}] per 10 s. A stretch is idle (moving under 25 %, no FUEL), defender or stealer (half of it in the opponent's zone, their hub on or off), cycler (FUEL credited in it), passer (half in the neutral zone, no FUEL, and not home within 10 s after; a cycler collecting there goes home to shoot), else cycler.
  - The primary is not the vote of the stretches: defending comes in short bursts that a vote misses.
- `auto` (added 2026-12-17; `scout_profile.auto_summary`), what the robot did in AUTO:
  - `start` [x, y], from the first sample within 3 s, else null;
  - `start_side`: left, centre or right third, as its drivers see it;
  - `start_suspect`, present only when it starts on the other alliance's half (another robot's track, a name swap early on);
  - `end` [x, y] and `path` [[t, x, y]] every 0.5 s;
  - `distance_m`;
  - `furthest_zone` (own, neutral, opp) and `crossings` {trench, bump, other} past the hub lines;
  - `fuel`: the FUEL credited to it from counter rises before TELEOP (23 s);
  - `coverage`: the share of AUTO's 0.1 s steps with a sample.
- `drive` holds the twin's `maxSpeed` and `maxAccel` as measured. `robot_gym` adds a 25 % margin for a ghost.
