# Legacy Tesla (0.11.x): divergences from the reference forks

References: BogPilot 0.9.7 (`bogpilot-tesla-0.9.7`, `04d560f3e`), Tinkla / BogGyver openpilot (`501c7de91b59`) and
NotAutopilot (NAP, `e99f4dc75088`). Each entry records where this tree behaves differently from them and why.
Recorded disagreements only where the cited files were read. No speculation.

## Driver alerts: steerSaturated ("Turn Exceeds Steering Limit")
- Platforms: all (generic selfdrived).
- Reference behavior: BogPilot 0.9.7 `selfdrive/controls/controlsd.py` raises the alert when lateral control is active,
  there was no steering press in the last 2 s, the car is not a notCar, and the turn is undershooting while saturated.
  There is no openpilot-state gate. Tinkla `selfdrive/controls/controlsd.py` also has no override gate.
  NAP: no Python producer of this alert.
- Our behavior: the same gate as BogPilot 0.9.7 (`steer_saturated_alert_allowed` in
  `openpilot/selfdrive/selfdrived/selfdrived.py`). The alert still fires during an accelerator-only override.
- Why: not a divergence. Limit steer-saturated suppression to driver steering input, as 0.9.7 does.
- Safety-relevant: yes; matches the stricter reference posture.
- Tests: `openpilot/selfdrive/selfdrived/tests/test_steer_saturated_override.py`.
- Credits: BogPilot 0.9.7; Tinkla/BogGyver.

## Longitudinal: Experimental Mode with a known speed limit
- Platforms: all with openpilot longitudinal.
- Reference behavior: BogPilot 0.9.7 `selfdrive/controls/controlsd.py`: with CEM or the speed-limit fallback set to
  Experimental, the planner's flag replaces the driver's Experimental toggle.
- Our behavior: `EXPERIMENTAL_POLICY = "or"` (`openpilot/selfdrive/controls/lib/phase3_speed_control.py`): a known speed
  limit never turns off the driver's Experimental toggle. "replace" stays selectable.
- Why: keep the driver's explicit Experimental choice when a speed limit is known.
- Safety-relevant: low. No panda limit, gas/brake edge or controls_allowed change.
- Tests: `openpilot/selfdrive/controls/tests/test_phase3_speed_control.py`, `test_phase3_speed_control_wiring.py`.
- Credits: BogPilot 0.9.7.

## Curve speed control: one curve speed planner
- Platforms: AP1, AP2 / AP2.5 Model S and Model X, and Pre-AP with a calibrated Comma Pedal (`openpilot/selfdrive/controls/lib/curve_speed_planner.py`,
  driven by `ap1_curve_speed.py`).
- Reference behavior: BogPilot 0.9.7 curve speed controller (FrogPilot lineage) lowered the cruise target (vCruise) for
  a detected curve.
- Our behavior: one planner builds a single speed envelope from the model's per-node curve speeds and mapd v2's map
  curve speed, with one cornering limit (`min(learned, CurveMaxLatAccel)`). It brakes by distance to each curve point,
  allowing for the actuator delay (`LongitudinalActuatorDelay` / CarParams) and a landing cap so braking eases out as
  the car reaches the curve speed, and competes in lowest-wins arbitration (plain_min) alongside MPC, cruise, and lead-regen candidates. The cruise speed itself is
  never lowered for a curve; only positive cruise acceleration is capped so the car cannot speed up into a curve,
  and while a curve is ahead positive acceleration rises from the previous plan at the release jerk (no step when a
  lead or Experimental mode plan hands over to cruise mid-curve).
  There is zero exit hold and zero no-raise latch after a curve ends: engaged clears immediately and a_curve ramps
  smoothly back to 0 at CurveReleaseJerk (JERK_RELEASE * dt) before returning None (covering both AP1 and Pre-AP). The curve detector only drives the HUD status and learning. The braking and its
  smoothing are the same under every Deceleration Profile (Standard, Eco, Eco+). The displayed set speed, on the comma and on the Tesla instrument cluster,
  stays the driver's set speed while the planner is slowing for a curve.
  Map curves come from the real distances and curvatures on mapd v2's path (`mapdExtendedOut.path`), out to 500 m
  (`MAP_HORIZON_M`), trimmed to the current road (`osm/junction_next_way.py`). mapd itself reports a curve 10 s (at the
  curve speed) before its own braking distance (`curve_target_speed_time_offset`, curves only; speed limit offsets
  unchanged).
- Why: braking that starts at the right distance, smooth on the way in and out, map curves braked like vision curves,
  and the same curve behaviour under every profile.
- Safety-relevant: yes. Curve-only friction cap is -3.0 m/s^2 (A_FRICTION_CAP), smoothly blended past measured regen
  only when corroborated (>= 2 same-sign map points inside BLEND_D_NEAR or sustained vision). Blinker pauses vision
  curve control only; map curve control stays active through turn signals and lane changes. No panda safety change.
- Tests: `openpilot/selfdrive/controls/tests/test_curve_speed_planner.py`, `test_curve_speed_planner_integration.py`,
  `test_ap1_curve_speed_planner.py`.
- Credits: BogPilot 0.9.7; map curve trigger distance follows mapd (MIT, pfeiferj).

## Onroad UI: stock lead chevron never painted
- Platforms: all (onroad UI only; not the Tesla instrument cluster).
- Reference behavior: stock openpilot 0.11.2 paints a yellow-glow / red lead chevron for leadOne and leadTwo
  when openpilot longitudinal is available and radarState is present. BogPilot 0.9.7 draws that chevron unless
  the user turns on `HideLeadMarker`. An earlier 0.11.2 port hid only leadOne while the redesign was on, and
  still painted leadTwo.
- Our behavior: the stock chevron is never painted, for any model, any setting, engaged or not, and under
  alerts (`openpilot/selfdrive/ui/onroad/model_renderer.py`, `mici/onroad/model_renderer.py`, and
  `onroad/bogpilot/bogpilot_model.py`). The lock-on and adjacent-lead boxes are unchanged. The second car ahead
  (leadTwo) gets its own BogPilot box instead of the stock triangle (entry below).
- Why: a leftover stock triangle could still sit under the lock-on box (leadTwo was always kept, and leadOne
  was still painted when the redesign was off or the lock-on layer was not armed).
- Safety-relevant: minor. Display only; not a warning; stock warnings are not hidden.
- Tests: `openpilot/selfdrive/ui/onroad/bogpilot/tests/test_no_stock_chevron.py`, `test_hud_compose.py`.
- Credits: BogPilot 0.9.7 (lock-on box as the lead indicator).

## Onroad UI: lead and adjacent-lead boxes engaged or not, and under alerts
- Platforms: all (onroad UI only; comma 3X wide layout and comma 4).
- Reference behavior: BogPilot daily `annotated_camera.cc` draws leadOne and the adjacent leads (`leadLeft` /
  `leadRight`) whenever openpilot longitudinal is available, radarState is from this drive and `HideLeadMarker` is
  off; engagement is not a condition, and the alerts are painted over them. The earlier 0.11.2 port also required
  the car to be engaged and skipped the boxes under a full-screen alert.
- Our behavior: the boxes and the lead speed labels are drawn engaged or disengaged, and under every alert size (the
  alert is still painted last, on top). The boxes keep clear of the HUD, the driver monitor and the personality
  button but not of the alert; the speed labels still keep clear of the alert. Unchanged gates: RedesignUI,
  openpilot longitudinal, `HideLeadMarker` (default off) and `AdjacentLeadsUI` (default on). Unchanged data checks:
  fresh valid radarState / bogpilotRadarState / modelV2 / carState / selfdriveState / calibration, a present lead
  with finite distance, and a clean on-screen calibrated projection. No lead means no box. The personality button
  stays hidden under a full-screen alert. The gate lives in the shared core (`lead_lockon.LeadLockOn`), so every
  layout that uses it behaves the same.
- Why: the maintainer wants the lead and adjacent-lead boxes always on, engaged or not.
- Safety-relevant: minor. Display only; alerts are still drawn on top and nothing in controls reads it.
- Tests: `openpilot/selfdrive/ui/onroad/bogpilot/tests/test_lead_lockon.py`, `test_adjacent_leads_bsm.py`,
  `test_hud_compose.py`; `openpilot/selfdrive/ui/tests/test_bogpilot_labels.py`.
- Credits: BogPilot (drawLead gating and order).

## Onroad UI: the lead marker is never hidden by a failure (fail visible)
- Platforms: all (onroad UI only; comma 3X wide and narrow road view, RedesignUI on or off, and comma 4).
- Reference behavior: stock openpilot 0.11.2 draws its lead chevron from radarState alone, with no setting read and
  no per-drive switch-off. The earlier 0.11.2 port failed closed: a settings read error reported Hide Lead Marker as
  on, a painter error turned the lead box off until the next drive, the box was skipped on a road view narrower than
  1800 px (left sidebar and Developer Sidebar both open), and RedesignUI off drew no lead marker at all.
- Our behavior: a settings read error keeps Hide Lead Marker at its last value read successfully, or off when there
  is none (`PolicyToggles` in `openpilot/selfdrive/ui/onroad/bogpilot/hud_compose.py`; the comma 4 path in
  `bogpilot_hud.py` and the lead layer in `lead_lockon.py` also treat a missing value as off). A lead box error
  skips only that frame and the box is tried again on the next one (the log is rate-limited to one line per 5 s).
  The lead box draws at any road-view width, and with RedesignUI off it is drawn (box only, no labels) right after the
  stock model layer. The optional extras (personality pill, side boxes, labels) still fail closed.
- Why: the lead marker must fail visible, never hidden.
- Safety-relevant: yes (display). The driver keeps the lead marker through storage stalls and painter faults.
- Tests: `openpilot/selfdrive/ui/onroad/bogpilot/tests/test_lead_marker_fixes.py`, `test_hud_compose.py`.

## Onroad UI: second car ahead (leadTwo) drawn as a BogPilot box
- Platforms: all (onroad UI only; comma 3X and comma 4).
- Reference behavior: stock openpilot 0.11.2 draws a second chevron for radarState.leadTwo under the same conditions as
  leadOne (openpilot longitudinal, valid radarState, lead present, model and calibration from this drive, projection
  inside the clip region). The earlier 0.11.2 port drew nothing for leadTwo.
- Our behavior: leadTwo gets a muted BogPilot lock box (side-box colour) with its absolute speed (mph, or km/h on a
  metric device; number only, hidden below 5), on the same conditions as stock, independently of leadOne. It is
  painted after the side boxes and before the main box, so the main box always draws on top, and it is left out when
  it would sit on or within 12 px of the main box (radard often reports the same car twice). On comma 4 it is the
  `second` entry between the side boxes and the main box.
- Why: maintainer request: a stock-parity second lead marker in BogPilot's lead box style.
- Safety-relevant: minor. Display only; nothing in controls reads it.
- Tests: `openpilot/selfdrive/ui/onroad/bogpilot/tests/test_lead_marker_fixes.py`.

## Offroad screensaver: one-time reset to off
- Platforms: comma 3X (offroad / parked screen only).
- Reference behavior: BogPilot 0.9.7 shipped the offroad idle face (OffroadScreensaver) on, and a user's saved value
  was never changed by an update. The November 7 port contract said the comma 3X migration would not be hooked up.
- Our behavior: on the first boot after the update, `openpilot/system/manager/bogpilot_startup.py` runs
  `bogpilot_toggles.migrate_screensaver_default_off` once (marker file `ScreensaverDefaultOff1`): an inherited
  OffroadScreensaver = on is set to off. The new default is off. A deliberate on saved after the marker exists is
  never overridden, and the stock screen timeout is untouched.
- Why: intentional, confirmed by the maintainer: the inherited screensaver kept the parked screen from sleeping properly,
  so the normal screen-sleep timer now applies.
- Safety-relevant: no. Parked screen only.
- Tests: `openpilot/common/tests/test_bogpilot_screensaver.py`, `openpilot/system/manager/test/test_bogpilot_startup.py`.

## Panda safety (Pre-AP): stalk message 0x45 (STW_ACTN_RQ) is cancel-only on TX
- Platforms: Pre-AP Model S (`TESLA_FLAG_PREAP` on SAFETY_TESLA, `opendbc_repo/opendbc/safety/modes/tesla_preap.h`).
- Reference behavior: NAP (opendbc `cc39c7fa252e`) `opendbc/safety/modes/tesla_preap.h` whitelists 0x45 on bus 0
  (line 589) and `tesla_preap_tx_hook` (lines 458-550) has no 0x45 content check, so any lever value can be sent.
  BogPilot `bogpilot-na-preap` (`568fea947`) `panda/board/safety/safety_tesla_preap.h` is the same: whitelisted
  (line 80) with no 0x45 check in `tesla_preap_tx_hook` (lines 431-493). Tinkla / BogGyver (panda `f7751e4cf54d`)
  `board/safety/safety_tesla.h` whitelists 0x45 for Pre-AP (line 169); its cancel-only check (lines 1113-1121) is
  commented out and applied only with AP hardware.
- Our behavior: `tesla_preap_tx_hook` rejects any 0x45 frame whose lever field (`data[0] & 0x3F`) is not 1 (cancel)
  (lines 237-242), and 0x45 is whitelisted on bus 0 only (line 281). Engage stays a driver stalk pull read on RX.
- Why: openpilot never needs to send anything but cancel on the stalk message, so the panda blocks the rest.
- Safety-relevant: yes; stricter than all three references. Keep it.
- Tests: `opendbc_repo/opendbc/safety/tests/test_tesla_preap.py` (`test_stalk_is_cancel_only`).
- Credits: BogPilot `bogpilot-na-preap`; Tinkla/BogGyver; NAP.

## Panda safety and host (Pre-AP): rules stricter than the references
- Platforms: Pre-AP Model S (`TESLA_FLAG_PREAP` on SAFETY_TESLA). Summarised in the header of
  `opendbc_repo/opendbc/safety/modes/tesla_preap.h` (lines 11-13). References: NAP (opendbc `cc39c7fa252e`)
  `opendbc/safety/modes/tesla_preap.h`, BogPilot `bogpilot-na-preap` (`568fea947`) `panda/board/safety/safety_tesla_preap.h`
  and `selfdrive/car/tesla/`.
- Our behavior, each stricter than those references:
  1. The panda reads the brake: `brake_pressed` is BrakeMessage (0x20A) driverBrakeStatus != NOT_PRESSED or
     DI_torque2 (0x118) DI_brakePedal (`tesla_preap.h` lines 158-165). NAP and `bogpilot-na-preap` set
     `brake_pressed = false`. Tests: `test_brake_message_drops_controls`, `test_di_brake_pedal_drops_controls`,
     `test_brake_from_one_source_is_not_cleared_by_the_other`.
  2. EAC_FAULT (EPAS_eacStatus 3) drops controls like an EPAS refusal (`tesla_preap.h` lines 53-54); neither NAP nor
     `bogpilot-na-preap` drops on it. Tests: `test_epas_fault_drops_controls`, `test_a_held_pull_also_cannot_survive_an_eac_fault`.
  3. DAS_control (0x2B9) is not on the TX whitelist (`tesla_preap.h` lines 278-284); NAP whitelists it.
     Test: `test_tx_whitelist_without_the_pedal_flag`.
  4. STW_ACTN_RQ (0x45) may only send CANCEL; see the 0x45 entry above.
  5. An enabled Comma Pedal command (0x551) is rejected while the brake is pressed or above raw 2500
     (`tesla_preap.h` lines 248 and 253-254); neither reference has these limits. The 2500 cap is described in
     `docs/tesla/PREAP_PORT.md`. Tests: `test_enabled_pedal_is_bounded` (the cap);
     `opendbc_repo/opendbc/safety/tests/test_tesla_preap_pedal_brake.py` (the brake rule).
  6. The pedal sensor (GAS_SENSOR, 0x552) bus is latched to the first bus it is seen on, and the other bus never drives
     accelerator (`opendbc_repo/opendbc/car/tesla_ap1/preap/carstate.py` lines 129-146, mirroring the panda). NAP and
     `bogpilot-na-preap` record the first bus but still drive accelerator from every 0x552. Also in
     `docs/tesla/DIVERGENCES_preap_nap_fsm.md`. Tests: `test_pedal_on_the_other_bus_never_drives_gas_pressed`,
     `test_latch_resets_on_init`.
  7. The pedal scale floor is 0.82 (`opendbc_repo/opendbc/car/tesla_ap1/preap/calib.py` line 60, `FACTOR_MIN`);
     `bogpilot-na-preap` `calib.py` uses 0.4. Described in `docs/tesla/PREAP_PORT.md`.
     Test: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_pedal_limit.py`.
- Note on 0x488 (DAS_steeringControl): the car sends it at 50 Hz, every second control frame
  (`opendbc_repo/opendbc/car/tesla_ap1/preap/carcontroller.py` lines 156-158). The `frequency = 50U` field in
  `tesla_preap.h` (line 210) is unused on this path: `steer_angle_cmd_checks_with_lateral_permission`
  (`opendbc_repo/opendbc/safety/lateral.h` lines 204-243) does not read it, so there is no 0x488 message-rate check.
  No panda source change.
- Safety-relevant: yes; every rule above is stricter than the references. Keep them.
- Credits: NAP; BogPilot `bogpilot-na-preap`; Tinkla/BogGyver.

## Panda safety (Pre-AP): steering stays armed through a brake press (1 s freshness)
- Platforms: Pre-AP Model S (`TESLA_FLAG_PREAP` on SAFETY_TESLA, `opendbc_repo/opendbc/safety/modes/tesla_preap.h`).
- Reference behavior: NAP (opendbc `cc39c7fa`) `opendbc/safety/modes/tesla_preap.h` lines 399-402 sets `brake_pressed = false`
  on BrakeMessage (0x20A), so a brake never clears `controls_allowed`, and it has no steer-through-brake latch; an enabled Comma
  Pedal command (0x551) is gated only by the pedal flag and `get_longitudinal_allowed()` (lines 526-535). BogPilot
  `bogpilot-na-preap` (`568fea947`) `panda/board/safety/safety_tesla_preap.h` lines 341-342 and 473-486 does the same.
  Tinkla/BogGyver (`501c7de`) handles Pre-AP inside `panda/board/safety/safety_tesla.h` and has no such latch. BogPilot 0.9.7
  has no Pre-AP panda mode.
- Our behavior: a stalk pull in D with the doors closed arms the latch (`tesla_preap.h` lines 102-110). A brake press still
  clears `controls_allowed` (`opendbc_repo/opendbc/safety/safety.h` lines 359-362: a rising edge always, a held brake only while
  moving; moving is ESP_B (0x155) speed above 0.139 m/s, `tesla_preap.h` lines 147-152). While armed, a brake press marks the
  latch (lines 89-91), and `tesla_preap_steer_allowed()` (lines 78-93) then allows ANGLE on 0x488 (lines 216, 220-223) although
  `controls_allowed` is false. The latch never sets `controls_allowed` and never allows longitudinal: an enabled 0x551 is
  rejected while `brake_pressed` or `!get_longitudinal_allowed()` (lines 244-257).
  It stays armed only while the car is in D, the doors are closed, the RX checks are valid, and every required RX message has
  been seen, is not lagging and is at most 1 s old (lines 79-84; with the pedal flag this includes GAS_SENSOR 0x552). It is
  disarmed when any of these fails (lines 85-88, checked on every RX frame, line 187, and on every 0x488), by a cancel outside
  the 600 ms echo window (lines 114-120), by hands on (EPAS_handsOnLevel 3), an EPAS refusal (EPAS_eacStatus 0 with error code
  6-9) or EAC_FAULT (EPAS_eacStatus 3) (lines 46-59), and by a safety-mode init (lines 273-274). Only a new pull arms it again.
  An accelerator press does not disarm it. While hands are on or the EPAS is refusing, ANGLE is also rejected (lines 217-219). Angle rate
  limits and the 360 degree cap still apply (lines 199-223).
  Note: the comment at `tesla_preap.h` lines 76-77 says hands on and an EPAS refusal do not disarm the latch; the code at
  lines 54-59 does disarm on both. This entry describes the code.
- Why: the Model S has no brake control, so a brake press should stop the pedal without also taking the wheel away. An accelerator press
  after a brake tap used to disarm the latch while openpilot still showed engaged, silently blocking steering for 34 s; accelerator has
  no bearing on steering and the pedal has its own accelerator rule (`tesla_preap.h` lines 29-38; `docs/tesla/PREAP_PORT.md` lines 84-96).
- Safety-relevant: yes. Condition by condition, against NAP and `bogpilot-na-preap`:
  - Brake sampling: stricter. BrakeMessage (0x20A) driverBrakeStatus != NOT_APPLIED or DI_torque2 (0x118) DI_brakePedal sets
    `brake_pressed` (lines 158-165); the references force it false.
  - `controls_allowed` on a brake: stricter. It is cleared as above; in the references a brake never clears it.
  - Steering through a brake: same outcome as NAP (which keeps `controls_allowed`), reached by a bounded steer-only exception
    after `controls_allowed` is cleared.
  - Bound on that exception: the 1 s freshness, lag, unseen streams, gear, doors, cancel, hands on, EPAS refusal and EAC_FAULT.
  - Enabled 0x551 during a brake: stricter. Rejected while the brake is pressed, and capped at raw 2500.
- Tests: `opendbc_repo/opendbc/safety/tests/test_tesla_preap_brake_steer.py` (`test_brake_press_keeps_steering_and_blocks_the_pedal`,
  `test_held_brake_for_seconds_keeps_steering_while_streams_stay_fresh`, `test_cancel_disarms`, `test_hands_on_disarms_the_brake_latch`,
  `test_epas_refusing_disarms_the_brake_latch`, `test_epas_fault_disarms`, `test_leaving_drive_disarms`, `test_door_open_disarms`,
  `test_stale_stream_disarms`, `test_gas_press_does_not_disarm`, `test_safety_mode_change_removes_the_permission`,
  `test_model_3_y_and_ap1_still_lose_steering_on_a_brake_press`); `test_tesla_preap_pedal_brake.py` (the pedal side).
- Credits: BogPilot (this port). NAP, BogPilot `bogpilot-na-preap` and Tinkla/BogGyver were compared; none has this latch.

## Panda safety (Pre-AP): BrakeMessage (0x20A) RX-check rate is 50 Hz
- Platforms: Pre-AP Model S (`TESLA_FLAG_PREAP` on SAFETY_TESLA, `opendbc_repo/opendbc/safety/modes/tesla_preap.h`).
- Reference behavior: NAP (opendbc `cc39c7fa`) `opendbc/safety/modes/tesla_preap.h` lists 0x20a at 50U in both RX-check
  tables (lines 599 and 615). BogPilot `bogpilot-na-preap` (`568fea947`) `panda/board/safety/safety_tesla_preap.h` is the
  same (lines 103 and 114, `.frequency = 50U`). Tinkla/BogGyver (panda `f7751e4`) `panda/board/safety/safety_tesla.h` uses
  `expected_timestep = 20000U` for BrakeMessage in the AP and Pre-AP tables (lines 128 and 219), commented `(50Hz)`.
  BogPilot 0.9.7 (`bogpilot-tesla-0.9.7`, `04d560f3e`) `panda/board/safety/safety_tesla.h` lists 0x20a at 50U (lines 86 and
  96); it has no Pre-AP panda mode. The DBC (`opendbc_repo/opendbc/dbc/tesla_can.dbc` and `tesla_ap1_can.dbc`, `BO_ 522
  BrakeMessage`) does not record a cycle time. No capture rate is cited here.
- Our behavior: both Pre-AP RX-check tables, with and without the pedal flag, expect BrakeMessage (0x20A) at 50 Hz
  (`tesla_preap.h` lines 305 and 319). The AP1 table already uses the same 50U value (`tesla_ap1.h` line 335). An earlier
  Pre-AP table used 25U for 0x20a in both arrays.
- Why: 50 Hz is the rate in NAP, BogPilot na-preap, Tinkla/BogGyver and BogPilot 0.9.7. The earlier 25U expected rate was
  lower than all four of those tables.
- Safety-relevant: yes, but the lag fault is unchanged. `safety_tick` (`opendbc_repo/opendbc/safety/safety.h` lines
  326-349) marks a message lagging when the time since the last frame exceeds `SAFETY_MAX(timestep * MAX_MISSED_MSGS,
  1e6)` with `MAX_MISSED_MSGS = 10` (lines 328 and 337-338). `timestep` is `1e6 / frequency`, so the 10-message window is
  400 ms at 25 Hz and 200 ms at 50 Hz; both are below 1 s, so the lag threshold stays 1 s. A missing 0x20A still trips
  after 1 s and clears `controls_allowed` (lines 343-345). The 50 Hz expected rate is therefore stricter in the 10-miss
  term, and neutral for the lag fault that actually fires. The separate `frequency < 10` invalid check (lines 341-342)
  also still passes. There is no additional inter-arrival window on RX.
- Tests: none that assert the 0x20A frequency field. Existing Pre-AP RX tests still send BrakeMessage.
- Credits: NAP (opendbc `cc39c7fa`); BogPilot `bogpilot-na-preap` (`568fea947`); Tinkla/BogGyver (panda `f7751e4`);
  BogPilot 0.9.7 (`04d560f3e`).

## Panda safety (Pre-AP): optional Bosch radar gateway, off by default
- Platforms: Pre-AP Model S only (`TESLA_FLAG_PREAP` on SAFETY_TESLA, `opendbc_repo/opendbc/safety/modes/tesla_preap.h`
  and `tesla_preap_radar.h`). AP1 and stock Tesla modes ignore flags 128 and 256.
- Reference behavior: NAP (opendbc `cc39c7fa`) `opendbc/safety/modes/tesla_preap.h` (`tesla_preap_gtw_emulation`,
  lines 183-316, called from `.rx_all` at line 635) gateways a fixed list of chassis frames from bus 0 onto bus 1
  when its radar-emulation flag is set, and synthesizes DI_espControl (0x1A9, length 5) and ESP_wheelSpeeds
  (0x169, length 8) on bus 1 only. The behind-nosecone flag only sets GTW_carConfig radar_position. NAP does not
  put those synthetics on bus 0, does not whitelist radar IDs for host TX, and does not blanket-forward bus 0 to
  bus 1. Tinkla/BogGyver (panda `f7751e4`) has a radar-emulation path that also injects 0x1A9 on bus 0 and includes
  VIN-learn and diagnostic forwarders. BogPilot 0.9.7 has no Pre-AP radar flag.
- Our behavior: two flags on SAFETY_TESLA, numbered as NAP `TeslaSafetyFlags` (no new safety ordinal): 256
  (`TESLA_FLAG_PREAP_RADAR_EMULATION`) and 128 (`TESLA_FLAG_PREAP_RADAR_BEHIND_NOSECONE`). Flag 256 is applied only
  in Pre-AP init. Flag 128 without 256 is a no-op. When 256 is set, `tesla_preap_radar_rx_all` repeats the NAP map
  onto bus 1: 0x45 to 0x219, 0x108 to 0x109, 0x145 to 0x149, 0x20A to 0x159, 0x308 to 0x209, 0x30A to 0x2D9,
  0x405 to 0x2B9 (VIP_405HS on bus 1, not DAS_control), patched 0x398 to 0x2A9, 0x0E to 0x199, plus the 0x115 to
  0x129 and 0x118 to 0x119 re-addresses and the two synthetics on bus 1. Patches, checksums and the 0x169 speed
  formula follow NAP `cc39c7fa` line-for-line. Frames are sent with `can_send(..., bus 1, skip_tx_hook=true)`, so
  they are firmware TX, not host TX. The host TX allowlist is unchanged: still no bus-0 0x2B9, and no radar IDs.
  `disable_forwarding` stays true; `tesla_fwd_hook` still returns -1. Park-ultrasonic 0x32E / 0x33E are not copied.
  Flags off leave the hooks byte-identical to today.
- Deliberately not copied: Tinkla's bus-0 synthetic 0x1A9; Tinkla / NAP VIN-learn; any UDS or diagnostic forwarder;
  a blanket 0-to-1 or 1-to-0 forward; NAP's 0x631 / 0x300 radar-status machine (informational, not on the gateway
  list); Tinkla's FLAG_TESLA_NEED_RADAR_EMULATION bit 32, which is already `TESLA_FLAG_PREAP` here.
- Why: a Bosch radar retrofit on the Pre-AP Model S needs the same chassis view NAP already builds on bus 1. Off
  remains the default, so a car without the retrofit is unchanged.
- Safety-relevant: yes, but only when flag 256 is set. The added bus-1 traffic is one rewritten frame per source
  (plus one synthetic on 0x115 and 0x118). Known source rates (0x45 at 10 Hz, 0x108 at 100 Hz, 0x20A at 50 Hz,
  0x118 at 100 Hz plus its synthetic) are 360 frames/s; even if every other mapped ID were also 100 Hz, the total
  would stay around 1160 frames/s, well under the 16000 irq/s interrupt-rate cap on that bus. The firmware still
  does not clear a sticky interrupt-rate fault until reboot.
- Tests: `opendbc_repo/opendbc/safety/tests/test_tesla_preap_radar.py` (flag off, flag 128 alone, flag 256 mappings
  and bytes, behind-nosecone, one TX per source, no bus-0 frames, allowlist unchanged, bus-0 0x2B9 still blocked,
  0x32E not forwarded, flags ignored without PREAP). Existing `test_tesla_preap.py`,
  `test_tesla_preap_brake_steer.py`, `test_tesla_preap_gas_threshold.py` and `test_tesla_preap_pedal_brake.py`
  stay on the flag-off param.
- Credits: the gateway is adapted from NAP (opendbc `cc39c7fa`, MIT). The items listed above were compared with Tinkla /
  BogGyver and NAP and not taken.


## Pre-AP car port: Bosch radar retrofit toggles (host half), off by default
- Platforms: Pre-AP Model S only. AP1 Model S / Model X ignore both keys (rows hidden, CarParams unchanged).
- Reference behavior: NAP (openpilot `e99f4dc75`, opendbc `cc39c7fa`) has `NAPRadarEnabled` and
  `NAPRadarBehindNosecone` (`common/params_keys.h:147-148`), shown as "Radar Enabled" / "Radar Behind Nosecone",
  offroad only, reboot to apply (`selfdrive/ui/layouts/settings/nap.py:160-175`). Its Pre-AP interface sets
  `radarUnavailable = not radar_enabled` (`opendbc/car/tesla/preap/interface.py:54`) and ORs the emulation and
  nosecone flags independently (`:46-49`); its Bosch radar faults on `RADC_HWFail` only (`opendbc/car/tesla/radar_interface.py:86-88`).
  Tinkla/BogGyver (`501c7de`) uses `TinklaUseTeslaRadar` (`selfdrive/car/interfaces.py:262`), `radarOffCan` for
  PREAP (`selfdrive/car/tesla/interface.py:125-126`), and ignores SGUFail on PREAP and SensorDirty behind the
  nosecone (`selfdrive/car/tesla/radar_interface.py:89-111`). BogPilot 0.9.7 (`04d560f3`) has no Pre-AP radar.
- Our behavior: two file-backed keys under the BogPilot params dir, both default off: `TeslaRadarEnabled` and
  `TeslaRadarBehindNosecone` (`tesla_ap1/preap/params.py`). Vehicle Settings shows "Pre-AP: Bosch Radar" on Pre-AP
  only, and "Pre-AP: Radar Behind Nosecone" is now hidden (no effect since Radar Donor Type; its stored value is kept); both are offroad edits and take
  effect the next time the car starts. With the radar toggle on, `radarUnavailable` is false, the Bosch parser
  reads bus 1 (`tesla_radar_bosch_generated`), and the safety param gains 256 (plus 128 only when the nosecone
  toggle is also on), through `flags_for_preap` (panda half above). Flag 128 no longer picks the radar position: that is
  the Radar Donor Type setting, sent in 0x560 (`DIVERGENCES_preap_radar_donor_vin.md` section 4). Radar leads then feed radard, the pedal
  planner and Human-Like Following (still the driver's Following toggle). With the radar on at car start, Human-Like
  Following and Human-Like Lane Changes default On (maintainer decision; unset values only, a saved Off is kept, nothing
  is written to Params); with it off both are effectively Off. Toggle off: CarParams bytes and the safety param (96 / 32) are identical to the build before.
- Divergences from NAP: (1) the nosecone bit is only sent with the radar bit (NAP sends it on its own; the panda
  ignores it without 256 anyway). (2) A radar that has never sent its trigger message since card started is harmless,
  as in NAP (`opendbc/car/tesla/radar_interface.py:176-177` @ `508d26fcb`): the radar interface publishes an empty,
  error-free RadarData at 20 Hz (NAP returns nothing) so radarState stays valid on camera leads. After the trigger has
  arrived, no radar cycle for 0.5 s publishes canError at 20 Hz, like NAP's can_valid canError (`:190-191`).
  (3) Radar status faults (maintainer decision): Pre-AP ignores `RADC_SensorDirty`; `RADC_HWFail` remains the only fault.
  This diverges from NAP and from Tinkla. NAP `cc39c7fa` was HWFail-only on every Bosch car
  (`opendbc/car/tesla/radar_interface.py:85-88`), but NAP nap-alpha `92b42f772` (opendbc `508d26fcb`) sets
  `radarUnavailableTemporary` on SensorDirty (`opendbc/car/tesla/radar_interface.py:215-216`), so NAP is stricter
  there. Tinkla faults on HWFail, on SGUFail
  except on PREAP, and on SensorDirty unless PREAP with the radar behind the nosecone
  (`selfdrive/car/tesla/radar_interface.py:89-111` @ `501c7de`). Here Pre-AP faults on HWFail only, so SGUFail and
  SensorDirty never fault, nosecone or not (`opendbc_repo/opendbc/car/tesla_ap1/radar_interface.py`); AP1 keeps
  HWFail, SGUFail and SensorDirty. A CAN error or a silent radar still fails closed as in (2).
  (4) Radar point filters on Pre-AP (stuck tracks, no low-speed radar-only lead, range and ProbExist gate; SGUFail
  stays ignored): `docs/tesla/DIVERGENCES_preap_radar_filters.md`.
  (5) Donor VIN, the 0x560 config gate, the 0x2A9 byte-7 fix, radar position and the Read Radar VIN button:
  `docs/tesla/DIVERGENCES_preap_radar_donor_vin.md`.
- Backup and resets (maintainer decision): both keys are in the durable settings backup and Toggle Backups (restore),
  and are not in Reset to Stock or Reset to Defaults, so a reset never turns the retrofit off.
- Why: drivers moving from NAP have the retrofit; off by default leaves every other Pre-AP car unchanged.
- Safety-relevant: yes when on (radar leads drive the pedal planner). No host TX added; the panda gateway is
  firmware TX on bus 1. No VIN learn, no UDS.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_bosch_radar.py`,
  `openpilot/system/bogpilot/tests/test_preap_radar_backup_reset.py`, and radar cases in
  `test_phase3_system_feature_archive.py`, `test_phase3_system_utilities.py` and `test_preap_pedal_cal.py`.
