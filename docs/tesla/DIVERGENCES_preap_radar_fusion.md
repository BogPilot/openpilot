# Pre-AP Bosch radar retrofit: radar and camera lead-fusion rules

The radar and camera lead-fusion rules that ran on the AP1 Model S and Model X now also run on the Pre-AP Model S, but only
when BOTH of these are true at car start:

- the Bosch radar retrofit is on (CarParams.radarUnavailable is False), and
- openpilot longitudinal is on (the Comma Pedal was found; CarParams.openpilotLongitudinalControl).

A Pre-AP car without the retrofit (camera lead only) or without a Comma Pedal (steering only, stock cruise) is unchanged.
AP1 Model S and Model X are unchanged. Code: `openpilot/selfdrive/controls/lib/preap_radar_fusion.py` and the switches in
`radard.py`, `radar_priority.py` and `stopped_lead_gate.py`.

## Rules and how each applies on Pre-AP
| Rule | On Pre-AP |
|---|---|
| Stopped lead gate (11 mph and up, 49 to 492 ft, within 3 ft of the planned path, 0.5 s, camera confirms a stopped or slow car) | on, same numbers |
| Radar lead lock (a followed radar car that slows to 6.7 mph or less) | on, same numbers |
| Steady moving radar track as the lead when the camera has none, and the radar confirmation of a far camera-only lead | on, same numbers |
| Opt-in close radar-only lead (file switch, off by default) | on, still opt-in |
| Braking cap 1.5 m/s^2 (0.15 g) and no cruise acceleration while closing fast | on (planner, driven by the lead mark) |
| Full braking raise to 3.5 m/s^2 (0.36 g) for a close stopped or slow lead | on, see below |
| Close stopped radar ghost left out (under 15 ft, under 9 mph, camera sees no car) | on |
| Far unconfirmed lead held for 0.5 s (200 ft and more, camera confidence under 0.5, over 8 s away) | on |

The AP1 one-frame lead glitch filter is not part of this and stays AP1 only.

## Why these are safe on the retrofit radar
- Every rule that creates a lead from a radar track (stopped lead gate, steady radar track, opt-in radar-only lead) needs that
  track to be CLOSING at 1 m/s or more (the gate and the steady track also need the range change to match its Doppler speed). The
  fixed-range returns measured on a Pre-AP retrofit drive (range fixed, relative speed 0, see DIVERGENCES_preap_radar_filters.md)
  are never closing, so none of these rules can pick one up, before or after the stuck-track filter flags it. The radar lead lock
  only keeps a track that stock matching already chose and the camera still agrees with.
- The 0.11.2 Pre-AP layers stay in front of everything: the Bosch point gate (range and 50% existence), the stuck-track filter,
  and the disabled stock low-speed radar lead. The new rules add braking only; none raises a set speed or an acceleration.
- radar_interface.py sends no radar points while the retrofit radar is not ready, faulted or silent. Each rule drops its own
  state on the first frame without its track (lock id, gate active track and history, radar priority and radar-only histories),
  and after the radar returns the gate needs a fresh 0.5 s window. A track that first reappears closer than it could be stopped
  behind at 3 m/s^2 is not taken.

## Regen-only braking
A Pre-AP car brakes by regen only. The Comma Pedal command is clipped at the Pedal Regen Limit (1.5 m/s^2 at most, about 0.15 g),
which is exactly the 1.5 m/s^2 lead braking cap, and a logged Pre-AP drive delivered about 1.1 m/s^2. So:
- the 1.5 m/s^2 cap does not hold the car back (the pedal cannot ask for more);
- the raise to 3.5 m/s^2 changes only the plan: the pedal still asks for its regen floor, and a plan past 1.2 m/s^2 for 0.3 s
  shows the existing "Brake if needed - Regen limit" alert (selfdrived/preap_regen.py), so the driver is asked to brake for a close
  stopped car instead of the plan understating the need. Nothing is disengaged.

## Settings
Same files as AP1: AP1StoppedLeadGate, RadarLeadLock, RadarPriorityLead (off with 0), RadarOnlyCloseLead (on with 1).
The Vehicle Controls row for the stopped lead gate is still shown on AP1 only, so on Pre-AP the gate follows the file (on by default).

## Tests
`selfdrive/controls/tests/test_preap_radar_fusion.py`.