- Credits: NAP (openpilot `e99f4dc75`, opendbc `cc39c7fa`), including the HWFail-only radar fault rule
  (`opendbc/car/tesla/radar_interface.py:85-88` @ `cc39c7fa`); Tinkla/BogGyver (`501c7de`) compared, including its
  PREAP SGUFail / nosecone SensorDirty rule (`selfdrive/car/tesla/radar_interface.py:89-111` @ `501c7de`).


## Human-Like Lane Changes: onroad toggle and lane-change runtime disagree below Advanced (known item)
- Platforms: every car with radar and openpilot longitudinal control (AP1 Model S, Pre-AP Model S with the Bosch
  radar retrofit on). Pre-existing; not changed by this build.
- Reference behavior: BogPilot 0.9.7 reads `HumanLaneChanges` above the tuning level gate, so its registry default On
  applies at every level (`frogpilot/common/frogpilot_variables.py:1003` @ `04d560f3`).
- Our behavior: the onroad toggle (`openpilot/common/bogpilot_onroad_toggles.py`, the :1003 line) follows 0.9.7 and
  has no tuning-level or adoption-marker gate, so it reads On at the Minimal and Standard levels (L0/L1). The
  lane-change runtime and the panel row (`read_settings`, `openpilot/selfdrive/controls/lib/phase3_lanechange.py`)
  only honour the row at Advanced, Developer or an unconfirmed level, so at L0/L1 they read Off. The onroad value
  only decides whether radard tracks the adjacent leads (`leadLeft` / `leadRight`); lane-change lead choice follows
  `read_settings`. The AP1 and AP2 / AP2.5 Model S and Model X, and a Pre-AP Model S started with the Bosch radar on, default On in
  `read_settings`; other cars need a row change (adoption marker).
- Why: left as is so no driver-visible behavior changes outside the requested Pre-AP default; the onroad line is
  shared by every car.
- Safety-relevant: no. It only changes which radar tracks are computed and shown, not steering, accelerator or brake limits.
- Tests: `openpilot/selfdrive/controls/tests/test_preap_radar_human_lane_changes.py` (180-case matrix: changes only
  on Pre-AP with the radar on).
- Credits: BogPilot 0.9.7 (`frogpilot_variables.py:998` and `:1003` @ `04d560f3`).


## Onroad UI: Blind Spot Border alone controls the red blind-spot half-border
- Platforms: AP1 Model S and AP1 Model X, the cars whose carstate fills blind spot data from the car's own blind spot
  signal (`bsm_state.has_bsm`); onroad UI only. Pre-AP and other cars never paint the blind-spot half.
- Reference behavior: BogPilot 0.9.7 painted the blind-spot half red only when both the parent `BorderMetrics`
  ("Border Metrics") and `BlindSpotMetrics` were on, or `DebugMode` (`frogpilot/common/frogpilot_variables.py:885`,
  `frogpilot/ui/qt/onroad/frogpilot_onroad.cc:24` @ `04d560f3`).
- Our behavior: `BlindSpotMetrics` ("Blind Spot Border") alone decides, on a car that reports blind spot data, or
  `DebugMode` (`openpilot/selfdrive/ui/onroad/bogpilot/hud_compose.py`). The separate Status Border row and its help are
  gone from Visuals, and Blind Spot Border is a top-level row. `BorderMetrics` stays registered with its default; a
  stored value is left in place and unread (no migration, no delete), and backups, restores, Reset to Defaults and
  Reset to Stock still carry and reset it as before. The green engaged, gray override, dark blue disengaged, Traffic
  Mode red and flashing lane-keep fault borders are unchanged.
- Why: one switch for one visible effect; the parent row only gated the blind-spot half.
- Safety-relevant: display only. The lane-keep fault border, full-screen alerts and critical alerts still take the
  whole border over the blind-spot half. Lane-change blocking on blind spot data is unchanged.
- Tests: `openpilot/selfdrive/ui/onroad/bogpilot/tests/test_border_dm_button.py`,
  `openpilot/selfdrive/ui/tests/test_phase2_visuals_theme.py`, `openpilot/selfdrive/ui/tests/test_bogpilot_nesting.py`,
  `openpilot/system/bogpilot/tests/test_toggle_reset.py`, `openpilot/selfdrive/ui/tests/test_phase3_system_feature_archive.py`
  and `openpilot/selfdrive/ui/bogpilot/tests/test_phase3_system_utilities.py`.
- Credits: BogPilot 0.9.7 for the blind-spot half-border; dropping its parent switch is a BogPilot UI decision.

## Onroad UI: confidence ball on the big (C3X) driving screen
- Platforms: all (onroad UI only; not the Tesla instrument cluster).
- Reference behavior: stock 0.11.2 has the ball only on the comma four UI (`selfdrive/ui/mici/onroad/confidence_ball.py`);
  the big UI `selfdrive/ui/onroad/augmented_road_view.py` has none. BogPilot 0.9.7 adds it to the C3X Qt screen
  (`frogpilot/ui/qt/onroad/confidence_ball.h`, `selfdrive/ui/qt/onroad/onroad_home.cc`).
- Our behavior: the stock file `openpilot/selfdrive/ui/onroad/augmented_road_view.py` draws the ball after the status
  border, then the alert in a deferred tail (`HudComposer.begin_frame` / `render_tail` in
  `openpilot/selfdrive/ui/onroad/bogpilot/hud_compose.py`). Both scissor pairs and the blind-spot border pairs end in
  `finally`. A full-screen alert keeps the previous order and the ball is not drawn.
- Why: give the C3X the 0.9.7 confidence ball without changing what the alert covers.
- Safety-relevant: display only; the alert is still the last thing drawn and is drawn even when an earlier renderer raises.
- Tests: `openpilot/selfdrive/ui/onroad/bogpilot/tests/test_confidence_ball.py`.
- Credits: comma.ai openpilot (MIT) for the original ball; BogPilot 0.9.7 for the C3X port.

## Onroad UI: confidence ball drawn under alerts
- Reference behavior: BogPilot 0.9.7 raises the ball widget above `OnroadAlerts` (`onroad_home.cc`, `confidence_ball.h`
  `raise()`), so it can cover the edge of a full-screen alert.
- Our behavior: every alert paints over the ball, and the ball is hidden while a full-screen alert is showing.
- Why: IC/onroad changes must never hide stock alerts. Stricter than the reference.
- Safety-relevant: yes; stricter.
- Tests: `test_confidence_ball.py` (view order, full-alert order).
- Credits: BogPilot 0.9.7.

## Settings: confidence ball rows
- Reference behavior: BogPilot 0.9.7 has one Off / Left / Right control (`frogpilot/ui/qt/offroad/visual_settings.cc`).
- Our behavior: two rows at the top of Appearance, "Confidence Ball" (on/off, default on) and "Confidence Ball Side"
  (Left / Right, default Left), same files `/data/params_bogpilot/ConfidenceBall` and `ConfidenceBallSide`;
  reset returns the side to Left.
- Why: raylib list items have no three-way row.
- Safety-relevant: no.
- Tests: `test_confidence_ball.py`, `openpilot/selfdrive/ui/tests/test_bogpilot_nesting.py`.
- Credits: BogPilot 0.9.7.

## Onroad UI: confidence ball edge switch
- Reference behavior: BogPilot 0.9.7 moves the ball to the other edge while the map panel covers its side.
- Our behavior: 0.11.2 has no map panel here; the ball moves to the other edge while a blind-spot flame track burns on
  its side, and hides if both sides burn.
- Why: never paint over a flame track.
- Safety-relevant: no.
- Tests: `test_confidence_ball.py`.
- Credits: BogPilot 0.9.7.

## Onroad UI: confidence ball always shown, engaged palette only while engaged
- Reference behavior: stock (`mici/onroad/confidence_ball.py`) and BogPilot 0.9.7 (`confidence_ball.h`) drive the ball to
  -0.5 while disengaged, so it slides out below the screen; 0.9.7 keeps the widget visible but the ball is off screen.
  0.9.7 uses the engaged palette for every status except disengaged / override.
- Our behavior: shown in every state while the toggle is on; the height always follows the model. The engaged palette
  (green / orange / red) is used only while ENGAGED. OVERRIDE uses the stock white-to-grey ball and DISENGAGED a
  slate-to-white ball, so the colour never reads as openpilot active; engagement is shown by the border. Missing
  model data: bottom position, stock red while engaged, white while disengaged.
- Why: maintainer request (always visible), with the colour rule required by the safety review.
- Safety-relevant: display only; no control path reads it.
- Tests: `test_confidence_ball.py` (always shown, never engaged palette when not engaged).
- Credits: comma.ai openpilot (MIT); BogPilot 0.9.7.

## Onroad UI: disengaged confidence ball goes from slate grey to white
- Reference behavior: stock (`mici/onroad/confidence_ball.py:72-74`) and BogPilot 0.9.7 (`confidence_ball.h:123`) draw
  the disengaged ball in one fixed dark gradient, (50,50,50) to (13,13,13), whatever the confidence; only its height moves.
- Our behavior: the DISENGAGED ball is one flat colour that follows the smoothed confidence x: slate grey (112,128,144)
  at x >= 1, white (255,255,255) at x <= 0, and a straight per-channel blend in between, rounded per channel
  (`confidence_ball_logic.disengaged_color`). Each channel only gets darker as confidence rises. ENGAGED (green / orange /
  red) and OVERRIDE colours are unchanged; any other status keeps the stock dark ball.
- Why these values: slate grey is the standard named colour "SlateGray". It is a blue grey, the same family as the
  disengaged border `BORDER_COLORS[DISENGAGED]` (18,40,57) in `augmented_road_view.py`, and much lighter, so the ball
  still stands out on the border. No slate constant exists in the tree; the nearest stock grey, `COLORS.DISENGAGED`
  (145,155,149) in `hud_renderer.py`, is a lighter green grey and would leave less room between the two ends. White at low
  confidence makes the low end the brightest and easiest to notice. Shaded top to bottom like stock: the bottom colour
  is the top colour times 82/255 per channel (`confidence_ball_logic.shade`), the ratio of the stock OVERRIDE ball,
  (255,255,255) to (82,82,82) (`mici/onroad/confidence_ball.py:68-70`, drawn by `draw_circle_gradient` at `:10-13`).
  Maintainer choice after comparing flat and shaded renders. At confidence 0 the disengaged ball therefore has the same two
  colours as the OVERRIDE ball; the border still tells the two states apart.
- Why: requested UI change (confidence readable while disengaged); display only.
- Safety-relevant: display only; no control path reads it. Neither end is in the engaged palette.
- Tests: `test_confidence_ball.py` (TestDisengagedSlateToWhite: slate at high, white at low, monotonic, engaged colours
  unchanged; the native pixel test checks the drawn colour).
- Credits: comma.ai openpilot (MIT); BogPilot 0.9.7.

## Settings: gated list_view actions
- Platforms: all (settings UI only).
- Reference behavior: stock v0.11.2 dual- and multiple-button list actions stay enabled and accept taps even when the row is locked.
- Our behavior: UI gated actions subclass the stock dual- and multiple-button actions. Their stock classes in `list_view.py` (and the other stock action classes) are unchanged from v0.11.2 `f7db927c7`; BogPilot's edits to that file are in `ListItem` and `button_item` only: a help key, a Tuning Level gate and an indent on `ListItem`, the inline description closes when the row is hidden, icons load on first draw and a missing icon file draws nothing, the title clip leaves room for the icon, and `button_item` takes an optional icon. Locked rows are dimmed and ignore taps. The SLC and weather choice rows re-read the stored value. Unlocked rows behave as stock. Locked writes are still refused onroad by the existing editor checks.
- Why: locked BogPilot settings rows should look and act locked, without changing the stock list widget.
- Safety-relevant: no. UI only; no control or panda path.
- Tests: `openpilot/selfdrive/ui/tests/test_bogpilot_gated_actions.py`.
- Credits: stock v0.11.2; the locked-row audit of the previous release baseline. Full write-up: `docs/tesla/UI_GATED_ACTIONS.md`.
- Value rows: the shared value row adds a grey default hint, a changed-value highlight and one confirmed "Reset section to defaults" row per section, built on the same gated actions. Credits: BogPilot Alert Volume row and stock v0.11.2 `list_view.py` / `confirm_dialog.py`. See "Value rows" in `docs/tesla/UI_GATED_ACTIONS.md`.
- Steering Tuning: no per-row RESET. The Advanced and Quality of Life section Resets write the whole section back: the value rows to their defaults (numeric defaults from `numeric_rows`; `PauseLateralSpeed` default 0), then the section's toggles (Force Auto-Tune Off / On; Turn Signal Only) and its switch (`AdvancedLateralTune` off, `QOLLateral` on) to their shipped defaults, the switch last, with a car-type profile value used where that profile sets one (`phase3_steering_tuning.py:266-291`). Override Sensitivity is in neither section and has no reset. The unlabeled level-0 -/+ row for Pause Steering Below is hidden. Credits: BogPilot and stock v0.11.2. Details in `docs/tesla/UI_GATED_ACTIONS.md`.

## Cluster / DBC: AP1 AutopilotStatus (0x399) bits 27-36 follow BogPilot, not Tinkla
- Platforms: AP1 and pre-AP (legacy `tesla_ap1_can.dbc` `AutopilotStatus`, address 921 / 0x399, DLC 8).
- Reference behavior: BogPilot bogpilot-tesla-0.9.7 `04d560f3` and na-preap `568fea947` `tesla_can.dbc:669` `AutopilotStatus` are byte-identical to this tree's `tesla_ap1_can.dbc:674` (every start|len@endian, sign, scale, and signal name; packing at `:675-700`). In bits 27-36 that layout is `DAS_summonFwdLeashReached` 28|1, `DAS_summonRvsLeashReached` 29|1, `DAS_sideCollisionAvoid` 30|2, `DAS_sideCollisionWarning` 32|2, `DAS_sideCollisionInhibit` 34|1, `DAS_csaState` 35|2 (all Intel `@1+`). Tinkla opendbc `9c0b6fe3` `tesla_can.dbc:649` uses the same address under the name `DAS_status`, but bits 27-36 differ (`DAS_lssState` 29|3, shifted side-collision, and no `DAS_csaState` at 35|2).
- Our behavior: the port follows the BogPilot / na-preap `AutopilotStatus` packing, not the Tinkla mid-frame packing, and not Model 3/Y `DAS_status` at 0x39b.
- Why: keep the legacy 0x399 cluster status layout that matches both BogPilot revisions.
- Safety-relevant: yes; cluster status, side-collision, and CSA bits.
- Tests: no automated test covers bits 27-36; the layout was compared against the cited DBC lines.
- Credits: BogPilot bogpilot-tesla-0.9.7 `04d560f3`; na-preap `568fea947`; Tinkla compared at opendbc `9c0b6fe3`.

## Accelerator press: level block, no panda edge drop
Panda safety does not end the session when the accelerator is pressed. While the pedal is pressed, longitudinal commands are blocked (longitudinal allowed = controls allowed and accelerator not pressed). Steering control continues, and controls come back without a new engage once the pedal is released. Ending the session on an accelerator press is a host-side option, the disengage-on-accelerator setting, which is off by default.
Pre-AP: the pedal-interceptor enable (0x551) is rejected while accelerator is pressed. AP1: accel requests (0x2b9) are blocked while accelerator is pressed.
Reference: matches NotAutopilot (NAP) and current upstream panda safety, where the accelerator-edge drop was removed (commaai/opendbc #2232). One legacy reference fork drops controls on an accelerator edge in its panda, but only when the disengage-on-accelerator setting is on, and its host also disengages in that case. Panda-side enforcement differs; the outcome the driver sees is the same. That fork is not used as the reference for this behavior, by project decision.
Tests: TX blocking while accelerator is pressed is covered for pre-AP and AP1. Asserting that controls stay allowed after an accelerator press is covered for pre-AP and AP1.

## Pre-AP stock cruise: host accelerator-pressed threshold
On pre-AP cars using stock cruise (no pedal interceptor), the host treats the accelerator as pressed only above 2% pedal position (DI_pedalPos raw > 5), so pedal-position noise doesn't cause sticky overrides. Reference: NotAutopilot (NAP) preap carstate, PEDAL_DI_PRESSED = 2. Panda safety is unchanged: any nonzero pedal reading still blocks longitudinal commands. AP1 and the pedal-interceptor path are unchanged.

## Removed: beta stalk bookmark (BETA-ONLY)
The beta-only "3 quick FWD stalk taps after disengaging -> userBookmark" detector (UI module `beta_stalk_bookmark`, file flag `/data/params_bogpilot/BetaStalkBookmark`, default off, AP1 Model S only) is removed. It had no parity source: BogPilot 0.9.7, Tinkla/BogGyver and NAP have no stalk bookmark, and FWD on 0x45 is cancel only in all three, which is again the only behavior here.
- Why: it was a beta-testing aid only; removed to keep the code simple. It also never ran on the device, because it checked carParams only on the first frame, before carParams arrives.
- Kept: the on-screen bookmark (`bookmarkButton` + `userBookmark`) and `carState.bogpilot.spdCtrlLvr` (used by phase3_speed_control) with its bus-0 isolation test.
- Safety-relevant: no; the module was UI-side and observe-only (no CAN TX, no panda, no car code).
- History: it had its own divergence note and tests, which were removed with it.

## SLC section reset on AP1 Model S and Model X returns to the AP1 profile
- Platforms: AP1 Model S and AP1 Model X (`CarModel` / `CarParamsPersistent` `TESLA_AP1_MODELS` or `TESLA_AP1_MODELX`, the AP1 profile's own `is_ap1()`). Pre-AP has its own entry below; other cars keep the general table.
- Reference behavior: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` has no per-section reset. Its one-time AP1 Model S profile (`selfdrive/car/tesla/ap1_defaults.py`, ported here as `openpilot/common/bogpilot_ap1_profile.py`) runs again after "Reset toggles to default", so a full reset on that car lands on the profile values.
- Our behavior: the Speed Limit Controller section resets on AP1 Model S and Model X write the AP1 profile's values, read from the profile itself: Offset1-7 4/5/5/5/7/8/10 mph (converted and rounded to km/h on a metric device, 6/8/8/8/11/13/16), Override Max Set Speed (2), Priority 1 Dashboard, Priority 3 Navigation, Look-ahead 5 s, Show Speed Limit Offset off. Priority 2 is not in the profile and resets to its table default (Map Data). The row hints show the same values. The Visual Settings page gets a reset row on AP1 Model S for Show Speed Limit Offset. The same car-type table now supplies the whole AP1 profile (not only the SLC keys) so other section resets on this car also return to the profile; see the entry below.
- Structure: the panel picks a reset profile by car type (`SLC_RESET_PROFILES` in `phase3_speed_control_settings.py`); adding another car type is one entry.
- Unchanged: the AP1 profile, the general defaults table and its resets on other cars, and saved values (the profile still writes only once per device, and only keys at the table default). `is_ap1()` covers the AP1 Model S and the AP1 Model X.
- Why: a section reset matches what a full reset already gives on the AP1 Model S and Model X.
- Safety-relevant: no; settings UI only. Car code and panda are unchanged.
- Tests: `openpilot/selfdrive/ui/tests/test_slc_ap1_section_reset.py`, `openpilot/selfdrive/controls/tests/test_slc_ap1_section_reset_panel.py`.
- Credits: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` (AP1 Model S profile values and the re-apply after reset).

## AP1 Model S and Model X section resets return to the AP1 profile
- Platforms: AP1 Model S and AP1 Model X (the AP1 profile's own `is_ap1()`). Pre-AP keeps the rows below (SLC values only).
- Reference behavior: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` has no per-section reset. Its one-time AP1 Model S profile runs again after "Reset toggles to default", so a full reset on that car lands on the profile values.
- Our behavior: every section reset on AP1 Model S and Model X writes the AP1 profile's value for every key that both the reset writes and the profile sets, read from the profile itself (unit-aware where the profile is). The section defaults are built first, then the car-type overrides; the section's own switch takes the profile value when the profile sets one. So Conditional Experimental Mode resets to off (the profile's 0, not the shipped 1), Curve Detected Ahead to on, Longitudinal Tuning's deceleration profile to Eco+, and the Relaxed following distance to 2.0 s. Keys the profile does not list keep the shipped or catalog default. A Conditional Experimental Mode child that is hidden (navigation rows, until a navigation producer is connected) is left alone until it is shown.
- Precedence: this is a change from the earlier rule that a section's own switch always reset to the shipped default, with the car-type table applying only to SLC rows. The Pre-AP row of the table is unchanged: it supplies the legacy SLC profile and, from the entry "Conditional Experimental Mode off on every legacy Tesla" below, Conditional Experimental Mode off; no other AP1 profile key.
- Unchanged: the AP1 profile itself, and section resets on every other car type.
- Why: a section reset matches what a full reset already gives on the AP1 Model S and Model X.
- Safety-relevant: no; settings UI only. Car code and panda are unchanged.
- Tests: `openpilot/selfdrive/ui/tests/test_section_reset_parent.py`, `openpilot/selfdrive/ui/tests/test_slc_ap1_section_reset.py`.
- Credits: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` (AP1 Model S profile values and the re-apply after reset).

## Pre-AP Model S SLC defaults use the AP1 speed settings
- Platforms: Pre-AP Model S only (`TESLA_PREAP_MODELS`, through the legacy SLC profile in `openpilot/common/bogpilot_ap1_profile.py`). The AP1 Model S and Model X keep the AP1 profile.
- Reference behavior: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` sets these speed settings only in its AP1 Model S profile (`selfdrive/car/tesla/ap1_defaults.py`); Pre-AP gets the general table there.
- Our behavior: the one-time legacy SLC profile on Pre-AP adds the AP1 profile's Offset1-7 (4/5/5/5/7/8/10 mph; 6/8/8/8/11/13/16 km/h on a metric device, same conversion and rounding) and Override Max Set Speed (2), read from the AP1 profile (nothing copied). Its priorities (Dashboard / Map Data / Navigation) and look-ahead are unchanged. Fallback is not written; its table default (Previous Limit) already matches AP1. No AP1-only display key (Show Speed Limit Offset) is added. The SLC section resets and row hints on Pre-AP return the same legacy profile values (a Pre-AP entry in `SLC_RESET_PROFILES`).
- Upgrades: the profile writes once per device (`LegacySlcDefaultsApplied2` marker) and only keys still at the table default (or the settings UI's km/h conversion of it). A device from an earlier build has only the earlier `LegacySlcDefaultsApplied` marker (it was offered the priorities and look-ahead only): it is offered the keys added since (Offset1-7 and Override) once, with the same still-at-default rule, and its priorities and look-ahead are left as they are. A device with the new marker keeps its current values; Reset BogPilot Settings clears both markers, so the next start applies the whole profile again. Known limit: a driver who explicitly picked the table value of an added key (for example Override 1, accelerator latches) after the earlier build cannot be told apart from an untouched device and is moved to the profile value once.
- Why: the AP1 speed settings are known to work well and Pre-AP uses the same SLC.
- Safety-relevant: no; settings defaults only. Car code and panda are unchanged.
- Tests: `openpilot/selfdrive/ui/tests/test_slc_legacy_profile.py`, `openpilot/selfdrive/ui/tests/test_slc_ap1_section_reset.py`.
- Credits: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` (AP1 profile speed values).

## Pre-AP Model S Speed Limit Controller page without the map source rows
- Platforms: Pre-AP Model S with the pedal (`TESLA_PREAP_MODELS` with openpilot longitudinal control). The AP1 Model S and AP1 Model X keep the full page with openpilot longitudinal control.
- Reference behavior: BogPilot 0.9.7 (`04d560f3`) shows every Speed Limit Controller row, including the source priority and look-ahead rows, by tuning level only; the one car-dependent row is Match Speed Limit on Engage, hidden with stock cruise control (`frogpilot/ui/qt/offroad/longitudinal_settings.cc:966-1048`, `:984-985`).
- Our behavior: the page is mounted on Pre-AP with the pedal (`slc_page_supported` in `openpilot/selfdrive/ui/bogpilot/phase3_gas_brake_mounts.py`) with its switch, Fallback Speed, Override Speed, Speed Limit Offsets, Quality of Life (including Match Speed Limit on Engage) and Visual Settings. Priority 1-3 and Look-ahead are hidden there (`CAR_GATED` / `car_row_allowed` in `openpilot/selfdrive/ui/layouts/settings/phase3_speed_control_settings.py`): the dashboard limit is the only source on Pre-AP and there is no map look-ahead, so those rows would change nothing. Saved values are kept. Turning the switch off stops the controller on Pre-AP (onroad toggle `speed_limit_controller`); the one-time legacy SLC profile never writes the switch.
- Why: the controller is on by default on Pre-AP, so it needs a page to turn it off; rows that do nothing there are not shown.
- Safety-relevant: no; settings page only. Planner, car code and panda are unchanged.
- Tests: `openpilot/selfdrive/controls/tests/test_gas_brake_mounts.py`, `openpilot/selfdrive/ui/tests/test_phase3_speed_control_settings.py`.
- Credits: BogPilot 0.9.7 (`04d560f3`, the Speed Limit Controller rows).

## AP1 Model X defaults match the AP1 Model S
- Platforms: AP1 Model X (`TESLA_AP1_MODELX`): the AP1 profile in `openpilot/common/bogpilot_ap1_profile.py` (`is_ap1()` covers the AP1 Model S and the AP1 Model X).
- Reference behavior: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` has no AP1 Model X platform; its defaults come from the AP1 Model S profile (`selfdrive/car/tesla/ap1_defaults.py`).
- Our behavior: the AP1 Model X gets the whole one-time AP1 profile, the same values as the Model S (SLC, display, theme, driving and lateral keys, plus the stock-look theme step), and the same section resets (the AP1 entry in `SLC_RESET_PROFILES`). The earlier Model X only steps (the SLC keys through the legacy SLC profile, and the visual profile with marker `AP1XVisualDefaultsApplied1`) are retired.
- Upgrades: the profile writes once per device (`AP1DefaultsApplied`) and only keys still at the table default, so an X that already ran the earlier steps keeps every saved value; keys that were never written on the X (for example the Conditional Experimental Mode children and NNFF-Lite) move to the profile value once.
- Why: the AP1 Model S and AP1 Model X should start with the same defaults.
- Safety-relevant: no; settings defaults only. Car code and panda are unchanged.
- Tests: `openpilot/selfdrive/ui/tests/test_slc_legacy_profile.py`, `openpilot/selfdrive/ui/tests/test_slc_ap1_section_reset.py`, `openpilot/common/tests/test_ap1_sx_profile_parity.py`.
- Credits: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` (AP1 Model S profile values).

## Speed Limit Offsets ship with the BogPilot values on every device, not the stock 5 / 10 mph
- Platforms: all car types (the registry default is the same on every car; BogPilot's cars are the AP1 Model S / X and Pre-AP Model S).
- Reference behavior: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` keeps the stock table default in `params.cc` and moves an AP1 Model S device to 4/5/5/5/7/8/10 mph once, at boot, through `selfdrive/car/tesla/ap1_defaults.py`. A device where that one-time step had not run (car not yet picked or detected at the boot, an earlier marker, a restored backup) kept showing and using the stock 5/5/5/5/10/10/10.
- Our behavior: the declared defaults of Offset1-7 (params registry, UI defaults catalog, feature spec, generated params header) are 4/5/5/5/7/8/10 mph, the values of the AP1 profile, so the Speed Limit Offsets menu (3X and comma 4 share the panel) and the planner read the same BogPilot numbers whether or not the one-time profile has run. A value the user saved is never touched. The one-time profiles (AP1 Model S, Pre-AP, AP1 Model X) still treat the old stock value (5/5/5/5/10/10/10 mph, or its km/h conversion) as "never changed" and move it to the profile value, as before; any other saved value stays.
- Metric devices: the declared default is the mph number, as for every other offset default; the one-time profile writes the converted km/h values (6/8/8/8/11/13/16). Unit-aware declared defaults are not part of this change.
- Native: the params header changed, so the prebuilt `libparams_c` and the native daemons that embed the key table need the usual rebuild in the next build (stack with the Weekly PreferredSchedule rebuild). No Python reader needs it: `Params.get` of an unsaved key returns None and the registry default is used.
- Safety-relevant: settings defaults only (the planner clips offsets to its existing bounds). Car code and panda are unchanged.
- Tests: `openpilot/common/tests/test_slc_offset_defaults.py`.

## "Offset Set Speed by:" row hidden on every car
- Platforms: all car types.
- Reference behavior: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` lists the Set Speed offset (`SetSpeedOffset`) as a numeric row for cars without stock cruise control and with openpilot longitudinal.
- Our behavior: the row is never shown, on any car type. Nothing in this tree reads `SetSpeedOffset` while driving (controls, planner, car controller, longitudinal and speed limit code), so changing it did nothing; the speed limit offsets (Offset1-7) set the offset instead. The setting itself and its default (0) are kept, so saved values, backups and resets are unchanged and nothing is migrated.
- Why: a setting that does nothing should not be offered.
- Safety-relevant: no; settings UI only.
- Tests: `openpilot/selfdrive/ui/tests/test_set_speed_offset_hidden.py`.
- Credits: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` (the original row).

## "Reset section to defaults" resets the whole section, its switch included
- Platforms: all car types.
- Reference behavior: BogPilot section resets wrote only the section's number rows (and, on cars with an SLC reset profile, the toggle and choice rows that profile lists); the section's own on/off switch and its other toggle and choice rows kept their saved values.
- Our behavior: a section reset writes the shipped BogPilot defaults for the whole section, the same values "Reset BogPilot Settings to Defaults" writes: number rows, toggle and choice rows and the section's own switch, the switch last. The car-type table is then applied on top, including the section switch when the profile sets one (a precedence change from the earlier rule that the switch always kept the shipped default). On AP1 Model S that table is the whole AP1 profile, so Conditional Experimental Mode resets to off; on AP1 Model X and Pre-AP Model S it is the SLC values plus Conditional Experimental Mode off, and other car types get the plain defaults. Sections with their own switch, at the shipped default unless a profile override applies: Speed Limit Controller (on), Gas / Brake Quality of Life (on), Alert Volume Controller (off), Lane Changes (on), Automatic Lane Changes (off), Advanced Lateral Tuning (off), Steering Quality of Life (on), Advanced Longitudinal Tuning (off), Conditional Experimental Mode (on, off on every legacy Tesla), and each Driving Personality profile (on). Lead Detection does not reset Longitudinal Tuning, whose switch is on another page. Only rows shown and editable at the time of the reset are written; hidden rows (for example "Offset Set Speed by:") and keys outside the section are never touched.
- Why: "defaults" should mean the whole section as shipped, not only its numbers.
- Safety-relevant: no; settings UI only. Every write goes through the same guarded path as the row's own control (editable while driving wherever that control is, see `openpilot/selfdrive/ui/bogpilot/onroad_policy.py`; refused writes reported).
- Tests: `openpilot/selfdrive/ui/tests/test_section_reset_parent.py` and the panel section-reset tests (sounds, steering, lane changes, following, speed limit controller).
- Credits: BogPilot (the section reset rows).

## Section icons on the Gas / Brake and Steering pages, as in 0.9.7
- Platforms: all car types.
- Reference behavior: BogPilot 0.9.7 shows an icon on each section row of the longitudinal and lateral settings (`frogpilot/ui/qt/offroad/longitudinal_settings.cc`, `lateral_settings.cc`), from `frogpilot/assets/toggle_icons`.
- Our behavior: the same icons, copied unchanged (same bytes, same file names) into `openpilot/selfdrive/assets/icons/bogpilot/`, on the section rows only: Gas / Brake MANAGE rows (Advanced Longitudinal Tuning, Conditional Experimental Mode, Driving Personalities, Longitudinal Tuning, Quality of Life, Speed Limit Controller), the Lane Changes OPEN row under Steering, the Steering Tuning OPEN row under Steering, and the Advanced Lateral Tuning and Quality of Life switches on the Steering Tuning page. Rows inside a section get no icon. The 0.9.7 icons for Curve Speed Controller and Always On Lateral are mapped but have no row in this tree yet. 0.9.7 has no Steering Tuning row and maps no icon to one; this tree gives that row the 0.9.7 Lateral Tuning icon (`icon_lateral_tune.png`, same bytes), an addition made on request, not a 0.9.7 mapping. `button_item` and the switch + MANAGE row take an `icon`; the row keeps the icon's width free when it places its button, and a missing or unreadable icon file shows no icon instead of failing. The existing menu icons are unchanged.
- Why: match the 0.9.7 settings look.
- Safety-relevant: no; settings UI only.
- Tests: `openpilot/selfdrive/ui/tests/test_section_icons.py`, `openpilot/selfdrive/ui/tests/test_bogpilot_menu_097.py` (section icon tests).
- Credits: BogPilot 0.9.7 (the icons and their mapping).

## AP1 steering: bounded recovery from a latched EPAS EAC_ERROR_TMP_FAULT (code 4)
- Platforms: AP1 Model S and AP1 Model X (`opendbc/car/tesla_ap1/carcontroller.py`). Pre-AP is unchanged.
- Reference behavior: Tinkla (BogGyver/openpilot `501c7de`, `selfdrive/car/tesla/carcontroller.py:86-106`) sends 0x488 as ANGLE whenever engaged, at the measured wheel while lateral is not active, whatever the EPAS error code. BogPilot 0.9.7 (`selfdrive/car/tesla/actuator_plan.py` `ap1_hold_measured_angle`) also keeps the measured-wheel ANGLE hold while engaged and not EAC_ACTIVE. In both, a latched EPAS error clears on the next ANGLE frame.
- Previous behavior here: an EPAS that is INHIBITED or reports any error other than IDLE, HANDS_ON (3) or HIGH_ANGLE_REQ (6) is never sent ANGLE (`epas_gate.py`, `actuator_plan.py`), and code 4 is a temporary fault (`steer_fault.py`), so latActive stays false. The EPAS keeps code 4 latched while AVAILABLE and clears it only when a new EAC session is commanded, so one transient code 4 ended lateral control until the car was power cycled.
- Our behavior: `epas_gate.EpasTmpFaultRecovery` (every rule in that one class). A code 4 that appears while the EPAS is ACTIVE still drops lateral on that frame, as before. Only while openpilot is engaged, latActive is off, the EPAS has reported AVAILABLE with code 4 for 0.5 s in a row (settle: the recorded event went ACTIVE, INHIBITED, then AVAILABLE within 120 ms), hands are below level 2, the driver is not overriding, there is no EAC_FAULT, the car is moving above 0.3 m/s (about 0.7 mph, stock openpilot's lateral floor, `MIN_ERR4_PROBE_SPEED`; at or below it is a standstill, as in controlsd), and a 0x214 EPB_epasEACAllow of 1 arrived within the last 200 ms (`ERR4_EPB_FRESH_FRAMES`; a car without 0x214, or with a stale one, gets no request and behaves as before; elsewhere in this port 0x214 stays optional): send ANGLE at the measured wheel (the existing soft-start hold, rate limited and clipped to the measured wheel +/- 20 deg, never the planner angle) for at most 0.3 s, then wait 2 s and settle again; a request never starts less than 2 s after the previous one started, whatever its result (a cleared request included); at most 3 requests per engagement, counted again from zero on the next engagement. A refusing status (INHIBITED, FAULT, SNA), hands at level 2 or more, a driver override, EPB allow other than 1 or a stale 0x214, vEgo at or below 0.3 m/s, EAC_FAULT or any error code other than 4 and IDLE ends the request on that frame. If the EPAS clears to IDLE, the hold continues until latActive returns and the normal path resumes through the engage soft-start. Code 4 stays a temporary fault, so lateral is never resumed while the code is set. Each request and its result (cleared, timeout, abort reason) is logged.
- Panda: the AP1 safety mode allows ANGLE with error 4 only while the EPAS status is AVAILABLE or ACTIVE and an EPB_epasEACAllow of 1 arrived within the last 250 ms (see the panda entry for code 4). It does not limit retries; the count, length, spacing, speed and aborts are enforced on the car side.
- Must ship with that panda rule. A panda without it refuses every request frame (code 4 is a refusing error there), and once no ANGLE frame has been accepted for 100 ms its forward hook stops blocking the stock DAS 0x488 from the car side, so the stock steering frames reach the EPAS during each request. That is not the previous behavior. The package step fails the build when this recovery is present and the panda firmware identity is not the one with the rule (`tools/bogpilot/err4_panda_pairing.py`, run by `rc_package.py verify`; tests `tools/bogpilot/tests/test_err4_panda_pairing.py`).
- Speed gate: a replay of the recorded drive showed a request starting during a creep from a stop at 0.24 m/s, below controlsd's 0.3 m/s lateral floor (minSteerSpeed is 0 on this car, so that floor does not cover this path). Requests need 2.2 m/s or more, and a running request ends the moment vEgo drops below it.
- Why: a car-internal one-off code 4 turned into a lockout for the rest of the drive. Codes 3 and 6 on the same car clear within 30-70 ms of the first ANGLE frame, and a Pre-AP capture shows code 4 clearing the same way (AVAILABLE + code 4 from start-up, EAC_ACTIVE + IDLE on the first ANGLE frame).
- Stricter than both references: requests only with an AVAILABLE EPAS (never INHIBITED), above 0.3 m/s (stock lateral floor; a 0.24 m/s creep is still blocked), with a recent EPB allow of 1, bounded in time and count, and aborted on any refusal, hands, override, speed or EPB signal.
- Safety-relevant: yes (when ANGLE is sent). Angle and rate limits are unchanged; requests are at the measured wheel only.
- Tests: `opendbc/car/tesla_ap1/tests/test_ap1_epas_tmp_fault_recovery.py` (state machine, planner, open-loop replay of a recorded 12 s window with the code 4 event, closed-loop clear and hand-back).
- Credits: Tinkla/BogGyver `501c7de` and BogPilot 0.9.7 (measured-wheel ANGLE while engaged).

## AP1 steering: 0x488 restarts cleanly after a card stall
- Platforms: AP1 Model S and AP1 Model X (`opendbc/car/tesla_ap1/steer_resync.py`, `carcontroller.py`). Pre-AP is unchanged (own controller, no counter sync).
- Reference behavior: Tinkla/BogGyver and BogPilot 0.9.7 send 0x488 every step with a counter of their own; after a pause they carry on where they left off. Upstream openpilot has no AP1 interceptor.
- Previous behavior here: after a step stall of more than 100 ms, the panda forwarded the stock DAS 0x488 (type NONE) to the EPAS, then card resumed with the counter it had reached before the stall (a duplicate of a forwarded stock counter) and, while draining the queued steps, sent several ANGLE frames within a few ms. A recorded bench event (a system stall of about 130 ms with no 0x488 from card) went ACTIVE, AVAILABLE, INHIBITED with EAC_ERROR_HIGH_ANGLE_RATE_REQ (7), then AVAILABLE with code 7 latched.
- Our behavior: `Ap1SteerResync` watches the stream only while openpilot owns it. A clock gap over 60 ms, or 3 or more stock counters arriving in one step (or a stock counter jump of 3 or more), counts as a stall. From then on no 0x488 is sent, so only stock frames reach the EPAS, until 3 steps in a row each carry exactly one new stock counter (+1) at least 8 ms apart, or 30 steps pass with no stock frame. The counter sync is then forgotten and taken again from the next stock frame (stock + 2, as at engage), and the 30-frame soft start ramps from the measured wheel, as at engage. While held, the last applied angle tracks the measured wheel.
- Why: a duplicated counter and a burst of ANGLE frames right after the stock frames is what the EPAS answered with a code 7 refusal.
- Safety-relevant: yes (0x488 timing). It only adds silence (about 60 ms on the recorded event) after a stall; angle, rate and panda limits are unchanged.
- Tests: `opendbc/car/tesla_ap1/tests/test_ap1_steer_resync.py` (state machine, counter forget, replay of the recorded 1.8 s window on Model S and X: no send on the drain step, counter = latest stock + 2 and never a recently forwarded one, spacing, monotonic counters; with the EPAS held ACTIVE, the restart is at the measured wheel).
- Credits: BogPilot (counter sync and soft start this builds on).

## AP1 steering: bounded recovery from a latched EAC_ERROR_HIGH_ANGLE_RATE_REQ (code 7)
- Platforms: AP1 Model S and AP1 Model X (`opendbc/car/tesla_ap1/epas_gate.py`, `steer_fault.py`). Pre-AP is unchanged (own controller and panda mode).
- Reference behavior: as for code 4: Tinkla and BogPilot 0.9.7 keep the measured-wheel ANGLE hold whatever the error code, which clears a latched code.
- Previous behavior here: code 7 was a temporary fault on the car side and a refusing error in the panda, and only code 4 had a recovery. The EPAS keeps code 7 latched while AVAILABLE, so a code 7 left lateral off until the car was power cycled (recorded bench event).
- Our behavior: the same `EpasTmpFaultRecovery` with every code 4 rule (settle, length, spacing, count, speed, hands, EPB, aborts), one difference: for code 7 a request starts and continues only while the EPAS says AVAILABLE. ACTIVE with code 7 aborts the request (code 4 keeps AVAILABLE or ACTIVE). Requests are at the measured wheel. Code 7 is still a temporary fault, so latActive stays off until the EPAS clears it.
- Panda: see the panda entry: code 7 is let through only with AVAILABLE and a fresh EPB allow of 1. Must ship with that panda rule (`tools/bogpilot/err4_panda_pairing.py`).
- Safety-relevant: yes (when ANGLE is sent). No other error code or status is relaxed.
- Tests: `opendbc/car/tesla_ap1/tests/test_ap1_epas_rate_req_recovery.py` (state machine, AVAILABLE only, aborts, hand-back, replay of the recorded code 7 latch: one bounded request at the measured wheel only while the recording says AVAILABLE/7).
- Credits: as for code 4.

## Conditional Experimental Mode off on every legacy Tesla
- Platforms: AP1 Model S, AP1 Model X, AP2 / AP2.5 Model S and Model X, and Pre-AP Model S (`openpilot/common/bogpilot_ap1_profile.py` `LEGACY_TESLA_PLATFORMS`). Every other car type is unchanged.
- Reference behavior: BogPilot ships Conditional Experimental Mode on (registry default `1`); the AP1 Model S profile from bogpilot-tesla-0.9.7 `e493b5cb7` turns it off on that car only.
- Our behavior: Conditional Experimental Mode is off on every legacy Tesla in three places. Default: a one-time write at start-up (`apply_legacy_tesla_ce_off_once`, marker `LegacyTeslaCEOffApplied`) turns it off while the key is unset or still at the registry default; on an AP1 Model S whose AP1 profile already ran, only an unset key is written. Section reset: the Conditional Experimental Mode section reset writes its switch off (the car-type reset tables now carry `ConditionalExperimental` 0 for the AP1 Model X and Pre-AP rows; the AP1 Model S row already had it from the profile); the section's other rows keep their shipped defaults on the X and Pre-AP. Full reset: "Reset BogPilot Settings to Defaults" writes it off right after the shipped table, and clears the marker so the next start writes it again; "Reset to stock" already uses the stock value (off).
- Why: Conditional Experimental Mode does not work on these cars yet.
- Known limit: a driver who turned it on before this change cannot be told apart from an untouched device and is moved to off once; turning it on again afterwards is kept.
- Safety-relevant: no; settings defaults only. Car code and panda are unchanged.
- Tests: `openpilot/common/tests/test_legacy_tesla_ce_off.py`, `openpilot/selfdrive/ui/tests/test_section_reset_parent.py`, `openpilot/selfdrive/ui/tests/test_slc_legacy_profile.py`, `openpilot/selfdrive/ui/bogpilot/tests/test_phase3_system_utilities.py`.
- Credits: BogPilot bogpilot-tesla-0.9.7 `e493b5cb7` (AP1 Model S profile value).
- Superseded: Conditional Experimental Mode is now removed on every car (entry "Conditional Experimental Mode removed" below); these writes still run and stay harmless.

## pandad.py cold start: polled wait, reflash only when needed, "Connecting to panda..." alert
- Platforms: all car types (the panda wrapper `openpilot/selfdrive/pandad/pandad.py` before `./pandad` starts).
- Reference behavior: upstream openpilot 0.11.2 `selfdrive/pandad/pandad.py` resets the internal panda, gives it 1 s to enumerate (`Panda.wait_for_panda(None, timeout=1)`), and if it is not found, or is in its bootstub or on other firmware, recovers it through DFU and reflashes it, then loops with another reset at once. No timing is logged and nothing is shown to the driver while it loops.
- Our behavior: the first look polls (every 0.1 s, the same `Panda.wait_for_panda`) for up to 10 s, later looks for up to 3 s, with a 0.5 / 1 / 2 / 4 s backoff between attempts. A panda that is found in its bootstub, on other firmware, or that cannot be read is reflashed at once, as upstream. A panda that is not found at all is recovered through DFU only after 3 misses in a row, so a dead panda is still recovered. Each step (reset, wait, flash, ready) is logged with its time and the total since the start (`pandad.timing`). The offroad alert "Connecting to panda..." (`Offroad_ConnectingPanda`) is shown once the panda has not answered within 6 s (`ALERT_AFTER_S`), or while a reflash or retry runs, and cleared as soon as it is ready. The car fingerprinting and VIN query are unchanged.
- Why: on some cold power-ups the wrapper took 27 s to 88 s before `./pandad` started (normally under 1 s), so the device stayed offroad. The step that took the time was not logged; the 1 s give-up followed by a DFU reflash is the most likely cause, so the wait is longer, the reflash is limited to the cases that need it, and every step is now timed.
- Alert time: `ALERT_AFTER_S` was 2 s, which showed the alert on 16 of 82 measured AP1 boots, 8 of them normal starts. The 82 boots are one AP1 car, 67 on 0.9.7 and 15 on 0.11.2; the 8 normal starts over 2 s were all on 0.9.7, and on 0.11.2, 12 of the 15 boots started in 0.78 s or less while the other 3 were slow cold power-ups (27 s to 88 s). Measured from the wrapper start to the `./pandad` start (the reset and firmware check included): p50 0.72 s, p90 2.98 s, then nothing between 3.02 s and 7.51 s; the 8 longer ones are the slow cold power-ups above (p95 26.7 s, p99 82.0 s, max 87.7 s). 6 s is twice the slowest normal start and still below the quickest slow one. Since the 3 s retry looks end before 6 s, a retry is one poll; the alert is already on by then (every retry sets it).
- Safety-relevant: no change to the panda firmware, safety modes or what is flashed; only when a reflash is attempted and how long the wrapper waits.
- Tests: `openpilot/selfdrive/pandad/tests/test_pandad_cold_start.py`, `openpilot/selfdrive/pandad/tests/test_panda_firmware_record.py`.
- Credits: upstream openpilot 0.11.2 (structure of the wrapper loop).

## Panda (AP1): no active steering into a refusing EPAS, with latched TMP_FAULT and HIGH_ANGLE_RATE_REQ exceptions
- Platforms: AP1 Model S and Model X (`TESLA_FLAG_AP1`).
- Reference behavior: BogPilot 0.9.7 `panda/board/safety/safety_tesla.h` (0x370 RX and the 0x488 TX check) and
  Tinkla/BogGyver panda `board/safety/safety_tesla.h` do not read `EPAS_eacStatus` or `EPAS_eacErrorCode` at all.
  NAP `opendbc/safety/modes/tesla_legacy.h` only disengages on hands-on level 3 or INHIBITED with error 9. On the car
  side, BogPilot 0.9.7 `selfdrive/car/tesla/actuator_plan.py` (`ap1_hold_measured_angle`) keeps sending ANGLE at the
  measured wheel while the EPAS is not ACTIVE, whatever the error code.
- Our behavior: `opendbc/safety/modes/tesla_ap1.h` drops an active 0x488 frame (type 1 or 2) while the last 0x370
  says INHIBITED, FAULT or SNA, or carries an error other than IDLE, HANDS_ON (3) or HIGH_ANGLE_REQ (6). One
  exception: EAC_ERROR_TMP_FAULT (4) is let through while the same 0x370 frame says AVAILABLE or ACTIVE and the last
  EPB_epasControl (0x214, bus 0) said EPB_epasEACAllow = 1 less than 250 ms ago. A second exception, with the same
  EPB condition: EAC_ERROR_HIGH_ANGLE_RATE_REQ (7) is let through only while the same 0x370 frame says AVAILABLE
  (never ACTIVE). controls_allowed, the angle rate table and every other check still apply.
- 0x214 is not an RX check. The panda only runs a mode's RX hook for messages in its RX-check list, and every entry
  in that list is required. So `safety.h` gets the optional `rx_all` hook from NAP (`opendbc/safety/safety.h`
  `safety_rx_hook`, `declarations.h` `safety_hooks.rx_all`) and BogPilot 0.9.7 (`panda/board/safety.h`): it is called
  for every received message, before the whitelist. It is NULL in every mode except Tesla, where only AP1 uses it to
  keep the last EPB_epasEACAllow value and its time. A missing or stale 0x214 never touches controls_allowed or the
  RX-check health; it only keeps codes 4 and 7 blocked, as before this change. 0x214 has no checksum or counter, so the
  frame is used as received.
- Why: the EPAS keeps codes 3, 4, 6 and 7 latched until it is commanded again. Blocking code 4 or 7 for good turned one
  transient EPAS fault into a lateral lockout for the rest of the drive. Every other code stays blocked, and
  INHIBITED/FAULT/SNA always block.
- Safety-relevant: yes. Stricter than BogPilot 0.9.7, Tinkla and NAP for every error and status value.
- Tests: `opendbc/safety/tests/test_tesla_ap1_epas_refusal.py`, `opendbc/safety/tests/test_tesla_ap1_epas_tmp_fault.py`, `opendbc/safety/tests/test_tesla_ap1_epas_rate_req.py`.
- Credits: BogPilot 0.9.7; Tinkla/BogGyver; NAP (the `rx_all` hook).

## AP1 dashboard speed limit: a rise the car's base map does not know is checked against the camera limit
- Platforms: AP1 Model S and AP1 Model X (`opendbc/car/tesla_ap1/carstate.py`, `opendbc/car/tesla_ap1/speed_limit.py`). Pre-AP is unchanged (no Mobileye, four-argument call).
- Reference behavior: BogPilot 0.9.7 (`selfdrive/car/tesla/speed_limit.py:98-111`, `selfdrive/car/tesla/carstate.py:220-224`) fills the dashboard limit from Mobileye `DAS_fusedSpeedLimit` first, then GTW `UI_mapSpeedLimit`, then `UI_mppSpeedLimit`, with a check only for a fused limit far above the map. Tinkla/BogGyver and NAP read the same fields with no further check. None of them reads `DAS_visionOnlySpeedLimit` or `UI_baseMapSpeedLimitMPS`.
- Signals: `DAS_visionOnlySpeedLimit` (AutopilotStatus 0x399, 16|5, factor 5, 31 = NONE, 0 = UNKNOWN_SNA) and `UI_baseMapSpeedLimitMPS` (UI_driverAssistRoadSign 0x238, multiplexor `UI_roadSign` 3, 8|8, factor 0.25 m/s), both already in `tesla_ap1_can.dbc` (`:682`, `:584`), the same definitions as BogPilot 0.9.7 `opendbc/tesla_can.dbc:677` and `:584` and Tinkla/BogGyver opendbc `9c0b6fe3` `tesla_can.dbc:657` and `:349`. Both were present and live in a recorded AP1 Model S drive.
- Previous behavior here: as in 0.9.7. A recorded drive had the GTW map / mpp limit and then the fused limit go from 25 to 55 while the base map limit read 0 (the map did not know the road) and the camera-only limit still read 25. The dashboard limit became 55 and SLC raised the target to 55 + offset (62 mph) at once; with a car-reported 55 the previous-limit fallback never applies.
- Our behavior: carstate also reads `DAS_visionOnlySpeedLimit` (from the fused frame, stale = no camera limit) and `UI_baseMapSpeedLimitMPS` (only from frames whose `UI_roadSign` is 3; the parser decodes every multiplexed signal of every frame). The base map counts as unknown when it reads 0 or no mux 3 frame arrived within `LIMIT_MAX_AGE_S` (3 s; mux 3 arrives about 2.5 times a second). With the base map unknown, `dashboard_speed_limit_ms`:
  - returns the camera limit when the fused / map candidate is more than 10 mph (15 km/h) above a valid camera limit (`VISION_RISE_TOL_MPH` / `_KPH`). The camera limit is used rather than 0 (unknown) because 0 hands the choice to the SLC fallback setting, and the fallbacks other than Previous Limit go back to the set speed or Experimental Mode, which can be higher; the camera limit is the lower, car-confirmed value with any setting;
  - with no camera limit, ignores a value that comes only from the GTW map / mpp: the limit published on the previous step is kept, except that a lower map value is taken at once. With nothing published yet (0), the map value is taken as before, never 0;
  - leaves a candidate at or below the camera limit, or within the tolerance, unchanged. A lower limit always wins.
  With the base map known (> 0) the result is the previous one. A car that never sends a mux 3 frame in the drive keeps the previous result (the guard needs the base map to have been seen), so a car without that frame does not lose map-only limits. The engage set (pull at limit + offset) uses the same guarded value.
- Map guess (added after a logged mark: residential street, camera reading no sign, base map 0, GTW map and then fused 25 -> 55, SLC 55 + 7 and a stalk pull engaged at 62): with the camera reading no sign, `DAS_fusedSpeedLimit` only echoes the GTW map about 0.2 s later, so the rule above for map-only values now covers a fused value too. With no camera limit, a candidate (fused or map / mpp) is a map guess when the base map is unknown or more than 10 mph (15 km/h) below it: the limit published on the previous step is kept and a lower value is taken at once; with nothing published yet the candidate is returned as before. The base map only counts as known once it has read the same value (> 0, within one 0.25 m/s step) for `BASE_MAP_VALID_S` (1 s): another logged drive had fused jump 15 -> 55 0.4 s before the base map turned valid at 45. Until then carstate passes it as 0. A camera reading or a base map that agrees with the value (within the tolerance) leaves it unchanged. The pull engage set takes the same filtered limit. Con, accepted: on a faster road the car's base map does not know and the camera has not read a sign, the held lower limit stays until either confirms it (a stalk tap sets the travel speed as before).
- Residential cap: a map guess with nothing held yet (start of a drive) is capped at 30 mph (50 km/h) when the car's map calls the road residential (`UI_roadClass` 6, UI_driverAssistMapData 0x3C8, stale = no class). The DBC has no value table for `UI_roadClass`; the mapping is inferred from logged bench drives matched against OSM highway classes (1 freeway with `UI_controlledAccess` 1, 3 ramp / expressway link, 4 primary, 5 secondary / tertiary, 6 residential). Only class 6 is used. A held limit, a camera reading or a base map that agrees are not capped.
- Never-sent base map, kept lenient on purpose: treating a car that never sends 0x238 mux 3 as "base map unknown" would be stricter, but it would change the dashboard limit on such a car (map-only limits would be held or dropped) with no request for that change, and no AP1 Model X drive log is available to check how often that frame is missing there. Only a base map that the car has sent in the drive and that then reads 0 or goes stale turns the guard on.
- Why: a map default of 55 that the car's own base map called unknown, and that the camera contradicted, raised the set by 37 mph with no driver action.
- Safety-relevant: yes (planner speed target). Stricter than 0.9.7, Tinkla and NAP: the result is never above the previous rule's, and never 0 (no limit, which hands over to the SLC fallback) where the previous rule has a limit. No planner, panda, safety, TX or cereal change.
- Tests: `opendbc/car/tesla_ap1/tests/test_ap1_speed_limit_residential_cap.py` (residential cap through the function and the real CarState, the engage-set input), `opendbc/car/tesla_ap1/tests/test_ap1_speed_limit_map_guess.py` (logged sequences replayed through the real CarState: the 4:01 PM residential mark and the 3:41 PM ramp jump stay at the held limit, the three cases the guard already caught, a real sign rise, a base-map-confirmed rise after 1 s, a base map value change, a drop, the engage-set input), `openpilot/selfdrive/controls/tests/test_phase3_slc_map_guess.py` (the mark through Ap1SpeedControl: SLC and the pull engage at 30 mph, 62 without the guard), `opendbc/car/tesla_ap1/tests/test_ap1_speed_limit_base_map_guard.py` (function rules, unchanged four-argument callers over an input grid, real CANParser frames on Model S and X, staleness, other mux frames), `openpilot/selfdrive/controls/tests/test_phase3_slc_base_map_guard.py` (real CarState into Ap1SpeedControl: at or below 30 mph; the same frames without the guard reproduce 62; a real-Params variant).
- Credits: BogPilot 0.9.7 and Tinkla/BogGyver (DBC definitions, source order and the fused-over-map check).

## Steering: Override Sensitivity ships at 2, one step firmer than the unscaled level 3
- Platforms: AP1 Model S, AP1 Model X, Pre-AP Model S (the only cars with the row).
- Reference behavior: earlier builds of this port shipped level 3, the level whose numbers are the detector constants
  (`override.py`: fire torque 2.0 Nm, torque with a fast wheel 1.0 Nm, fire rate 30 deg/s, release 1.0 Nm / 30 deg/s).
- Our behavior: the default (`SENSITIVITY_DEFAULT`, `preap/params.py` DEFAULTS) is 2: scale 1.125, fire torque 2.25 Nm,
  torque with a fast wheel 1.125 Nm, fire rate 31.875 deg/s, release 1.125 Nm / 31.875 deg/s. A missing or bad saved value
  is also 2. What each level 1 to 5 means is unchanged (level 3 is still the unscaled numbers), and so are the clamps, the
  hands flag, the angle error signal, the debounce counts and the panda limits; the panda does not read this setting.
- Saved values: the setting is a file and no install profile, section Reset or full Reset writes it, so a device that
  already saved a level (3 included) keeps it; only a device without the file reads the new default. No migration.
- Why: requested default change.
- Safety-relevant: driver override detection only; a higher torque threshold means a slightly firmer push to take over
  (2.25 Nm, inside the existing 1.5 to 2.5 Nm clamp; level 1 already allowed 2.5 Nm).
  The EPAS hands-on flag still counts as a takeover at any level, and the panda steering limits are unchanged.
- Tests: `test_override_sensitivity.py`, `test_ap1_override_detector.py`, `test_override_sensitivity_row.py`,
  `test_override_sensitivity_default_paths.py`.
- Credits: BogPilot (driver-override detector).

## Steering: the wheel-rate override ignores wheel motion that follows openpilot's own request
- Platforms: AP1 Model S, AP1 Model X, Pre-AP Model S (one shared detector, `override.py`).
- Reference behavior: stock 0.11.2 (and the baseline of this port) treats a wheel rate of 33.75 deg/s or more together with
  1.125 Nm on the column (level 2) for 2 control frames as a driver override, whichever way the wheel moves.
- Our behavior: while openpilot is commanding ANGLE, that RATE signal does not count when the wheel is moving toward the
  commanded angle, or is within 1.0 deg of it (the sign of the error is noise there). A wheel moving away from the command
  or past it still counts, and with no active command nothing changes. The torque signal (2.25 Nm at level 2), the EPAS
  hands flag, the angle error signal, the debounce counts, the release test and the panda limits are unchanged. The panda
  does not read the override detector; no panda change.
- Why: the EPAS torque that openpilot's own fast steering puts on the column read as a hand in logged AP1 drives (a
  hands-free straight road at 17.9 m/s on 1.3 deg of jitter; a 40 dps curve ramp that paused steering mid-turn).
- Safety-relevant: yes, driver override detection. A driver who helps the wheel toward the command with 1.1 to 2.25 Nm is not
  detected by RATE (2.25 Nm or the hands flag still is); a driver who pushes against or past the command is detected as before.
- Tests: `test_ap1_override_detector.py` (`test_rate_*`, `test_torque_and_hands_still_fire_*`, `test_controller_*`).
- Credits: BogPilot (driver-override detector).

## Sidebar: the onroad Vehicle Online box can show CPU instead
- Platforms: all (UI only).
- Reference behavior: onroad, the sidebar's middle box is the vehicle status (VEHICLE ONLINE, or NO PANDA in red) and
  cannot be changed; CPU usage is only on the offroad sidebar, so CPU and RAM cannot both be seen while driving.
- Our behavior: tapping that onroad box switches it between the vehicle status (default) and CPU, and back. CPU is the
  same reading and look as the offroad CPU box: mean of the per-core `cpuUsagePercent` values, white below 70 %, yellow
  from 70 %, red from 85 %, gray "--" on stale data (`sidebar_metrics.py` `_usage` / `device_readings`). The choice is the
  file `SidebarVehicleSlot` ("vehicle" or "cpu"; a missing or unknown value is "vehicle"), read with the other sidebar
  metrics, not every frame. NO PANDA always takes the box back, whatever was chosen, so a missing panda is never hidden.
  While NO PANDA shows, a tap on the box is ignored and the file is not written; when the panda is back the box shows
  the saved choice again, and taps switch it as before.
  Offroad and the default onroad sidebar are unchanged (the default render is pixel-identical).
- Saved values and resets: the full Reset (stock and shipping tables, the Utilities reset) writes "vehicle", and the
  settings backup covers the file. The sidebar has no menu rows, so no section Reset owns it, as with the other
  tap-to-choose sidebar boxes; the AP1 install profile and the legacy speed-limit fill never write it, so a device without
  the file shows the vehicle status.
- Why: requested so CPU and RAM can be seen together while driving.
- Safety-relevant: no (display only; no planner, controls, panda, TX or cereal change). The NO PANDA warning keeps priority.
- Tests: `openpilot/selfdrive/ui/tests/test_sidebar_vehicle_cpu_slot.py`.
- Credits: BogPilot (sidebar metrics).

## Sidebar: the upper box can show Power
- Platforms: all (UI only).
- Reference behavior: the upper sidebar box is Temp only (GOOD / HIGH, or the number in °C or °F), tap-cycled, the same
  offroad and onroad.
- Our behavior: tapping that box also offers Power, on both the offroad and onroad sidebar screens, after status, celsius
  and fahrenheit (`status -> celsius -> fahrenheit -> power -> status`). Power is the current draw from
  `/sys/class/hwmon/hwmon1/power1_input` (microwatts / 1e6, displayed as `%.2f W`), white when valid and gray `--` when
  the file is missing or unreadable, refreshed on the `deviceState` 2 Hz tick like Temp. `deviceState.powerDrawW` already
  reads the same path in `hardware.py` (`get_current_power_draw`) but is not the display source, because a missing file
  is published as 0 W. The hwmon index may differ per device; if `hwmon1` is missing or unreadable, an existence scan of
  `hwmon*/power1_input` uses the first readable file (no invented chip name) and caches the path. Power is opt-in: the
  default remains numeric Celsius, and a missing or unknown `SidebarUpperSlot` file keeps the current
  `NumericalTemp` / `Fahrenheit` mode. Changing those Visuals toggles while Power is showing leaves Power and shows that
  temp mode. While Power is showing, those two params stay at the last temp mode.
- Saved values and resets: the choice is the file `SidebarUpperSlot` ("status", "celsius", "fahrenheit", or "power").
  The full Reset (stock and shipping tables, the Utilities reset) writes "celsius", and the settings backup covers the
  file. The sidebar has no menu rows, so no section Reset owns it, as with the other tap-to-choose sidebar boxes; the
  AP1 install profile and the legacy speed-limit fill never write it, so a device without the file keeps its temp mode.
- Why: requested so current power draw can be seen in the upper box offroad and onroad.
- Safety-relevant: no (display only; no planner, controls, panda, TX or cereal change). A failed read never raises out
  of the sidebar.
- Tests: `openpilot/selfdrive/ui/tests/test_sidebar_power_slot.py`.
- Credits: BogPilot (sidebar metrics; existing `get_current_power_draw` path).

## Onroad pedals: a 3-bar gauge (brake pedal, regen kW, accel request) replaces the pedal icons
- Platforms: all legacy Tesla with openpilot longitudinal (UI, plus car-state inputs on AP1 Model S / X and Pre-AP).
- Reference behavior: daily's pedal icons (bogpilot-tesla paintPedalIcons): a brake and an accelerator pedal whose opacity follows
  measured `aEgo` (Dynamic) or turns on / off (Static), in a 2 x 60 x 120 rect under the accel graph on the driver side.
  Tinkla and NAP have no pedal gauge.
- Our behavior: three vertical bars, 36 / 6 / 36 / 6 / 36 design px in the old 120 x 120 footprint, fill alpha 191 with a
  1 px white outline around each filled segment. RHD mirrors the position and keeps the order. One behaviour, gated by
  openpilot longitudinal, CustomUI and Pedals on Screen (`pedals.policy_from_store`).
  - LEFT, friction brake pedal only: `CarState.deprecated.brake`, 0..1, set by the car state (AP1: the 0x39D rod stroke
    level, section below; Pre-AP: 1.0 / 0.0 from `brakePressed`, or the iBooster swap pedal position, section below).
    Negative = missing -> empty. It is never `aEgo` and never a residual such as max(0, -aEgo - regen).
  - CENTER, regen power: kW = DI_torqueMotor (Nm) x DI_motorRPM x pi / 30000 from DI_torque1 (0x108,
    `tesla_ap1_can.dbc` SG_ DI_torqueMotor 16|13@1- (0.25), DI_motorRPM 32|16@1- (1)), the same mechanical power as
    `regen_aware.regen_power_kw`, kept signed. Regen is negative; the bar fills from 0 to the per-model full scale
    (`REGEN_FULLSCALE_KW_AP1_S`, `_AP1_X`, `_PREAP` = -55 kW each, `pedal_gauge3.py`). Drive power, SNA (-1024 Nm,
    -32768 rpm), NaN or a stale `bogpilotCarState` -> empty (fail closed).
  - RIGHT, acceleration request: the driver's DI_pedalPos (`CarState.deprecated.gas`) while pressed, else OP's
    `carControl.actuators.accel` / `OP_ACCEL_FULL_SCALE` while `longActive`. The driver's pedal wins.
- Colours (`GAUGE3_PALETTE`, requested): driver / not controlling speed: brake #C62828, regen #2E8BFF, accel #3DDC97;
  openpilot: brake #B5838D, regen #8FB3E0, accel #5E8A72. Regen uses the openpilot colour while `longActive`; accel while
  OP's request drives the bar; brake only on AP1 while OP applies the iBooster (`longActive` AND
  `bogpilotCarState.ap1BrakePedalState` == ON AND NOT `brakePressed`, `op_ibooster_applied`). A driver press always
  wins. A colour change needs `SOURCE_HOLD_S` = 0.25 s of steady request, except a change to an active driver input.
  The former blended / share colours (violet, lavender, rose) and the decel scales are removed.
- Regen deadband and smoothing (proposal, UI only): below `REGEN_DEADBAND_KW` = 1 kW of regen the bar is empty (the
  torque decode is within about 1 Nm, about 0.5 kW at highway motor speed); `RegenSmoother` is a first-order low-pass with
  `REGEN_TAU_S` = 0.15 s, reset by a missing sample or a gap over 1 s. Peak regen seen in AP1 drive logs is about 26 kW,
  so plain regen reads about half the bar at -55 kW full scale.
- Dynamic / Static removed: `DynamicPedalsOnUI` and `StaticPedalsOnUI` are no longer read or shown (no child rows, no
  help entry; `phase2_visuals_theme.OMITTED` lists the Dynamic key). Both stay registered, and backup, restore and the
  toggle resets still carry them, so a stored choice survives a downgrade.
- Placement (requested): the footprint is centred on the record / personality column (`pedals.COLUMN_CX` =
  `style.REC_CX` = 126 screen px from the driver-side content edge) at the old height: on the 3X content rect
  (30, 30, 2100, 1020), screen x 99.3 .. 212.7, y 489.0 .. 602.3. `pedal_rect(widget_w, rhd, scale)` returns it in design
  space; the HUD keepout uses the same rect (`pedals.screen_rect`).
- Shared state function (for other screens): `pedal_gauge3.gauge_state(brake_frac, regen_kw, accel_frac, engaged, *,
  full_scale_kw, brake_by_op, accel_by_op, deadband_kw) -> Gauge3` and `paint_gauge3(rect, g, scale)`. The module does
  not import pyray at import time; only the painter does.
- Accel divisor: `OP_ACCEL_FULL_SCALE = interfaces.ACCEL_MAX` (2.0), the clip controlsd applies on every car
  (`get_pid_accel_limits` in `interfaces.py`); tesla_ap1 does not override it, so a full bar is the most OP can command.
- Driver pedal source: `CarState.deprecated.gas` = DI_pedalPos / 100, set in `tesla_ap1/carstate.py` and
  `tesla_ap1/preap/carstate.py` via `tesla_ap1/pedal_signals.py`. DI_pedalPos SNA (raw 255, 102 %) or anything outside
  0..100 % is -1 (missing) and the bar reads 0; before, SNA clamped to a full bar. `gasPressed` is unchanged. The
  deprecated slot keeps the feature modular with no compiled schema change; the desktop replay plot
  (`tools/replay/ui.py`, "gas") is its one other reader.
- Motor torque and RPM on every legacy platform: `bogpilotCarState.ap1MotorTorqueNm` / `ap1MotorRpm` (field names keep
  the ap1 prefix; no schema change) are now filled on AP1 Model X and Pre-AP too, from the same 0x108 signals (Pre-AP
  uses the same chassis DBC). The AP1 planner's regen estimate runs only on `TESLA_AP1_MODELS` (`ap1_planning.py`), so
  publishing the fields on X and Pre-AP changes no control path.
- Stale or missing carState: all bars empty and the colour state resets.
- Why: requested redesign of the onroad pedals (bars, colours and placement chosen by the maintainers).
- Safety-relevant: no (display only; no planner, controls, panda or TX change; the car state only fills unused fields).
- Tests: `openpilot/selfdrive/ui/onroad/bogpilot/tests/test_pedal_gauge3.py`, `test_pedal_bars.py`,
  `test_onroad_hud_features.py` (TestPedals), `test_record_button_placement.py`;
  `openpilot/selfdrive/ui/tests/test_pedals_toggle.py`; `opendbc_repo/opendbc/car/tesla_ap1/tests/test_pedal_gauge_signals.py`,
  `test_pedal_pos_published.py`.
- Credits: BogPilot (pedals widget, regen estimate); stock openpilot (accel limits).

## AP1 brake booster rod stroke (0x39D) for the onroad decel bar
- Platforms: AP1 Model S / X only (DBC, carstate). Pre-AP unchanged (its parser does not register the frame).
- Reference behavior: no BogPilot or NAP definition of 0x39D on these cars. Tinkla/BogGyver opendbc `tesla_can.dbc`
  defines `BO_ 925 IBST_status` (4 bytes, `IBST_brakeInputStroke` 20|10, x0.05, -0.5 mm); that layout differs from the
  16|16 raw stroke used here and is unverified against our logs, so it is not used. The 5-byte Model 3 `IBST_status`
  layout does not match these frames and is not used either.
- Our behavior (from drive-log evidence): `BrakeBoosterStroke` (0x39D) in `tesla_ap1_can.dbc`, chassis bus 0, 4 bytes,
  25 Hz. Byte 0 `brakeBoosterChecksum` = (0x9D + 0x03 + byte 1 + byte 2 + byte 3) & 0xFF (the Tesla sum checksum);
  byte 1 low nibble `brakeBoosterCounter` (+1 mod 16, high nibble always 0); bytes 2-3 `brakeRodStroke`, a unitless
  16-bit little-endian rod stroke. Evidence: every logged AP1 frame (about 6 M) passed that checksum with DLC 4; a replay
  window rechecked here gave 100 % checksum pass, no counter skips, 25.0 Hz, rest mode 174 and a peak of 5470.
- Capture: derived from maintainer drive logs (AP1 Model S); the capture list (which drives) is kept privately by the maintainers.
- Carstate: `CarState.deprecated.brake` = clamp((stroke - `BRAKE_STROKE_REST`) / (`BRAKE_STROKE_TOP` - REST), 0, 1) in
  `tesla_ap1/brake_level.py`, REST = 174 (the rest mode; 168 was also seen and clamps to 0), TOP = 5631 (21 x 256 + 255,
  the top of the hardest logged press). -1 (`BRAKE_LEVEL_MISSING`) when the frame is missing, older than 0.5 s or fails
  the checksum, which is checked in Python because the parser has no checksum hook for this DBC (registering one would
  also start checking the existing DAS frames; not done). Registered with frequency 0, so a car without the frame does
  not trip `canValid`. The deprecated slot avoids a compiled schema change; nothing else reads it.
- Not known: no calibrated unit (pressure or mm), and a panic / ABS stop may exceed TOP (the bar then pegs).
- Why: requested. The 3-bar gauge's left (brake pedal) bar height is this level; missing or stale leaves it empty.
- Safety-relevant: no. Receive only, display only: no controls, planner, panda safety or TX change; the panda safety
  modes do not reference 0x39D.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_ap1_brake_booster_stroke.py`, `test_pedal_bars.py`.
- Credits: drive-log evidence (BogPilot); Tesla sum checksum as in opendbc's Tesla checksum helper.

## Pre-AP iBooster swap (0x554) for the onroad brake bar
- Platforms: Pre-AP Model S only, with the new Vehicle Controls toggle "Pre-AP: iBooster Swap" (`TeslaHasIBooster`,
  file-backed in the Pre-AP params, default off; hidden on AP1, which has the factory iBooster and 0x39D).
- Reference behavior: Tinkla / BogGyver openpilot `501c7de` `selfdrive/car/tesla/carstate.py` lines 115, 212-215 and
  653-662: with `TinklaHasIBooster` it subscribes ECU_BrakeStatus on bus 0 with frequency 0 and sets the panda iBooster
  flag, but `ret.brake` stays 0, so the level is never shown. Layout from BogGyver opendbc `9c0b6fe` `tesla_can.dbc`
  lines 917-924 and 1380-1383: BO_ 1364 ECU_BrakeStatus, 5 bytes; BrakePedalPosition 20|12@1+ (0.015625,-5) [0|47] mm,
  BrakeOK 16, DriverBrakeApplied 17, BrakeApplied 18, Status 12|4, Brake_Counter 8|4, Brake_Checksum 0|8.
  NAP `e99f4dc75` `nap_params.py` lines 31-32 define `NAPiBoosterEnabled` and `NAPBrakeFactor`, but nothing reads them;
  neither is used or migrated here.
- Our behavior: the same message, copied without changes, in `tesla_ap1_can.dbc` (BO_ 1364 plus its VAL_ lines). With the
  toggle off the brake bar is binary (1.0 while pressed). With it on, `preap/carstate.py` adds ECU_BrakeStatus to the
  chassis parser as OPTIONAL (no `canValid` effect) and the bar is clamp(BrakePedalPosition /
  `IBOOSTER_PEDAL_FULL_MM`, 0, 1) (`preap/ibooster.py`). Missing, older than `IBOOSTER_MAX_AGE_S` = 0.5 s, BrakeOK = 0 or
  Status != 0 -> -1 (empty bar). `brakePressed` still comes from BrakeMessage / DI_brakePedal only. The checksum is not
  checked (display only; the parser has no checksum hook for this DBC).
- Provisional: `IBOOSTER_PEDAL_FULL_MM` = 47 (the top of the reference DBC range) and the 0.5 s age, until a capture from
  a swapped car exists.
- Not done: no panda flag, panda safety or TX change (Tinkla's `FLAG_TESLA_HAS_IBOOSTER` is not ported).
- Why: requested, so a Pre-AP car with an iBooster swap shows a proportional brake bar.
- Safety-relevant: no. Receive only, display only; the message is parsed only with the toggle on.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_pedal_gauge_signals.py`,
  `openpilot/selfdrive/ui/tests/test_preap_pedal_cal.py` (vehicle row), `test_phase3_system_feature_archive.py`.
- Credits: Tinkla / BogGyver (message layout, TinklaHasIBooster).

## Onroad record button: one fixed spot between the pedal bars and the personality label
- Platforms: all (UI only).
- Reference behavior: the record button sits at design y 696 on the driver side, x aligned with the stock DM corner.
- Our behavior: one fixed spot. The button centre sits halfway between the pedal bars' bottom edge (`pedals.pedal_rect`,
  the bars' layout rect, used whether or not the bars are drawn) and the cap top of the driving-personality label
  (`style.record_center_y`, from the label placement hud_compose and paint_personality use: DM_CORNER_OFF, CLUSTER_D,
  PILL_LABEL_SPACE / PAD / SIZE), so the gaps above and below the button are equal (about 49 px on the 2160 x 1080
  screen, 26 px lower than before). The position takes no pedals-gate input, so the button does not move when the bars
  are switched on or off. x, size and RHD mirroring are unchanged. One rect (`style.record_hit_rect`) is the tap target,
  the drawn box and the lead-label keepout.
- Why: requested placement.
- Safety-relevant: no (display / tap position only).
- Tests: `openpilot/selfdrive/ui/onroad/bogpilot/tests/test_record_button_placement.py`.
- Credits: BogPilot (record button, personality cluster).

## Conditional Experimental Mode removed
- Reference behavior: BogPilot 0.9.7 ships Conditional Experimental Mode (CEM): the planner turns Experimental Mode on by itself when set conditions hold (speed, curves, leads, a predicted stop, a turn signal), publishes the reason in `CEStatus`, shows an onroad status badge, and the AP1 stalk hold flips the `CEStatus` override instead of Experimental Mode while CEM is on. Upstream 0.11.2 has no CEM.
- Our behavior: CEM is removed on every car. The full port is maintained separately, with a list of its files, params and call sites, for a possible 0.11.0 LTS port. In this build:
  - Settings: no "Conditional Experimental Mode" entry on the Gas / Brake page (`phase3_gas_brake.root_entries`, `phase3_long_accel_settings.gas_accel_entries`), and `ConditionalExperimental` is no longer one of the page's controls.
  - Planner: `phase3_long_accel.CEM_REMOVED` makes `Conditions.read` return None, so `LongAccelPort.update` never returns a conditional flag, `cem.red_light` stays off and the force-stop observer uses its own model filter, as it already did with CEM off. `publish_status` never writes `CEStatus`.
  - Stalk: `phase3_stalk_controls.cem_is_on` is always False, so the hold always flips the regular `ExperimentalMode`.
  - Onroad: the CEM status badge (`phase3_cem_status.read_status`) is always hidden.
  - Params: every `CE*` key, `CEStatus` and `ShowCEMStatus` stays registered and the `Phase3CEMEnabled` marker stays a known file key, so a value saved on a device, a restored backup, or a reset that writes `ConditionalExperimental` 0 stays harmless. Nothing reads them for driving.
  - Regular Experimental Mode is unchanged: the toggle, the planner's model input (`selfdriveState.experimentalMode`), camera switching and the icons.
- Why: the CEM port is not wanted on this build; it was already off on every legacy Tesla (entry "Conditional Experimental Mode off on every legacy Tesla" above).
- Safety-relevant: no new behaviour. With the shipped legacy Tesla settings (CEM off) the planner inputs are identical before and after; with CEM saved on, Experimental Mode only follows the driver's own toggle.
- Tests: `openpilot/selfdrive/ui/tests/test_cem_removed.py`, `openpilot/selfdrive/ui/tests/test_stalk_gaps.py`, `openpilot/selfdrive/controls/tests/test_gas_brake_mounts.py`, `openpilot/selfdrive/controls/tests/test_gas_brake_stop_defaults.py`; CEM behaviour tests in `test_phase3_long_accel.py` and `test_phase3_long_accel_settings.py` are skipped while `CEM_REMOVED` is set.
- Credits: BogPilot (CEM port, maintained separately).

## Sidebar home mark: ring top rebuilt from the mark's own bottom half
- Reference behavior: the sidebar home button draws the BogPilot theme mark `bogpilot/button_home.png` (360 x 360) at HOME_BTN (180 x 180), scale 0.5, bilinear.
- Our behavior: the sidebar draws `bogpilot/button_home_ring.png`, made from `button_home.png` only: inside the ring band (radius 140 px and out from the centre; the road art ends at 136.9 px) the top half is the vertical mirror of the bottom half. Every other pixel is the shipped file's, which stays unchanged in the tree and is the fallback.
- Why: in the shipped file the ring is thinner and hard-edged at the top (6 px over half alpha with a 1 px outer edge, against 8 px and a 3 px edge at the bottom). Drawn at 2160 x 1080 that is 3.06 px against 3.53 px with no edge softening, which looks like a clipped, aliased top. The draw path is not the cause: the asset has 25-27 px of transparent padding, the draw is exactly 2:1 at integer positions (the render matches an ideal 2 x 2 box downscale within 0.5/255), there are no mipmaps to blur it, and no scissor covers the button (the metric boxes' scissors stop at y 780; the logo starts at y 872). After the change the ring is 3.53 px top and bottom with the same edge, and the logo keeps 12-13 px inside the button and 52 px above the screen bottom.
- Safety-relevant: no (display only).
- Tests: `openpilot/selfdrive/ui/tests/test_sidebar_logo_ring.py`.
- Credits: BogPilot theme (the mark).

## Onroad Camera View: Auto, Standard and Wide (no Driver)
- Platforms: all car types (UI only).
- Reference behavior: BogPilot 0.9.7 / `e493b5cb7` offers Camera View Auto, Driver, Standard and Wide (`CameraView` 0, 1, 2, 3). Driver (1) shows the cabin camera as the onroad view. Its Auto switches to the wide camera below 10 m/s and back above 15 m/s. Upstream openpilot 0.11.2 has no setting; it always does what Auto does here, with 5 m/s and 10 m/s.
- Our behavior: the options are Auto, Standard and Wide (`toggle_metadata.py` CameraView, with a `value_map` so the stored codes stay 0, 2 and 3). Driver is not offered. A saved 1, or any value that is not 0, 2 or 3, reads as Auto through `selfdrive/ui/bogpilot/camera_view.normalize`; nothing is written back. Auto is upstream 0.11.2 unchanged (`onroad/augmented_road_view.py` `WIDE_CAM_MAX_SPEED` 5.0 m/s, `ROAD_CAM_MIN_SPEED` 10.0 m/s, only in Experimental Mode and with the wide stream available, current stream kept in between; narrow otherwise).
- BogPilot > Appearance has a "Camera View" row (Auto / Standard / Wide) under Quality of Life Visuals (`layouts/settings/bogpilot_visuals.py`; `toggle_metadata.py` is still not rendered). Onroad, `augmented_road_view._switch_stream_if_needed` reads it through `camera_view.selected_view` (ParamStore, 2 s cache): Standard holds the narrow road camera, Wide the wide one (narrow if there is no wide stream), Auto is the upstream code above. Quality of Life Visuals off, a missing store or a read error means Auto. The setting is not tuning-level gated (the row is always shown under its parent).
- Registered default: `CameraView` registers 0 (Auto, the stock behavior; `e493b5cb7` registers 3, Wide), in `common/bogpilot_params.py`, the generated `params_keys_bogpilot.h`, `ui/bogpilot/bogpilot_defaults.py` and the feature spec. The manager stores it on first boot, so a fresh install of any car starts on Auto, and both settings resets write 0 (the shipping reset takes the registered default, the stock reset the stock 0). A value already saved on a device is kept: 2 stays Standard and 3 stays Wide, which includes a 3 stored by an earlier build's default on a car the AP1 profile does not cover (Pre-AP, Model X, non-Tesla). A saved 1 (Driver) still reads as Auto. The AP1 profile's one-time Auto write is unchanged.
- The cabin camera is still shown in reverse (`QOLVisuals` and `DriverCamera`; `layouts/main.py` `_update_reverse_camera`, `bogpilot/reverse_camera.py`, `onroad/reverse_camera_view.py`) and from Settings > Device > Cabin Camera (PREVIEW). Neither reads `CameraView`.
- Why: the maintainer asked for Driver to go from the onroad choices. The cabin view stays where it is used: in reverse and in the Settings preview.
- Safety-relevant: no. Display only; nothing in controls or monitoring reads `CameraView`.
- Tests: `openpilot/selfdrive/ui/tests/test_camera_view_options.py`, `openpilot/selfdrive/ui/tests/test_reverse_camera.py`.
- Credits: BogPilot 0.9.7 / `e493b5cb7` (options and codes), upstream openpilot 0.11.2 (Auto switching and its default), BogPilot (the wiring: Standard / Wide hold one stream, Driver aside).

## Longitudinal: legacy Tesla cruise accel uses the 0.9.7 acceleration profiles by default
- Platforms: AP1 Model S, AP1 Model X, AP2 / AP2.5 Model S and Model X, and Pre-AP Model S (`openpilot/common/bogpilot_ap1_profile.py` `LEGACY_TESLA_PLATFORMS`). Every other car keeps the stock cruise limit unless the driver adopts the profiles in the Gas / Brake page.
- Reference behavior: stock openpilot 0.11.2 caps cruise acceleration at [1.6, 1.2, .8, .6] m/s^2 over 0 / 10 / 25 / 40 m/s (`selfdrive/controls/lib/longitudinal_planner.py:32-33` `A_CRUISE_MAX_VALS` / `A_CRUISE_MAX_BP`). BogPilot 0.9.7 applies its acceleration profiles instead (`04d560f3e` `bogpilot_acceleration`).
- Our behavior: on the legacy Tesla platforms the Acceleration / Deceleration / Human-Like group is live without a UI re-select (`selfdrive/controls/lib/phase3_long_accel.py:63-68` `profiles_default_on`, used by `profiles_adopted` at `:71-72`), while Longitudinal Tuning stays on (registry default `1`, `common/bogpilot_params.py:229`). The cruise maximum then comes from `Profiles.limits` (`phase3_long_accel.py:102-109`):
  - Standard (0): [2, 1.6, .8, .6] over 0 / 10 / 25 / 40 m/s (`:109`).
  - Eco (1): [2, 1.5, 1, .8, .6, .4, .2] over 0 / 5 / 10 / 15 / 20 / 25 / 40 m/s (`:103`).
  - Sport (2), the default: [3, 2.5, 2, 1.5, 1, .8, .6] over 0 / 5 / 10 / 15 / 20 / 25 / 40 m/s (`:105`). It is the registry default (`common/bogpilot_params.py:42` `AccelerationProfile` `2`) and the value the one-time legacy Tesla write uses (`common/bogpilot_ap1_profile.py:559`). Sport is higher than Standard and stock below 25 m/s and the same as both at 25 m/s and above.
  - Sport+ (3): [4, 4, 2] over 0 / 5 / 20 m/s (`:107`).
  - Human-Like Acceleration is on by default (`common/bogpilot_params.py:193`). It lowers that maximum at low set speeds and small speed errors (`phase3_long_accel.py:110-112`), so the cruise plan only goes above the stock cap where a large speed error allows it.
- Why: the maintainer drove these cars on 0.9.7 with these profiles, so the legacy Tesla platforms keep that acceleration. It is intentional, not a planner regression: a Pre-AP planner's cruise acceleration goes past the stock cap during a large speed error.
- Safety-relevant: comfort only; it sets the cruise acceleration ceiling, not braking. Car code and panda are unchanged. Turning Longitudinal Tuning off (also what "Reset to stock" writes) returns these cars to the stock limit.
- Tests: `openpilot/selfdrive/controls/tests/test_phase3_long_accel.py`; `openpilot/selfdrive/controls/tests/test_gas_brake_stop_defaults.py` keeps its stock-equality planner checks on a non-legacy car for this reason.
- Credits: BogPilot 0.9.7 (`04d560f3e`, the profile tables); comma.ai openpilot (MIT) for the stock cruise limit.

## Onroad UI: 88 mph flame tracks start at the passing car and run down the lane
- Platforms: all cars with an adjacent-lane radar lead source (`bogpilotRadarState`); UI only.
- Reference behavior: BogPilot `selfdrive/ui/qt/onroad/bsm_flame_tracks.h` `paintTracks` lights the adjacent lane from its near end and runs the front away from our car over the first 0.6 s (its lane polygon puts the near edge first), then fades the tracks out over the last 1.2 s. Neither it nor the earlier 0.11.2 port (`paint_tracks`, which indexes the 0.11.2 polygon from its far end) starts at the passing car.
- Our behavior: the trigger, 3 s burn, toggle (`BSMFlameTracks`) and palette are unchanged. When the burn starts, the tracks are anchored on the passing car: the adjacent lead's screen point from `BlindspotOverlay._bp_adjacent_points` (`onroad/bogpilot/bogpilot_model.py`, the same calibrated projection and checks as the adjacent lead box in `lead_lockon.py`). A ring flashes at the car, the twin tracks run down the lane to the bottom of the screen in 0.5 s with flame tongues streaming down, and they burn out from the car end downward over the last 1.2 s (`flame_tracks.paint_trail_from_car`). The top of the trail follows the car while it burns (`TRAIL_FOLLOWS_CAR`). If the car is so low on screen that fewer than two lane points are below it, the two nearest lane points are extended down instead.
- Fail-closed: no car point at ignition means the earlier `paint_tracks` draws that whole burn; a frame without a finite car point draws `paint_tracks` for that frame. Toggle off draws nothing. No new signal: the anchor is the existing `bogpilotRadarState` lead position.
- Known, unchanged: `paint_tracks` (now only the fallback) keeps its far-end indexing, so its distance fade is reversed relative to the Qt reference.
- Why: the maintainer asked for the flames to start where the car actually is when they light and to head toward the bottom of the screen.
- Safety-relevant: no. Display only; nothing in controls reads it.
- Tests: `openpilot/selfdrive/ui/onroad/bogpilot/tests/test_flame_trail_from_car.py`, `test_flame_tracks_logic.py`, `test_adjacent_leads_bsm.py`, `test_release_adapters.py`.
- Credits: BogPilot (`bsm_flame_tracks.h`: trigger, burn timing, track geometry and palette); BogPilot (anchor on the passing car, down-lane direction).

## radard: AP1 Bosch radarTracks frequency floor is 6.69 Hz
- Platforms: AP1 Model S and AP1 Model X only (`is_ap1_family`). Pre-AP and every other car stay at the stock 8.0 Hz floor.
- Reference behavior: none of the three references puts an average-rate floor on the Bosch radar. BogPilot 0.9.7
  excludes `radarState` from controlsd's avg-freq check (`selfdrive/controls/controlsd.py:117`) and drives radard
  from the radar itself. Tinkla/BogGyver radard cannot check average frequency because the radar sets the timing
  (`selfdrive/controls/radard.py:199`). NAP excludes `liveTracks` from `all_checks` because it arrives at radar
  rate, 8 Hz for Bosch, not the 20 Hz SubMaster (`selfdrive/controls/radard.py:233-236`).
- Our behavior: radard keeps the SubMaster alive window (0.5 s), `valid`, max 24 Hz, `canError`, `radarFault`,
  the CANParser timeouts and the Pre-AP fail-closed path unchanged. On AP1 only, it lowers the radarTracks
  FrequencyTracker `min_freq` from 8.0 Hz to `AP1_RADARTRACKS_MIN_FREQ_HZ` (6.69 Hz), a lower-only override in
  SubMaster. `cereal/services.py` is not changed, so the alive window stays 0.5 s for every car. The AP1 Bosch
  radar was measured at 7.4-12.6 Hz depending on track count (about 12 Hz below 10 tracks, 7.4-7.8 Hz at 28-30
  tracks); the stock 8.0 Hz floor was raising commIssue in dense traffic while the radar was still publishing.
- Measured basis for 6.69 Hz: across a 42-route, 14-day set of AP1 bench drives, the slowest 20-sample
  FrequencyTracker average was 6.996 Hz, while engaged with 28 tracks, and the slowest 200-sample average was
  7.602 Hz. The tracker stays valid while either its 200-sample or its 20-sample average is in range
  (`openpilot/cereal/messaging/__init__.py` `FrequencyTracker.valid`), so it goes invalid only when both
  are below the floor. Taking the higher of the two windows, the worst value while engaged leaves about
  1.25 Hz of margin above 6.69 Hz; the 20-sample window alone, at its worst, is about 0.31 Hz above it.
  6.69 Hz was chosen over 5.0 Hz (more margin) and 7.0 Hz (no margin). Replaying that set,
  the stock 8.0 Hz floor raised 3 engaged invalid spans (8.24 s); 6.69 Hz and 5.0 Hz raised none.
- Why: a healthy AP1 radar can sit between 7.0 and 8.0 Hz with a full track list, which is not a dropout. A
  sustained 6 Hz or slower stream still goes invalid (unlike ignoring the average-frequency check). A 0.5 s gap
  is still a fail.
- Safety-relevant: yes, a liveness check. The 6.69 Hz floor is stricter than all three references, which have
  no radar rate floor. Panda safety is unchanged.
- Tests: `openpilot/cereal/messaging/tests/test_min_freq_override.py`,
  `openpilot/selfdrive/controls/tests/test_ap1_radartracks_min_freq.py`; Pre-AP missing-radar canError remains
  in `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_bosch_radar.py`.
- Credits: BogPilot 0.9.7 (controlsd.py radarState `ignore_avg_freq`); Tinkla/BogGyver (radard.py radar-timed
  SubMaster); NAP (radard.py excluding liveTracks from all_checks); measured AP1 Bosch rate.

## Settings: values saved under the pre-rename FrogPilot* key names are carried over before the manager clears params
- Platforms: all (manager startup, settings storage only).
- Reference behavior: BogPilot 0.9.7 registers the FrogPilot-prefixed keys itself (`common/params.cc`: `FrogPilotApiToken`, `FrogPilotStats`, `FrogPilotDrives` and the rest), so nothing is renamed or migrated.
- Our behavior: those keys are registered here under BogPilot-prefixed names. On the first boot after an update, `openpilot/system/manager/manager.py` `manager_init` calls `bogpilot_startup.before_clear` before any `clear_all`. It copies the 8 persistent old values (table `LEGACY_PARAM_RENAMES` in `openpilot/system/bogpilot/legacy_migration.py`) to the new names, reading the old names as plain files; they are never registered. `clear_all` then removes the old files as unknown names, as before. A new key that already holds a value is never overwritten, the 4 old clear-on-start keys (`FrogPilotCarParams`, `FrogPilotToggles`, `FrogPilotTogglesUpdated`, `FrogPilotTuningLevels`) are not carried over, and other unknown files are still deleted. `before_defaults` runs the same migration again (a no-op once its done marker exists) for values kept only under the BogPilot file store. Only key names and exception types are logged, never values.
- Why: the migration used to run after `clear_all`, which had already deleted the old files, so stats, the dongle id and the API token saved under the old names were lost unless a copy was in the file store.
- Safety-relevant: no. Settings and stats only; nothing in controls or panda changes.
- Tests: `openpilot/system/manager/test/test_param_migration_clear_order.py`, `openpilot/system/bogpilot/tests/test_legacy_migration.py`.
- Credits: BogPilot 0.9.7 (its FrogPilot* key names).

## Update splash: what's-new notes from the incoming build, cut to fit the comma 3X splash
- Platforms: comma 3X in this build (offroad update splash and the Software Install row). The comma 4 compact update
  alert reads the same notes.
- Reference behavior: BogPilot 0.9.7 `system/updated/updated.py` `parse_release_notes` keeps the first RELEASES.md
  section of the incoming build in `UpdaterNewReleaseNotes`, and the Qt update alert shows it in a word-wrapped,
  scrollable label (`selfdrive/ui/qt/widgets/offroad_alerts.cc` `UpdateAlert`). NAP has the same `parse_release_notes`,
  and its compact update alert points to blog.comma.ai instead of showing notes
  (`selfdrive/ui/mici/layouts/offroad_alerts.py`). Tinkla/BogGyver was not checked for this entry.
- Our behavior: `openpilot/common/release_notes.py` reads the first RELEASES.md section, and
  `openpilot/system/updated/updated.py` `parse_release_notes` stores it from the incoming build in
  `UpdaterNewReleaseNotes` and from the running build in `UpdaterCurrentReleaseNotes`. A missing, empty or unreadable
  file gives empty notes, so the splash shows its "No release notes available." fallback. The compact update alert shows
  the notes instead of the blog link. When the section would not fit the comma 3X splash without scrolling, the stored
  notes keep only the whole lines that fit, from the top, and end with a "..." item; an item that only introduces dropped
  sub-items is dropped with them. The full section stays in RELEASES.md. The 3X update alert sizes its scroll range
  and notes area from the wrapped notes as drawn, so every stored line is drawn and can be scrolled to.
- Why: the notes are where a driver sees what changed. The stock 3X update alert measured its scroll range from the
  unwrapped text, so a long section was cut off mid-line and its end could not be scrolled to. The alert now measures
  the wrapped notes, and the cut keeps them on one screen. The cut at a whole line is our own addition; no reference
  does it.
- Safety-relevant: no (offroad UI only).
- Tests: `openpilot/common/tests/test_release_notes.py`, `openpilot/selfdrive/ui/tests/test_update_whats_new.py`
  (the headless render checks measure the stored notes against the 1920 x 580 px notes area and the alert's scroll
  range against the wrapped notes).
- Credits: BogPilot 0.9.7 (incoming-build notes on the update alert); NAP (the same updater parse).

## First install: Driver Camera in Reverse on, Experimental Mode confirmed and starting in Chill
- Platforms: all. Driver Camera in Reverse is a registered default for every car. The stalk switch that the
  Experimental Mode confirmation enables works on the AP1 Model S and the AP1 Model X, both with openpilot
  longitudinal on (the Model X reuses the Model S stalk signals, which the code notes are not yet checked on a real
  Model X log); on other cars the confirmation does nothing.
- Reference behavior: BogPilot 0.9.7 ships `DriverCamera` off, with stock value off, and `ExperimentalModeConfirmed`
  off (the 367e1fe default table, `openpilot/common/tests/fixtures/bogpilot_defaults_367e1fe.json`). In NAP, and in this
  tree before this change, `ExperimentalModeConfirmed` is written only by the Experimental Mode confirmation dialog in
  settings (`selfdrive/ui/layouts/settings/toggles.py`). NAP has no `DriverCamera` key and no first-install default for
  these keys. Tinkla/BogGyver was not checked for this entry.
- Upstream: the openpilot 0.11.2 snapshot this tree is based on has the keys from before upstream #39043:
  `ExperimentalMode` with no default (Chill) and `ExperimentalModeConfirmed` set by the settings dialog
  (`openpilot/common/params_keys.h:43-44`, unchanged here). Upstream #39043 later made Experimental Mode default on and
  removed the confirmation. This tree does not follow it. BogPilot commits 1eceba064 (registry default off),
  1949ab37f (AP1 profile exclusion), b01ff8563 and fce00b1dd (stalk hold gate and the "confirm in Settings" alert) use
  the key.
- Our behavior:
  - Driver Camera in Reverse: `DriverCamera` registers default "1" and stock value "1"
    (`openpilot/common/bogpilot_params.py`, `params_keys_bogpilot.h`, so the prebuilt `libparams_c.so` and the services
    that embed the key table were rebuilt). `manager_init` writes it only when the key is unset. A device upgraded from
    an earlier build already stores its value ("0" unless changed) and keeps it. "Reset toggles to default" sets it on.
  - Experimental Mode: `openpilot/common/bogpilot_fresh_defaults.py` runs from `bogpilot_startup.before_defaults`, before
    `manager_init` writes the registered defaults. It acts only when `HasAcceptedTerms` is unset, which is true only
    on a device that has never booted this software. That same boot's default loop stores `HasAcceptedTerms`, so no
    later boot and no upgrade counts as fresh. A pending toggle reset is never treated as a fresh install. Each key is
    written only if it is still unset:
    - `ExperimentalMode` off, so driving starts in Chill. `LongitudinalPersonality` keeps its Standard default.
    - `ExperimentalModeConfirmed` on, only while `FRESH_INSTALL_CONFIRM_EXPERIMENTAL` is `True` (one switch).
- Why: maintainer decision for the next build. The camera shows in reverse from the first drive, and the stalk
  hold-pull / hold-push switches between Chill and Experimental on the first drive. Without the confirmation,
  `apply_experimental_toggle` (`opendbc_repo/opendbc/car/tesla_ap1/phase3_stalk_controls.py`) ignores the hold and
  raises `experimentalModeUnconfirmed` until the settings dialog has been accepted once.
- AP1 profile: `openpilot/common/bogpilot_ap1_profile.py:92` lists `ExperimentalModeConfirmed` in `NEVER_PROFILE_KEYS`
  (device bookkeeping), so the AP1 profile never carries it. That is unchanged. The first-install write is outside the
  profile. On a new install the Experimental Mode confirmation dialog is treated as already accepted. Upgrades keep the
  dialog until it is accepted.
- Safety-relevant: no change to controls, the panda or CAN. The stalk switch still requires `experimental_supported(cp)`
  (AP1 Model S, not dashcam, openpilot longitudinal), `selfdrived` still drops `ExperimentalMode` without openpilot
  longitudinal, and the settings toggle stays disabled there. The driver remains responsible; Experimental Mode is
  still alpha.
- Tests: `openpilot/common/tests/test_bogpilot_fresh_defaults.py` (both switch settings),
  `openpilot/common/tests/test_bogpilot_params.py`, `openpilot/common/tests/test_prebuilt_params_keys.py`.
- Credits: BogPilot 0.9.7 (the default table); NAP (the dialog-only confirmation).

## Pre-AP Comma Pedal status: written by CarState, so the settings row works with openpilot off
- Platforms: Pre-AP Model S only (Settings > BogPilot > Vehicle Settings > Vehicle Controls "Comma Pedal" row and the Calibrate Pedal button).
- Reference behavior: BogPilot 0.9.7 writes the `PedalDetected` file from the Pre-AP CarController
  (`selfdrive/car/tesla/preap/carcontroller.py:73-80`), and the 0.9.7 settings row reads that file with no freshness
  check (`frogpilot/ui/qt/offroad/vehicle_settings.cc:611`). Until this change 0.11.2 did the same, plus a `PedalSeenTs`
  heartbeat, from `PreApCarController._update_detection_and_calib`.
- Our behavior: `PreApCarState._mirror_pedal_status`
  (`opendbc_repo/opendbc/car/tesla_ap1/preap/carstate.py`) writes `PedalDetected` every update and the heartbeat at most
  once a second, right after the GAS_SENSOR (0x552) detection and its 0.5 s IDX timeout. The heartbeat is `PedalSeenTs`
  (wall clock) plus `PedalSeenMono` (`time.monotonic()`), and the once-a-second throttle runs on `time.monotonic()`. The
  CarController no longer writes these files; the driver-press calibration still runs there. The row still needs
  `PedalDetected` and a heartbeat under 3 s old (`calib.pedal_live`); either stamp counts, so a wall-clock jump (the
  device setting its time from GPS or the network) neither stops the writes nor hides a live pedal. A write error is
  ignored, as before.
- Why: card runs CarState whenever the car is started, but the CarController only runs when openpilot is controlling
  the car. With the "Enable openpilot" toggle off, a passive or dashcam start, or controlsd not up, the files were never
  written, so a pedal that was on the bus and counting showed "Not detected" and Calibrate stayed greyed out. A replay
  of a Pre-AP drive (pedal on bus 2) through CarState alone showed "Not detected" before this change and live after it.
- Safety-relevant: no. Display only. Detection, `preapPedalDetected`, cruise availability, the pedal command (0x551),
  the panda safety mode and every TX are unchanged; nothing reads these files for control.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_pedal_status_mirror.py` (written with no CarController,
  bus 0 and 2, iBooster toggle on and off; no pedal and a stuck counter stay Not detected; a pedal that stops goes Not
  detected; the 3 s staleness; the 1 s heartbeat throttle; wall-clock jumps back and forward; a read-only params dir;
  the controller no longer writes),
  `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_pedal.py` (calibration unchanged).
- Credits: BogPilot 0.9.7 (the `PedalDetected` mirror and the settings row).

## Pre-AP Calibrate Pedal: parked means Park and below 0.1 m/s, not carState.standstill
- Platforms: Pre-AP Model S only (Settings > BogPilot > Vehicle Settings > Vehicle Controls "Calibrate Pedal" button and the guided calibration screen).
- Reference behavior: BogPilot 0.9.7 has no parked check in the UI. The Calibrate button is always enabled and only shows a
  "Park, foot off the pedal" confirmation before arming (`frogpilot/ui/qt/offroad/vehicle_settings.cc:284-294`), and the
  0.9.7 CarController capture does not check speed or gear (`selfdrive/car/tesla/preap/carcontroller.py:72-114`).
- Our behavior: with the car on, Calibrate is enabled only while the car is in Park and `|vEgo|` is below 0.1 m/s
  (`openpilot/selfdrive/ui/bogpilot/preap_pedal_cal.py`, `car_moving` / `car_state_moving`; wired in
  `openpilot/selfdrive/ui/bogpilot/phase2_vehicle.py`). Any other gear, including an unknown gear, or a missing or
  non-finite speed blocks it with the existing "Put the car in Park first" message, and a running calibration is cancelled
  without writing anything. Offroad, a heard pedal still allows it, as before. The gear is compared with the car structs
  `GearShifter` enum.
- Why: the gate used to read `carState.standstill`. On Pre-AP that is the DI cruise STANDSTILL state, not a speed test
  (`opendbc_repo/opendbc/car/tesla_ap1/preap/carstate.py:241`, from fce00b1dd), so it is False in Park with cruise off.
  The page then treated a parked car as moving, and Calibrate stayed greyed out whenever the car was on, even with the
  pedal heard and the row showing "Needs calibration".
- Safety-relevant: no for control. UI only: `carState.standstill`, the pedal command (0x551), the panda safety mode and
  every TX are unchanged. The gate stays stricter than 0.9.7 (Park and stopped, checked before and during calibration).
- Tests: `openpilot/selfdrive/ui/tests/test_preap_pedal_cal_moving.py` (Park at rest with cruise off allowed; 2 m/s blocked;
  drive, neutral, reverse and unknown at rest blocked; offroad allowed; pedal not heard blocked with the existing message;
  the session stops when the car leaves Park; real carState messages, built and read back; the real page with its own
  wiring under headless raylib).
- Credits: BogPilot 0.9.7 (the calibration flow and the "Park, foot off the pedal" instruction).

## Pre-AP pedal calibration: the zero is read where the car first sees throttle, never below the rest noise
- Platforms: Pre-AP Model S with a Comma Pedal (the guided Calibrate Pedal capture).
- Reference behavior: Tinkla `selfdrive/car/tesla/pedal_calibrator/calibratePedal.py` (BogGyver/openpilot tesla_unity_dev @ 501c7de)
  averages 100 pedal frames at rest with DI_pedalPos at 0 (`:210`, `:318-323`, `:340-347`) and saves that mean only as
  `TeslaPedalCalibMin` (`:436`). It then sweeps a commanded pedal value up and saves the value where DI_pedalPos first goes above 0,
  fine-tuned to DI 0.4 %, as `TeslaPedalCalibZero` (`:362-364`, `:396-399`, `:444`), the value at DI 99.6 % as `TeslaPedalCalibMax`
  (`:354`, `:390`, `:440`) and factor = 100 / (max - zero) (`:401`). `tunes.py:19` uses `PEDAL_ZERO = CalibZero - 1/factor`, as does NAP
  `nap_conf.py:282-302`. BogPilot 0.9.7 `na-preap` `selfdrive/car/tesla/preap/calib.py:75` saved the resting mean as the zero instead.
- Our behavior (`opendbc_repo/opendbc/car/tesla_ap1/preap/calib.py`, `preap/carcontroller.py` `_update_detection_and_calib`):
  1. Step 1 takes a 200-frame window (about 2 s at the 100 Hz controller) while the car reads DI_pedalPos = 0. It passes when the medians
     of its two halves agree within 1.0 and its peak-to-peak is under 10.0 (DBC units); the peak-to-peak is recorded. The old test
     (max-min <= 1.0 over 20 frames) failed a pedal whose rest reading is noisy.
  2. Step 2 is one driver press. The pedal reading at the first frame with DI_pedalPos >= 0.4 % is the zero, the reading at the first frame
     with DI_pedalPos >= 99.6 % is the max, factor = 100 / (max - zero). The old capture's zero (the resting mean) is retired.
  3. Noise floor: the zero is never below the rest window's 99th percentile (nearest rank) + 0.25 (about 5 raw counts). An onset reading
     between the rest mean and that floor is raised to the floor; an onset reading below the rest mean fails with "The car saw the
     accelerator before the Comma Pedal reading moved. Check the Comma Pedal wiring and try again." and nothing is saved.
  4. `PedalCalibMin` is now the rest mean (Tinkla `TeslaPedalCalibMin`) and `PedalCalibMax` the full-throttle reading. Both are
     informational; only `PedalCalibZero` and `PedalCalibFactor` drive gasPressed and the pedal command. `PedalCalibMin` is an existing
     file-backed key under /data/params_bogpilot, so no Params key or prebuilt library changes.
  5. A press that goes back to DI 0 before passing 5 % is a twitch and is ignored. A press let go, or not reaching 99.6 % within 500
     frames (about 5 s), fails with "The accelerator was not pressed all the way down. Press it slowly to the floor, then let go and
     try again."
- Divergences kept from Tinkla: the readings come from the pedal sensor (GAS_SENSOR, 0x552) during a driver press, not from a commanded
  sweep, because the panda is never unlocked for calibration; there is no fine-tuning or 10-point validation pass; the noise floor and the
  median rest check are ours.
- Why: gasPressed with a Comma Pedal is pedal_to_di(reading) > 2, i.e. reading > zero + 1/factor (NAP `preap/carstate.py:158-159`,
  `pedal_feedback.py:56-57`). With the zero at the resting mean, that cut sat inside the rest noise: a real pedal read 0x552 raw 433
  to 485 with the foot off, and gasPressed flickered True on about one carState in seven at rest. With the zero at or above the floor the
  cut is at least 1/factor above the rest p99.
- Not changed: no gasPressed debounce; DI_pedalPos is not a gasPressed source; the panda (`tesla_preap.h`, its raw > 650 accelerator test and the
  0x551 limits) is unchanged; the pedal command is still zero - 1/factor + di/factor, so a higher zero trims the top of the planner range
  only at low scales (`max_reachable_di = 1 + factor * (101.59 - zero)`).
- Drivers must recalibrate: a saved calibration keeps its old zero until the driver runs Calibrate Pedal again.
- Safety-relevant: yes (gasPressed and the pedal command both use the zero). The change makes gasPressed stricter at rest and the
  commanded pedal value at DI 0 stays below the reading where the car sees throttle.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_pedal_zero_onset.py` (noisy rest passes, drift fails, onset capture,
  floor clamp, fail below the rest mean, full reading, twitch, let go, window, gasPressed 0 at rest with the new zero and > 0 with the
  rest-mean zero, commanded path with a higher zero), `test_preap_pedal.py`, `test_preap_pedal_limit.py`,
  `openpilot/selfdrive/ui/tests/test_preap_pedal_cal.py`.
- Credits: Tinkla/BogGyver (calibratePedal.py), NAP (nap_conf pedal_zero), BogPilot 0.9.7 (the guided driver-press flow).

## hardwared: slow device reads off the deviceState loop
- Platforms: all (generic hardwared).
- Reference behavior: NAP reads thermal zones and every other slow device read on background threads, fails hot when
  thermal readings go stale and logs slow loop steps (nap-alpha `92b42f772`, nap-dev-0.11.2 `65b9c2878`;
  `system/hardware/thermal_reader.py`, `sysfs_reader.py`, `loop_timing.py`). Tinkla/BogGyver and BogPilot 0.9.7 read inline.
- Our behavior: the same design, our own implementation (`openpilot/system/hardware/bg_reads.py`). Divergences: a startup
  condition that needs one real thermal reading before going onroad; before that reading the temperature filters are
  not fed, the fan runs at 100 % and thermalStatus is at least overheated; free space and memory are fail-closed until
  their first read and log when stale; NAP's 10 s selfdrived commIssue window is not ported.
  Details: `docs/tesla/DIVERGENCES_hardwared_bg_reads.md`.
- Why: a stalled sysfs read stopped deviceState for 12 to 14 s on Pre-AP cars and selfdrived raised commIssue.
- Safety-relevant: yes (thermal protection). Stale temperatures while engaged follow `STALE_THERMAL_POLICY`
  (`openpilot/system/hardware/bg_reads.py:45`, read once at start, `stale_thermal_policy` `:254`). The default picks per car:
  `"nap"` on Pre-AP and AP1 (Model S and Model X), `"strict"` on every other car and while the car is not known yet; setting
  the constant overrides that. `"nap"` (Pre-AP and AP1 default, as NAP): a cool held reading stays
  engaged up to about 70 s (overheated after 60 s more stale, 70 s after the last fresh reading), a warm one is overheated
  at once. `"strict"` (other-car and unknown-car default): overheated as soon as stale (10 s), so selfdrived's stock overheat
  event soft-disables an engaged car within about 10.5 s. Stock's stalled deviceState gave commIssue in 5 s.
- Our own hardening beyond NAP (NAP has no staleness gate here): free space or memory with no fresh read for over 60 s,
  after the first read, blocks new onroad entry (startup condition `device_reads_fresh`); never forces offroad mid-drive
  (logged and kept onroad); a fresh read clears it.
- Tests: `openpilot/system/hardware/tests/test_hardwared_loop_rate.py`, `test_bg_reads.py`, `test_stale_entry_gate.py`,
  `test_hardwared_thermal_snapshot.py` (the loop takes the temperatures and their freshness from one snapshot),
  `test_thermal_stall_policies.py` (12 to 14.4 s thermal read stalls and a hung reader under both policies),
  `test_ap1_thermal_zone_stall.py` (one stuck zone on AP1: the other zones stay fresh, a cool device stays engageable, a hot
  reading or a zone or every zone silent past the fail-hot time still fails hot).
- Each thermal zone has its own reader (`ZoneThermalReads`): a stuck zone holds only its own last value and the zones that
  still answer keep publishing; the temperatures count as stale when any zone is silent for 10 s (logged by zone name as
  `hardwared thermal zones stale`). Why AP1 moved to `"nap"`: a 13 s gpu0-usr read stall with the device at 64 to 69 C
  published `overheated` under `"strict"` and soft-disabled an engaged AP1 car.
- Credits: NAP.

## Pre-AP radar-valid filter: no radar points until the radar is VALID (camera leads meanwhile)
- Platforms: Pre-AP Model S with the retrofit Bosch radar. AP1 unchanged.
- Reference behavior: stock and Tinkla/BogGyver publish every Pre-AP radar point; NAP faults a frozen table only with 4 or more
  points and SGUFail (`opendbc car/tesla/preap/radar_table_freeze.py` @ `7eb09d2a7`) and allows engage while its radar aligns.
- Our behavior: radar_interface publishes no points until the radar is VALID (ITC
  0 or 107, status flags and 0x501 clear, a moving track, held 2 s, latched until a fault). Faults: starved or
  position-rejected ITC held 1 s, 0x501 alerts in 2 frames, a frozen table (1 point, 1.5 s, while the ITC is starved or
  rejected), HWFail, no gateway echo. Speed control keeps running on camera leads; the radar is never an engage input
  (next entry). PENDING (aligning, parked) is not a fault. Details and DBC lines: `docs/tesla/DIVERGENCES_preap_radar_valid.md`.
- Why: both logged cars' radars never accepted their config (frozen phantom tables, ITC 67 / 96, 0x501 MIA and position
  mismatch), and openpilot still used their points.
- Safety-relevant: yes (a radar that has not proven itself never supplies a lead). The ITC meanings, including 107, are UNPROVEN.
- Credits: NAP (frozen-table watch).

## Pre-AP: matches NAP/Tinkla: radar health is advisory, not an engage gate
- Platforms: Pre-AP Model S with the retrofit Bosch radar. AP1 unchanged.
- Reference behavior: NAP nap-alpha `92b42f772` (opendbc `508d26fcb`) raises no radar error before the radar's trigger
  message (`opendbc/car/tesla/radar_interface.py:176-177`) and ignores SGUFail, so only HWFail faults (`:203-215`; opendbc
  `f29a061c`). opendbc `ebd04ce3` drops frozen tracks, and only while Ignore radar HWFail is on. NAP openpilot `26164ce9`
  falls back to camera leads with a warning ("Using camera lead") while the radar is unhealthy. opendbc `f00c8cb9` always streams 0x560, an empty VIN as
  17 spaces. Tinkla/BogGyver ignore SGUFail on the Pre-AP retrofit.
- Our behavior:
  - A radar that is not VALID (pending, a rejected config such as radPositionMismatch, any ITC, starved, frozen or silent)
    never blocks engage and never causes a no-entry, soft disable or disengage. Its points stay out of radard
    (`opendbc_repo/opendbc/car/tesla_ap1/radar_interface.py:179`), speed control runs on camera leads, and one warning,
    "Radar not ready – using camera lead", shows while engaged with openpilot longitudinal (`openpilot/selfdrive/car/card.py:284`,
    `tesla_ap1/ap1_events.py:78`, `openpilot/selfdrive/selfdrived/events.py:1013`, ET.WARNING only). The pull FSM has no radar
    term (`tesla_ap1/preap/carstate.py:300`, `:312`).
  - radarFault comes only from RADC_HWFail (`radar_interface.py:188`), and not at all with the Ignore radar HWFail option on
    (default off; see below). SGUFail, any ITC, pending and a radar that never spoke never fault.
  - The frozen 1-point check (starved or rejected ITC, 1.5 s) only filters: those points never become the lead.
  - A radar that is silent from boot is harmless: until its trigger message has arrived the radar interface publishes an empty,
    error-free RadarData at 20 Hz (`radar_interface.py:116-117`), so there is no canError, commIssue, radarFault or
    radarTempUnavailable.
  - Stale thermal: only the temperature reader's own age can fail hot (`openpilot/system/hardware/hardwared.py:357`, `:438`).
    Radar data and the other device reads never count as thermal.
  - 0x560 goes to the panda only (bus 0, consumed by the panda's TX hook and never put on the car bus), also with an empty
    VIN. Nothing is written to the radar. Panda safety is unchanged.
- Divergences from NAP: (1) silent radar: NAP returns nothing; ours publishes the empty RadarData so radard keeps radarState
  valid. (2) After the radar has spoken, a 0.5 s dropout is advisory (next entries); a radar parser that goes invalid while
  frames arrive is canError, like NAP's can_valid canError (`radar_interface.py:190-191`). (3) NAP (`f00c8cb9`, `e512a07c`) keeps radarFault on a frozen table with SGUFail; ours only
  filters it. (4) SensorDirty is ignored; NAP sets radarUnavailableTemporary (`:215-216`).
- Tests: `test_preap_radar_advisory.py`, `test_preap_radar_valid.py`, `test_preap_bosch_radar.py`, `test_preap_tx_buses.py`,
  `openpilot/selfdrive/selfdrived/tests/test_preap_radar_not_ready.py`, `openpilot/system/hardware/tests/test_thermal_stale_scope.py`.
- Credits: NAP, Tinkla/BogGyver.

## card: no Pre-AP param file IO in the 100 Hz step
- Platforms: Pre-AP only for the param snapshot. The personality-button message (below) applies to every car.
- Reference behavior: stock card does no file IO per step; NAP and BogPilot 0.9.7 Pre-AP code read and write param files
  from the control step. 92aa9ee1f reads `OnroadDistanceButtonPressed` on every 100 Hz card step and has no step-overrun
  counter. 07e8bd68f moved that Params read to the 10 Hz params thread; its log-only step-overrun counter was later removed (it timed
  the wait for pandad's CAN packet, not card's work, and nothing read it).
- Our behavior: Pre-AP param reads in card's step come from an in-memory snapshot that a background thread refreshes every
  0.1 s, and writes are flushed by that thread (`opendbc_repo/opendbc/car/tesla_ap1/preap/params.py` StepCache; values are
  never logged). The on-screen personality button no longer goes through Params on any car: the UI sends a `bogpilotUIEvent`
  message (press, release, and every 0.2 s while held) and card reads it from its own SubMaster
  (`openpilot/selfdrive/car/ui_events.py`), so there is no file read for it at any rate and no flash write per tap. card
  treats the button as released after 0.6 s without a message, so a UI that dies mid-press cannot leave the Traffic Mode
  hold running. The `OnroadDistanceButtonPressed` key is still declared but is not written or read.
- Why: file IO in the 100 Hz loop can stall a step on Pre-AP. AP1 keeps the last good build's behaviour.
- Safety-relevant: no (button timing; does not change control).
- Tests: `test_preap_params_step_cache.py`,
  `openpilot/selfdrive/car/tests/test_preap_distance_button_read.py`.
- Credits: BogPilot.

## selfdrived: informational alerts at 20 Hz
- Platforms: all BogPilot cars (the dispatchers are ours; stock selfdrived is untouched apart from the two call sites).
- Reference behavior: stock selfdrived has no optional or driver-feedback alerts. 92aa9ee1f evaluated both BogPilot
  dispatchers (Green Light and Lead Departed; forced stop, follow distance, Traffic Mode, speed limit changed, loud blind spot,
  turning, no lane, crash text, custom startup) on every 100 Hz frame.
- Our behavior: `selfdrive/selfdrived/alert_rate.py` evaluates them on every 5th frame (20 Hz); the optional pair also on every
  modelV2 frame, which is the only input they used. Between evaluations the level alerts of the last evaluation are added
  again each frame, so AlertManager sees the same gapless run. A change of engaged state, blind-spot block, a stopped core
  process, no-lane geometry, the unit setting or the startup message, and an accelerator or accel press during a forced stop, are
  handled on the same frame. A few per-frame imports and one Params read were also hoisted or gated (AP1 stalk hold checks run
  only when a hold bit is set). Stock events, the state machine, steer saturated, FCW, driver monitoring, commIssue and the
  stock alert add/process path are unchanged and keep their timing.
- Cost: our alerts appear up to 40 ms later; the 1 s follow-distance banner can also end up to 80 ms later (replay of 57 logs: largest
  shift 70 ms, selfdriveState enabled/state never differs).
- Why: selfdrived shares core 4 with card and controlsd; these dispatchers were about a quarter of its step.
- Safety-relevant: no (informational alerts only).
- Tests: `openpilot/selfdrive/selfdrived/tests/test_alert_rate.py`.
- Credits: BogPilot.

## Pre-AP regen-limit alert (alert only)
- Platforms: Pre-AP with openpilot longitudinal.
- Reference behavior: NAP warns when the plan asks for more decel than regen gives (`selfdrived/preap_regen.py` @ `92b42f772`).
- Our behavior: the same pattern, our own code (`openpilot/selfdrive/selfdrived/preap_regen.py`): planner aTarget below the
  floor + 0.2 m/s^2 for more than 0.3 s while longitudinal is active raises "Brake if needed" (event `preapRegenLimit`).
  No change to the plan or the actuation, never a disengagement.
- UNPROVEN: the -1.5 m/s^2 floor (`REGEN_MAX`, `tesla_ap1/preap/vdas_constants.py:36`) is a commanded floor copied from NAP,
  not a measured regen capability; tests also cover a -0.9 floor.
- Tests: `openpilot/selfdrive/selfdrived/tests/test_preap_regen.py`.
- Credits: NAP.

## Pre-AP: Ignore radar HWFail option (default off)
- Platforms: Pre-AP Model S with the retrofit Bosch radar. AP1 unchanged.
- Reference behavior: NAP adds a toggle that turns RADC_HWFail into an advisory state: param `NAPRadarIgnoreHwFail`
  (`opendbc/car/tesla/preap/nap_params.py:32`, default False at `:67`, opendbc `508d26fcb`; added in opendbc `a4c8a40f`),
  re-read every radar cycle (`opendbc/car/tesla/radar_interface.py:26-53`, `:186-187`) and applied at `:211`
  (`if radar_status['RADC_HWFail'] and not ignore_hw_fail: radarFault`). opendbc `0894437f` also honors it on a frozen table
  with SGUFail (points dropped instead of a fault).
- Our behavior: the same mechanism and default as a Pre-AP param, `TeslaRadarIgnoreHwFail`
  (`opendbc_repo/opendbc/car/tesla_ap1/preap/params.py`, NAP's name without the NAP prefix like the other keys, default off),
  read every radar cycle through card's params snapshot (`radar_interface.py:188`). Off: HWFail is a radarFault (no entry,
  soft disable), as before. On: no radarFault; the radar-valid gate still sees HWFail (F4), so the points stay out of radard
  and the one "Radar not ready" warning shows while engaged. A Vehicle Settings toggle is shown only on a detected Pre-AP
  Model S while Bosch Radar is on (hidden on AP1 and while the car is unknown). The same file can still be set over ssh
  (docs/tesla/HOWTO_preap_ignore_radar_hwfail.md). NAP `0894437f` needs no port: a frozen table never faults here (it only
  filters).
- Why: lets a car with a radar that reports HWFail drive on camera leads, as NAP allows, without changing the default.
- Safety-relevant: yes (it hides a radar hardware fault when turned on). Default off.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_radar_ignore_hwfail.py` (off, on, live toggle, healthy radar
  with it on), `openpilot/selfdrive/ui/tests/test_preap_radar_ignore_hwfail_toggle.py`.
- Credits: NAP.

## Pre-AP: 0x560 only while the panda shows the Pre-AP car mode (host side)
- Platforms: Pre-AP with radar emulation. AP1 unchanged.
- Reference behavior: NAP opendbc `f00c8cb9` (`opendbc/car/tesla/carcontroller.py:126-134`) streams 0x560 (the radar VIN config
  the panda consumes) from the car controller without looking at the panda's safety mode, at `frame % 100` (1/s). The 10 Hz
  rate (`frame % 10`) is from nap-dev `851e9e1c` (`opendbc/car/tesla/carcontroller.py:126-135`) and nap-ap1 `21a45cf9`
  (`opendbc/car/tesla/carcontroller.py:145-154`).
- Our behavior: 0x560 is sent only while the latest valid pandaStates entry of the panda it goes to (sendcan bus // 4) shows
  SafetyModel.tesla with the Pre-AP flag, without the AP1 flag, and exactly the param from CarParams
  (`opendbc_repo/opendbc/car/tesla_ap1/preap/panda_link.py` `preap_mode_ok`). Two checks, each on every step: the stream
  stops on the first step another mode shows, even before a new pandaStates sample
  (`opendbc_repo/opendbc/car/tesla_ap1/preap/radar_donor.py` `update`), and card drops any 0x560 left in sendcan for a panda
  that is not in that mode, or with no valid pandaStates (`openpilot/selfdrive/car/card.py` `preap_gate_560`). Never in
  ELM327, allOutput, noOutput, silent or another param. The stream runs in any gear, including a card start already in Drive,
  only while disengaged, and only until src-129 gateway echoes show the gateway is open; it starts again if those echoes stop
  or the panda re-inits. Panda safety is unchanged. Details: `docs/tesla/DIVERGENCES_preap_radar_donor_vin.md` section 2.
- Why: in ELM327 the panda does not consume 0x560 (allOutput, which would pass it, is no longer in the mode table), so it
  could reach the car bus. Holding the stream for Park
  after a start already in Drive left the gateway closed for the whole drive.
- Safety-relevant: yes (keeps a config frame off the car bus; a closed gateway is warning-only).
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_mode_gates.py`,
  `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_radar_donor.py`,
  `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_radar_donor_restart.py`,
  `openpilot/selfdrive/car/tests/test_preap_card_mode_gates.py`.
- Credits: NAP (the 0x560 stream and position, `f00c8cb9`; 10 Hz rate, nap-dev `851e9e1c` / nap-ap1 `21a45cf9`).

## Pre-AP: pedal and steering refusals count only in the car's safety mode
- Platforms: Pre-AP with the comma pedal.
- Reference behavior: NAP feeds the panda's refusals of its own 0x551 / 0x488 to the pull state machine.
- Our behavior: rejected echoes of 0x551 (bus 0 and 2) and 0x488 (bus 0) count only once pandaStates for panda 0 has shown
  the Pre-AP car mode on this step and the one before (`panda_link.py` `TxRefusalWatch.step` `car_mode`, `card.py`
  `preap_link_update`). Before that, the ELM327 panda refuses every idle 0x488 at startup; those are counted as
  `ignored_pre_mode` and never reach the pull state machine. Every refusal after the switch still counts, a lost echo included.
- Why: at startup the refusals of the ELM327 window were read as pedal refusals.
- Safety-relevant: yes (refusals in the car's mode are never dropped).
- Tests: `test_preap_mode_gates.py`, `test_preap_card_mode_gates.py` (150 startup refusals ignored, 3 later ones counted).
- Credits: NAP, BogPilot.

## Pre-AP: matches NAP: a radar that stops after speaking is advisory (points dropped plus the warning), not canError
- Platforms: Pre-AP Model S with the retrofit Bosch radar. AP1 unchanged.
- Reference behavior: NAP publishes nothing while the radar's trigger message is missing (`opendbc/car/tesla/radar_interface.py:176-177`
  @ opendbc `508d26fcb`), so a radar that stops raises no error there; canError comes only from the radar parser's can_valid on a
  cycle that has the trigger (`:190-191`).
- Our behavior: once the trigger has arrived, 0.5 s with no radar cycle drops the tracks, publishes an empty RadarData with no
  errors at 20 Hz (speed control on camera leads) and marks the radar not VALID, so card raises the one "Radar not ready – using
  camera lead" warning (`opendbc_repo/opendbc/car/tesla_ap1/radar_interface.py:121`). No canError, radarFault or
  radarUnavailableTemporary from silence. Frames coming back recover through the radar-valid gate. A radar parser that goes
  invalid while frames still arrive sets radarErrors.canError (`radar_interface.py` parser-invalid path); selfdrived
  raises radarDataInvalid on Pre-AP only, after a short first-contact/resume grace. AP1 keeps canError. The silence
  path stays empty and error-free. Panda unchanged.
- Divergence from NAP: NAP publishes nothing during the silence; ours publishes the empty RadarData so radard keeps radarState
  valid on camera leads, and shows the warning.
- Safety-relevant: yes (a lost radar only removes radar leads; the camera lead and every other check stay).
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_radar_silence_advisory.py`, `test_preap_bosch_radar.py`,
  `openpilot/selfdrive/controls/tests/test_ap1_radartracks_min_freq.py`.
- Credits: NAP.

## Driver alerts: radarDataInvalid for a Pre-AP radar parser fault
- Platforms: Pre-AP Model S with openpilot longitudinal. AP1 and an unknown car are unchanged.
- Reference behavior: NAP selfdrived.py:528-529 @ 92b42f772 maps radarState.radarErrors.canError to canError.
- Our behavior: on Pre-AP only, that radar-side flag maps to EventName.radarDataInvalid
  (`openpilot/selfdrive/selfdrived/selfdrived.py`), with the same immediateDisable, noEntry and permanent
  behaviour as canError and the text "TAKE CONTROL IMMEDIATELY" / "Radar Data Invalid". The car-bus canError
  path (CS.canValid / canTimeout) is unchanged. A short Pre-AP grace (`PREAP_PARSER_GRACE_S`,
  `opendbc_repo/opendbc/car/tesla_ap1/radar_interface.py`) suppresses the parser's first-contact and resume
  canError while the CANParser is still filling; after the grace, an invalid parser while frames arrive still
  sets the flag. Resume re-arms the grace only after a real silence (`frames_without_radar >=
  PREAP_MISSING_RADAR_FRAMES`, the same 0.5 s / 50-step threshold as the advisory silence path) and only after
  the parser has been valid again, so the 70-100 ms gap between healthy 0x36E triggers does not restart it.
  During grace, while the parser is invalid, published points are emptied so they cannot reach radard. The
  option-B silence path publishes empty, error-free RadarData and never sets an error.
- Why: NAP and stock show CAN Error for radar parser faults; we show Radar Data Invalid with identical disable behaviour.
  selfdrived's radar-event mapping test documents that rule: Pre-AP uses radarDataInvalid with radar-specific
  text; AP1 and an unknown car keep stock canError.
- Safety-relevant: yes (same disable as canError on a truly invalid parser; first contact and silence do not disengage).
- Tests: `openpilot/selfdrive/selfdrived/tests/test_radar_data_invalid.py`,
  `openpilot/selfdrive/selfdrived/tests/test_preap_radar_not_ready.py`.
- Credits: NAP.

## Pre-AP params files: atomic replace so a concurrent reader cannot see a truncated write
- Platforms: file-backed keys under `/data/params_bogpilot` (`opendbc_repo/opendbc/car/tesla_ap1/preap/params.py`).
  The AP1/unknown card path does not use this helper: `start_step_cache()` runs only for
  `TESLA_PREAP_MODELS`, and the 92aa9ee1f 100 Hz `OnroadDistanceButtonPressed` read
  (now replaced by the `bogpilotUIEvent` message) went through openpilot Params, not these files.
- Reference behavior: 07e8bd68f added the 10 Hz StepCache so the Pre-AP 100 Hz step does no
  `/data` file IO. `_write_text_file` still called `Path.write_text`, which truncates the file
  before writing, so a concurrent reader can see empty text and fall back to the default.
- Our behavior: `_write_text_file` writes a tmp file in the same directory, flushes, fsyncs,
  then `os.replace` onto the destination, and fsyncs the directory. The tmp is removed only
  if that fails. Before the replace, the tmp is chmod'd to the existing file's mode, or
  0o644 if the file is new (the mode `Path.write_text` used with umask 0o022). Same path,
  same content, and same mode as before. AP1 paths that go through this helper (override
  sensitivity once per drive; pandad writes PandaFirmwareVersion) see identical values
  and modes. An orphan tmp left after a power loss during the write is harmless: no
  reader lists the directory, and the next write uses a new tmp.
- Why: a reader (the StepCache refresh, the Vehicle Settings UI, or a test) must never observe
  a torn or empty params file, and AP1 file modes must stay as they were.
- Safety-relevant: low to moderate. Keys read onroad include TeslaRadarIgnoreHwFail (default
  OFF, the safer side) and pedal-calibration mirrors; a torn read could briefly apply a default.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_params_atomic_write.py`,
  `test_preap_params_step_cache.py`.
- Credits: 07e8bd68f (StepCache write path).

## Pre-AP: "EPAS Not Steering" warning (warning only)
- Platforms: Pre-AP (`TESLA_PREAP_MODELS`). AP1 unchanged.
- Reference behavior: Tinkla / NAP have no specific alert. An unpatched EPAS, or one the flasher refused, stays INHIBITED or
  AVAILABLE and ignores ANGLE frames. Our Pre-AP EpasGate only arms after the first EAC_ACTIVE (it has to, because the Pre-AP
  EPAS flaps outside a session), so nothing said the car was not steering.
- Our behavior: CarState publishes `carState.bogpilot.preapEpasNotActive` (EPAS_eacStatus INHIBITED, AVAILABLE or SNA; FAULT
  keeps its own fault path). `tesla_ap1/ap1_events.py` raises `preapEpasNotSteering` after 2.0 s of it while openpilot is
  engaged, carControl.latActive is on, EPAS_handsOnLevel is 0, the hands pause is not holding and there is no permanent steer
  fault. events.py gives it ET.WARNING only: "EPAS Not Steering / Steer manually. The EPAS is not accepting commands", userPrompt,
  mid, steerRequired, promptRepeat. No NO_ENTRY, soft disable or disengage.
- Why the debounce: in two Pre-AP cars' logs (engaged, latActive, hands 0) the longest normal not-ACTIVE stretch was 0.52 s (p99
  0.48 s) and 0.08 s. Hands level 1 is excluded because it takes the EPAS out of ACTIVE on normal drives for up to 3.4 s.
- Why not a disengage: while the EPAS is not ACTIVE our frames do not move the wheel, so dropping lateral adds no actuation
  safety. The risk is a driver who thinks the car steers, and the warning covers that.
- Not covered: Always On Lateral while openpilot is not engaged. A WARNING shows only while engaged.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_epas_not_steering.py`,
  `openpilot/selfdrive/selfdrived/tests/test_preap_epas_not_steering.py`.

## AP1 / Pre-AP: column angle sensor status gate for the steering rate
- Platforms: AP1 and Pre-AP (`tesla_ap1/steer_rate.py`, both car states).
- Reference behavior: Tinkla reads StW_AnglHP_Sens_Stat (0x00E 33|2: 0 OK, 1 INI, 2 ERR, 3 SNA). Before this change BogPilot used
  StW_AnglHP and StW_AnglHP_Spd whatever the status said.
- Our behavior: when the status is not OK, neither the column angle nor its rate is used. carState.steeringRateDeg then comes from
  a low-pass of the EPAS_internalSAS difference (0x370, alpha 0.5, one step per new frame by EPAS_sysStatusCounter). It is 0
  when the EPAS angle is SNA or stale too. The same EPAS fallback replaces 0 when the column angle and rate are both SNA.
- Why this fallback: the EPAS angle is a separate sensor and already the measured wheel angle for control and the panda. 0x003
  comes from the same column module. A steer fault would take lateral away for a signal only the override detector's RATE and
  ANGLE_ERROR use. Both logged cars report OK on every frame, so nothing changes for them.
- Unchanged: the panda's Pre-AP radar path (`tesla_preap_radar.h`, 0x0E to 0x199) forwards the frame with its status bits,
  so the radar sees the sensor's own status.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_steer_rate_sna.py`.

## AP1 Model X openpilot longitudinal (default on, one Disable row)

- Platforms: AP1 Model X (`TESLA_AP1_MODELX`, strictly detected, not dashcam-only), with the same setting as the AP1 Model S.
- Setting: Vehicle Settings, Vehicle Controls, "Disable openpilot Longitudinal Control" (`DisableOpenpilotLongitudinal`), the same
  single row and the same default as the Model S. Off (default) is openpilot longitudinal; On is the car's own cruise control (stock
  TACC) with openpilot steering. Read once at car start; the car interface reads only this setting on both cars.
- Retired Model X file: `/data/params_bogpilot/AP1XOpenpilotLong` is no longer read by the car and its row stays hidden. A saved
  `AP1XOpenpilotLong=0` made after the one-time step below (a stock TACC choice on the old row) is carried over to Disable on at the
  next start and the file is removed (`merge_ap1x_long_into_disable`), so the car behaves as before.
- One-time step (`force_ap1x_op_long_on_once`, marker `AP1XOpenpilotLongForcedOn2`): once per device on a detected X, drops a saved
  `AP1XOpenpilotLong` value and clears Disable (older builds had no Disable row on the X), then never again. A Disable set on the
  row writes that marker first, so it always sticks.
- Disable on (stock TACC): `openpilotLongitudinalControl` false, `pcmCruise` true, AP1 safety param 8 on both the Model S and the
  Model X. openpilot never sends `0x2b9` and the panda forwards the stock `DAS_control`.
- Disable off (openpilot long): `CarParams.openpilotLongitudinalControl` and the AP1 safety `LONG_CONTROL` flag are set together (param 9). The Model S chassis `0x2b9`
  path is used, with the Model S accel smoother and jerk limits. Engage from a stop (`AP1StandstillEngage`, default on) adds the AP1
  `STANDSTILL` flag as on the Model S (param 25). AEB events are never sent and stock AEB passes through.
- The panda needs no firmware change: the AP1 safety mode keys on flag bits only. The lateral-accel bound in the panda still uses the
  Model S wheelbase (2.959 m); the real X wheelbase (2.965 m, in `CarSpecs`) is 0.2% longer, so the panda bound is marginally tighter on the X.
- Params: wheelbase 2.965 m, steerRatio 16.8 and steerActuatorDelay 0.15 s (measured on a real Model X), own torque row `[nan, 2.5, nan]`. Curb mass 2400 kg plus the
  136 kg cargo allowance is recorded in `values.py`; nothing reads a mass in this tree.

## Driving Model selector: independent implementation, one model per drive, required ONNX id, GitHub-only hosting
- Platforms: all cars; device software only (modeld start-up and the settings page).
- Reference behavior: stock openpilot 0.11.2 always loads `selfdrive/modeld/models/driving_tinygrad.pkl` (one fused driving program; its tensor specs and output slices are inside the pickle) plus `driving_warp_<w>x<h>_tinygrad.pkl` (`selfdrive/modeld/modeld.py` `ModelState.__init__`, `helpers.modeld_pkl_path`). Some openpilot forks let the user pick the driving model; that general idea is the only thing taken from them. Switch timing follows public model-settings documentation of another fork (selection is offroad only, while parked with ignition off; those docs do not require a reboot), not its source code, catalog or strings.
- Our behavior: an independent implementation written for this tree. No code, data format, schema, catalog or text from any other fork's model manager is used. Models live under `/data/bogpilot/models/<id>/` (a readable id and a readable `name`, not a hash folder) with a `manifest.json` that pins every file by sha256 and size. The page is Settings > BogPilot > Driving Controls > Driving Model (`selfdrive/ui/bogpilot/bogpilot_model_selector.py`). modeld starts through `common/bogpilot_models/launcher.py`.
  - An installed model can be selected while the car is off or while driving: the page passes `onroad_policy.editor("driving_model")` as the edit gate, which stays open while driving (reboot-prompt class). The choice is recorded with its time and applies from the next drive start, never mid-drive. Downloading a model is separate and runs only while the car is off or in Park.
  - The first modeld start of a drive latches the choice (`resolve.resolve_for_modeld`, drive identity from the boot id and the `IsOffroad` param the manager writes at the onroad transition, `resolve.drive_context`). If the manager restarts modeld during the drive, it keeps that drive's model; a choice recorded after the drive started waits for the next drive.
  - An installed manifest must declare `onnx_sha256`, the hash of the ONNX the program was built from. If a `driving_onnx` file is listed, its sha256 must match that field. A missing, invalid or mismatched ONNX hash cannot be selected or loaded; the Default (stock) model is used instead. The built-in Default is exempt (its pickles are pinned in `stock.py`). The page shows the ONNX id.
  - Downloads (`common/bogpilot_models/installer.py`) run only while the car is off or in Park and only from our own GitHub releases (org BogPilot, `common/bogpilot_models/source.py`); any other host is refused before a transport is used. Each file must match its pinned sha256 and size, and the staged model must pass the 0.11.2 interface check before it is moved into place. Only models with a clear redistributable license will be hosted. The catalog (`source.CATALOG`) offers comma.ai's Cheddar as an optional download while the car is off or in Park (see the Cheddar entry below); the other reviewed candidates are either not 0.11.2-compatible or not license-clear (`source.EXCLUDED`). Sideload under the models dir still works and does not use the network.
  - The page has an inline `[-] model [+]` row (Alert Volume style) once a second model is installed; it asks before saving.
  - Jetlink (integrated in this tree): `common/bogpilot_models/big_model_param.py` names the param `JetlinkBigModel` and turns the choice into `{"sha256", "displayName"}` (or no value for Default). The Driving Model selector does not write that param; the Jetlink Model page writes it for Jetlink's own big models (`docs/jetlink.md`), matching Jetlink's default (the comma's pick is what the attached computer runs; a newer pick on the computer is written back).
- Fail-closed: with nothing selected, modeld runs the untouched stock path. A bad hash, ONNX mismatch, missing file, unreadable choice or latch, unknown id, load or warm-up failure, or non-finite output uses the exact stock model, and an offroad alert names the reason. Chestnut setups always use the stock models.
- Why: the maintainer asked for a driving-model picker of our own, since other forks' pickers cannot be ported under their licenses, with a required ONNX pin, next-drive switching (an installed model can be picked with the car off or while driving), and downloads only from our GitHub.
- Safety-relevant: yes, a different model changes the plan. Only a model whose interface fits the 0.11.2 driving code (`compat.check_driving_abi`: the four inputs modeld fills, only the three 0.11.2 history queues, the slices the parser reads, an optional `action` head) and whose ONNX hash matches can load, and the stock model is the fallback for every failure. Controls, car code and panda are unchanged.
- Tests: `openpilot/common/tests/test_bogpilot_model_drive_latch.py`, `test_bogpilot_models_big_model.py`, `test_bogpilot_models_source.py`, `test_bogpilot_models_installer.py`, `test_bogpilot_model_launcher.py`, `test_bogpilot_models_registry.py`, `test_bogpilot_models_selection.py`; `openpilot/selfdrive/ui/tests/test_bogpilot_model_selector.py`, `test_bogpilot_model_selector_onnx.py`, `test_bogpilot_model_selector_inline.py`.
- Credits: comma.ai openpilot (MIT) for the modeld structure and model files; Jetlink (MIT) for the large-model param shape; public model-settings documentation of another fork for offroad-only, next-drive switching (its code was not read).

## Driving Model selector: compatibility is "fits the 0.11.2 driving code", and comma.ai Cheddar is offered
- Platforms: all cars; device software only (model validation and the hosted-model list). Side branch `next-build-model-selector-cheddar-20261122`.
- Reference behavior: stock 0.11.2 ships one driving model. Upstream openpilot replaced it with Cheddar in commit b3ab22efe (#39255; ONNX sha256 350a47ea…, 69,671,018 bytes) without changing modeld's parser or message code: modeld already sizes the history queues from the program's input specs, reads output slices by name from the metadata, and drives from an `action` slice when the model has one (`modeld.get_action_from_model`). Cheddar's interface differs from 0.11.2's model: `outputs` 2580 wide with a new `action` slice and every slice moved, `state_desire_q` 132 and `state_feat_q` 128 long.
- Our behavior: the selector's check (`common/bogpilot_models/compat.py`) no longer requires an interface identical to the stock model. It requires what this tree's modeld feeds and reads: `new_img`, `desire`, `traffic_convention`, `action_t` exactly as stock; no input other than the three 0.11.2 history queues (`state_img_q`, `state_desire_q`, `state_feat_q`), each with its `next_` output, same dtype and axes, history length from the metadata up to 4x stock; one `outputs` vector whose size comes from the metadata; every slice the parser reads present with its stock width; an `action` head (width 2 or 4) and `pad` allowed; nothing else. sunnypilot's custom models are rejected (extra inputs such as `speed_limit`, `light_img`, `state_curve`, `state_calm`, `state_lc` that 0.11.2 never feeds). The candidates and their results are pinned in `common/tests/bogpilot_model_candidate_abis.json`; `tools/bogpilot/onnx_io_abi.py --check` screens an ONNX without loading weights.
  - Cheddar is offered in `source.CATALOG` id `cheddar` (`published` True): MIT, `onnx_sha256` 350a47ea…, hosted on our GitHub release `BogPilot/models` tag `cheddar-b3ab22efe-0.11.2` (assets driving_tinygrad.pkl, driving_supercombo.onnx, cheddar_b3ab22efe_MIT.txt; hashes verified after upload). The QCOM `driving_tinygrad.pkl` was compiled on the bench comma 3X with this tree's tinygrad (sha256 050d74e9…, 82,394,323 bytes, pinned with its `abi_digest`; the same run reproduced the stock pkl and both stock warps bit-for-bit). Default stays the stock model; nothing is installed or selected unless the user picks it. MIT notice crediting comma.ai b3ab22efe: `common/bogpilot_models/notices/cheddar_b3ab22efe_MIT.txt`.
  - Default stays the stock model, and every failure falls back to it (unchanged).
- Fail-closed: unchanged. A model that does not fit is "Not usable" and can never be selected; Chestnut always runs stock.
- Why: the check was loosened so Cheddar could be offered; its QCOM `driving_tinygrad.pkl` was compiled on a comma 3X (see above).
  - modeld: for a model with an `action` head, curvature = action[0,0] / max(2.5, vEgo)^2 (upstream 0c40995cd, #39182, which upstream shipped before Cheddar; 0.11.2 had 1.0). The stock model has no `action` slice and keeps the plan-derived path unchanged.
- Safety-relevant: yes. Cheddar drives from its `action` head (accel and curvature) instead of the plan-derived path the stock model uses, so it needs bench and route validation. Controls, car code and panda are unchanged.
- Tests: `openpilot/common/tests/test_bogpilot_models_contract.py`; `test_bogpilot_models_registry.py` (an extra state queue is now rejected); `openpilot/selfdrive/modeld/tests/test_bogpilot_action_head.py`.
- Credits: comma.ai openpilot (MIT) for Cheddar (b3ab22efe) and the modeld behavior this check follows.

## AP1 stalk hold: Experimental Mode switches on the hold's frame
- Platforms: AP1 Model S, and AP1 Model X with openpilot longitudinal (the cars with the long pull / long push). Pre-AP has no such gesture and is unchanged.
- Reference behavior: BogPilot 0.9.7 and earlier builds of this tree save `ExperimentalMode` when the hold completes, and every process picks the new value up from the param. Stock 0.11.2 has no stalk hold; its UI button writes the param the same way.
- Our behavior: the hold detector is unchanged (`ExperimentalHold`, default 1.23 s, one switch per hold, the engage pull never counts, re-arm after 0.1 s in neutral). On the carState frame the hold completes:
  - card flips from its own in-memory mode (`apply_experimental_toggle(..., current=self.experimental_mode)`), saves the param once with the same non blocking put, and uses the new value at once.
  - selfdrived flips its published `selfdriveState.experimentalMode` on that same frame (`SelfdriveD.ap1_stalk_experimental`, same gate as card through `experimental_hold_flips`; only a fresh carState counts). The UI button, path colour and the planner follow `selfdriveState`.
  - `PendingExperimental` (`opendbc_repo/opendbc/car/tesla_ap1/phase3_stalk_controls.py`) keeps the flipped value against the 10 Hz `params_thread` re-reads in both processes until the saved param has changed to it (each pending flip in turn), or for at most `PENDING_TIMEOUT_S` = 5 s after the last flip, after which the saved value is used again.
- Why: a non blocking param write is visible only after its fsync. In the Nov 30 bench logs the detector fired 1.23-1.25 s into every hold, but while engaged the published mode switched 0.35-3.2 s later, usually after the stalk was released, so the switch looked tied to the release. Parked holds already switched within 0.07 s.
- Safety-relevant: the mode now switches at the hold time the driver chose instead of up to ~3 s later. No change to the detector, engagement, the stalk buttons, set speed, tap rules, controls limits, the panda or CAN. A write that never lands reverts to the saved value after 5 s.
- Tests: `openpilot/selfdrive/selfdrived/tests/test_ap1_stalk_experimental_pending.py`.

## Panda: no all-output mode in the safety mode table
- Platforms: every car (panda firmware and the host libsafety / libpanda test builds).
- Reference behavior: upstream opendbc registers `SAFETY_ALLOUTPUT` (17) in the `ALLOW_DEBUG` block of `safety.h`; one set-safety-mode
  request turns on TX of any message on any bus with controls allowed (param 1 also forwards bus 0 and bus 2).
- Our behavior: the entry and its hooks are removed (`safety.h`, `modes/defaults.h`, `declarations.h`). A request for mode 17 finds no
  table entry and the board falls back to SILENT, in every build. `#define SAFETY_ALLOUTPUT 17U` and the `car.capnp` enum stay, so logs
  and tools still decode it. ELM327, NOOUTPUT, SILENT and the car modes are unchanged.
- Why: the shipped firmware is a debug build; no request should open an unrestricted TX mode on it.
- Safety-relevant: yes (removes a whitelist-free TX mode). pandad never sets it (SILENT, NOOUTPUT, ELM327, car mode).
- Tests: `opendbc_repo/opendbc/safety/tests/test_defaults.py` (`test_all_output_is_not_in_the_mode_table`),
  `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_0x560_path.py`, `panda/tests/usbprotocol/test_comms.py` (now ELM327 frames).
  `openpilot/selfdrive/pandad/tests/test_pandad_loopback.py` is skipped. Upstream HITL tests that set allOutput are not run by BogPilot.
## Pre-AP Comma Pedal: frozen sensor readings make the pedal unavailable
- Platforms: Pre-AP Model S with the Comma Pedal (pedal longitudinal). AP1 and Pre-AP without the pedal are unchanged.
- Reference behavior: NAP and earlier builds of this tree mark the pedal unavailable only when the GAS_SENSOR (0x552) counter has not moved for 500 ms (`PEDAL_TIMEOUT_MS`). A pedal whose counter keeps running while it repeats the same readings looks healthy.
- Our behavior: `PedalFeedback` (`opendbc_repo/opendbc/car/tesla_ap1/preap/pedal_feedback.py`) also watches both sensor channels (INTERCEPTOR_GAS, INTERCEPTOR_GAS2) of every frame (`carstate.py` passes all frames of the update). When both channels stay bit-identical for longer than `PEDAL_FROZEN_MS` = 1000 ms while the counter is still moving, the pedal is frozen: `timeout` is set and `available` is cleared, exactly as for a stopped counter, so `PedalAuthority` never enables the pedal and `preapPedalNotResponding` is raised. The pedal stays "detected" (no PedalDetected param flapping), and it is available again on the first frame whose readings differ. Edges are logged with carlog.
- Why: the pedal reports the raw ADC of both channels; a live sensor jitters by several raw steps every frame. In every Pre-AP drive log on hand (two pedals, 50 Hz and 100 Hz) the pair never repeated for more than 2 consecutive frames (about 20 ms); the 1 s window is about 50 times that. The accelerator command and the car speed do not move these readings (the pedal reports the driver's foot, and writes max(command, foot) to the DI), so only the time window is used.
- Not enforced: a cross-check of the two channels (INTERCEPTOR_GAS2 reads half scale). It is measured in the logs only for now.
- Safety-relevant: yes, it can only take the pedal away (no new enable path). No panda, CAN or command change.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_pedal_frozen.py`. Test rigs that send GAS_SENSOR now move the second channel by one raw step per frame, like a real sensor.

## Pre-AP panda safety: Comma Pedal GAS_SENSOR counter and checksum checked
- Platforms: Pre-AP Model S with the Comma Pedal (safety flag `TESLA_FLAG_PREAP_PEDAL`). AP1 and Pre-AP without the pedal are unchanged.
- Reference behavior: the Pre-AP safety mode read gas_pressed from GAS_SENSOR (0x552) with the rx check's `ignore_checksum` and `ignore_counter` set, so a corrupt or repeating frame could still set or clear gas_pressed, and nothing in the panda tied an enabled GAS_COMMAND (0x551) to a healthy pedal. Older upstream openpilot checked both for its accelerator interceptor.
- Our behavior: `opendbc_repo/opendbc/safety/modes/tesla_preap.h` checks every 0x552 frame on the latched pedal bus: the length and the pedal checksum ((0x52 + 0x05 + sum of bytes 0-4) & 0xFF in byte 5) must match, and the 4-bit counter (byte 4 low nibble) must advance by one, with the same tolerance as the generic counter check (+1 per wrong step, -1 per right one, invalid at `MAX_WRONG_COUNTERS`). A frame with a bad checksum never drives gas_pressed and does not move the counter state; the pedal stays invalid until a frame with a good checksum arrives. While the pedal is invalid every enabled GAS_COMMAND is blocked. Disabled (zero-accelerator) commands, steering and controls_allowed are untouched, and the rx check entries keep their rate check. The state resets on safety init.
- Why: the Pedal is the only accelerator source in Pre-AP pedal longitudinal; the panda should not let accelerator through on a pedal whose frames it cannot trust. In every Pre-AP drive log on hand all 0x552 frames had a valid checksum, and the counter skipped at most one step at a time (5 single skips, all during the pedal's startup fault), so the counter state never passed 1 of 5.
- Safety-relevant: yes, it can only block an enabled pedal command (no new allow path).
- Tests: `opendbc_repo/opendbc/safety/tests/test_tesla_preap_pedal_integrity.py`; `test_tesla_preap.py` now sends a valid counter and checksum on GAS_SENSOR.

## GPS position: Tesla GPS primary, comma GPS as sanity check and fallback
- Platforms: AP1 Model S and Model X, AP2 / AP2.5 Model S and Model X, Pre-AP Model S (when the car sends 0x3D8). Cars
  without Tesla GPS use the comma GPS as before.
- Reference behavior: stock 0.11.2 uses the comma fix. Earlier BogPilot builds checked the comma fix against the car's GPS
  and later blended the two with a Kalman filter; the blend oscillated with the arrival phase between the two sources.
- Our behavior: carstate reads 0x3D8 `MCU_locationStatus` (frequency 0) and the 0x2F8 heading / speed it already reads
  (`opendbc_repo/opendbc/car/tesla_ap1/car_gps.py`), decoded only on a new frame. card sends it as `bogpilotCarGps`
  (service on the `CustomReserved11` id, about 1 Hz, not logged). The car fix is moved forward along its heading by its speed
  times the elapsed time plus the lag, the lag being the running median of the measured along-track gap (0.6 s until
  3 pairs, kept in 0-1.5 s).
- Selection (`system/bogpilot/car_gps_blend.py`, `BLEND_CAR_GPS`, on): while the Tesla fix is fresh and believable, the
  lag-corrected Tesla position is used; the two sources are not averaged. A car fix older than 2 s, with no or
  saturated accuracy (0 or over 25 m), without a fresh 0x2F8, or standing still for more than one repeated frame while the
  car moves is not used: the comma GPS is the fallback.
- Sanity check: a transient comma jump is ignored and the Tesla fix stays primary. The Tesla GPS is marked suspect, and the
  output falls back to the comma, only after 5 consecutive self-consistent comma fixes at least 50 m away. Only comma fixes
  with a reported accuracy above 0 and at most 10 m count, and only while the car's GPS speed is at least 3 m/s. The comma 3X
  modem reports no accuracy, so it never marks a fresh Tesla fix suspect; neither does a comma fix while the car is stopped.
  After 2 consecutive fresh, agreeing fixes the Tesla GPS is primary again. A switch between sources within 20 m of each
  other fades over 2 s.
- Publishing: qcomgpsd (comma 3X, `gpsLocation`) and ubloxd (comma 4 / u-blox, `gpsLocationExternal`) publish the selected
  position through `system/bogpilot/gps_blend_msg.py`, so mapd v2 reads it directly. The mapd feed and the Mapbox filler
  (`osm/gps_feed.py`, `osm/consumer.py`) use the same selector and pass an already selected car position through. When the
  comma has a usable fix that agrees, its GNSS time and altitude are kept. When the car position replaces a missing comma
  fix, the Unix time is zero, so the system clock (`timed`) is never set from Tesla bus GPS.
- Display: the no-GPS icon appears after 1 s without usable GPS on `gpsLocation` / `gpsLocationExternal`. A published
  Tesla position counts as usable. A chime plays when the icon appears more than 60 s into a drive, at its own
  No-GPS Chime Volume. Mapd / CSC problems show a separate crossed-out left-turn arrow.
- Limits: the Tesla GPS is not used for steering. Speed caps from the map (Map Curve Speed, map speed limits) can only lower
  speed and never go above the set speed or a stalk tap.
- Why: the car's own GPS is steadier, arrives sooner after start and stays still when parked, while the comma can jump.
- Safety-relevant: no new command path.
- Tests: `openpilot/system/bogpilot/tests/test_car_gps_check.py`, `openpilot/system/bogpilot/tests/test_car_gps_blend.py`,
  `openpilot/selfdrive/test/bogpilot_invariants/test_gps_invariants.py`, `opendbc_repo/opendbc/car/tesla_ap1/tests/test_car_gps.py`,
  `openpilot/selfdrive/car/tests/test_bogpilot_car_gps.py`, `openpilot/system/bogpilot/osm/tests/test_gps_feed.py`,
  `test_supervisor.py`, `test_consumer.py`.


## Longitudinal: corroborated braking-lead fast aLeadTau (AP1 / AP2 / Pre-AP)
- Platforms: AP1, AP2, and Pre-AP with radar retrofit (openpilot/selfdrive/controls/lib/corroborated_brake_tau.py).
- Reference behavior: stock radard.py decays aLeadTau via a FirstOrderFilter (~0.8 s lag).
- Our behavior: when radar and camera corroborate a braking lead (radar=True, modelProb >= 0.80, aLeadK <= -0.50
  for 0.15 s on the same track), CorroboratedBrakeTau tightens aLeadTau to FAST_TAU = 0.0 s with release
  hysteresis (CAM_PROB_OFF = 0.65, A_LEAD_OFF = -0.25) to prevent chatter.
- Safety-relevant: yes. Tightens lead-braking response without weakening lead following or changing panda safety.
- Tests: openpilot/selfdrive/controls/tests/test_corroborated_brake_tau.py.
- Credits: BogPilot; upstream legacy port.

## Mapd v2: current-road-only lookahead and non-blocking offline tile loading
- Platforms: all mapd v2 consumers (openpilot/system/bogpilot/osm/junction_next_way.py, mapd_v2.py, supervisor.py).
- Reference behavior: earlier mapd v2 loaded offline Cap'n Proto tiles synchronously inside plannerd's 20 Hz loop.
- Our behavior: mapd v2 plans only for the current road. The lookahead continues while the way simply continues, and at a
  junction only along a legal continuation with the same name or ref that turns less than 45 degrees; otherwise it ends at
  that node. Blinkers and navigation never add a turn, and signaling a turn or a lane change never drops map curves.
  Offline tile parsing (TileStore) and this junction correction run in a separate non-real-time worker process
  (`openpilot/system/bogpilot/osm/tile_worker.py`: SCHED_OTHER, nice 10, cores 0-2). plannerd starts it when it first needs
  the map path and talks to it over non-blocking pipes; tiles are never parsed in the planner. If the tiles are not loaded,
  the worker fails, or no answer arrives within 2 s, the sample is used unchanged, as with no tiles. A worker that exits is
  restarted no sooner than 30 s later. The debug health readout does not start the worker on its own.
  The worker loads offline.capnp via a local SchemaParser with no temp files or global import-hook mutation, reloads when
  leaving the home tile, and logs load errors at a limited rate. _map_path() is gated on the CSC toggle. Mixed sparse/dense
  heading guard keeps v_in/v_out distinct and suppresses isolated opposite-sign dipole pairs. Background mapd
  binary staging runs only when offroad/parked (swap_allowed()).
- Safety-relevant: yes. Eliminates ~12 s plannerd stalls and false straight-highway slowdowns.
- Tests: openpilot/system/bogpilot/osm/tests/test_junction_next_way.py, test_mapd_v2.py, test_supervisor.py,
  test_tile_worker.py, test_tile_loader_priority.py.
- Credits: BogPilot; mapd (MIT, pfeiferj).

## AP1 longitudinal smoother (Ap1AccelSmoother) and bypass rules
- Platforms: AP1 / AP2 (opendbc_repo/opendbc/car/tesla_ap1/long_smooth.py, carcontroller.py).
- Reference behavior: previous smoother bypassed jerk limiting for any target <= -2.0 m/s^2 regardless of source.
- Our behavior: only FCW, LongControl stopping (urgent=True), and lead braking (lead_braking=True) may bypass the
  smoother at <= -2.0 m/s^2. Curve Speed Control and other non-lead requests always slew at AP1_FULL_JERK_LIMIT.
  Accelerator-handoff seeding only uses gas_seed when target > 0.05 m/s^2 so stale post-accelerator ticks never spike.
  Ap1Planning owns a single shared RegenAccelEstimator updated once per tick on canValid. Lead-regen seeds onset
  from a_prev, uses BRAKING_CAM_PROB_OFF = 0.65 hysteresis, and ramps out at RELEASE_JERK.
- Safety-relevant: yes. Prevents sudden -3.0 m/s^2 CAN slams while preserving immediate emergency/lead braking.
- Tests: opendbc_repo/opendbc/car/tesla_ap1/tests/test_ap1_long_smooth.py, test_ap1_regen_aware.py.
- Credits: BogPilot; Tinkla; upstream legacy port.

## AP1 steering override thresholds and CAN / cluster timing
- Platforms: AP1 / AP2 (opendbc_repo/opendbc/car/tesla_ap1/override.py, carcontroller.py, ride_height.py, cluster.py).
- Reference behavior: angle-error and rate overrides previously tripped on openpilot's own steering commands mid-curve;
  startup emitted 0x2b9 before Tesla safety mode; 0x308 bursts paced on ticks; cluster overwrote stock ALC state 3.
- Our behavior: angle-error and rate overrides require at least 1.25 Nm held for 60 ms. carcontroller holds 0x2b9
  until pandaStates reports Tesla safety mode, paces 0x308 bursts by elapsed time (>= 20 ms), and passes stock
  DAS_autoLaneChangeState values 2..5 through unchanged when no blinker is active.
- Safety-relevant: yes. Prevents false mid-curve steering release, startup/burst panda TX rejects, and lost cluster status.
- Tests: opendbc_repo/opendbc/car/tesla_ap1/tests/test_ap1_tx_timing.py, test_ap1_cluster_dbc.py.
- Credits: BogPilot; Tinkla; upstream legacy port.

## Longitudinal: downhill speed holding with no car ahead

- Our behavior: on AP1 and AP2 / AP2.5 Model S and Model X with openpilot longitudinal, and on Pre-AP with the Comma Pedal, after 1 s of steady cruising at or below the set speed with no car ahead, no curve, no set-speed drop and no pedal input, a brief downhill that carries the car slightly above the set speed is absorbed gently with regen over a 5 s horizon instead of the sharper normal above-set response. Up to about 3.4 mph over the set it stays within regen; from there it blends back to the normal above-set response, fully back by about 5.6 mph over. Any car ahead, including a stopped car published by the stopped-lead gate from a faint camera hint, a curve, a lower set speed, a forced stop, Experimental Mode or either pedal ends it on that tick. The driver's stored set speed is never changed.
- Regen limit: AP1 / AP2 use the regen estimate for the car and pack temperature; Pre-AP uses its own Pedal Regen Limit, with the same margin.
- Safety-relevant: low. It only makes small overspeeds gentler; braking that is needed is never limited.
- Code: openpilot/selfdrive/controls/lib/downhill_regen.py, longitudinal_planner.py.
- Tests: openpilot/selfdrive/controls/tests/test_downhill_regen_hold.py, test_preap_downhill_regen_hold.py, openpilot/selfdrive/test/bogpilot_invariants/test_downhill_regen_invariants.py, test_preap_downhill_regen_invariants.py.

## Longitudinal: stopped cars around a slight bend (faint camera hint)

- Our behavior: the stopped-lead gate can pick up a stopped radar car around a slight bend from a faint camera hint (camera probability at least 0.05) when the radar track and the hint agree closely side to side (within 0.50 m, about 1.6 ft), the hint persists about 0.45 s, and the car is within 70 m (about 230 ft). Braking for it stays capped at 1.5 m/s^2 of slowing until the camera fully locks on. It only adds braking.
- Platforms: AP1 and AP2 / AP2.5 Model S and Model X with openpilot longitudinal; the Pre-AP Model S only with openpilot longitudinal and the Bosch radar retrofit.
- Code: openpilot/selfdrive/controls/lib/stopped_lead_gate.py.
