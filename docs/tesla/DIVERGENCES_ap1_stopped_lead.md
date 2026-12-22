# AP1 stopped cars: radar lead lock and stopped lead gate

Two radard additions for a stopped or nearly stopped car ahead that the camera reads as still moving. Both run only on the
AP1 Model S, the AP1 Model X with openpilot longitudinal, the AP2 / AP2.5 Model S and Model X with openpilot longitudinal,
and the Pre-AP Model S with the Bosch radar retrofit and openpilot longitudinal (docs/tesla/DIVERGENCES_preap_radar_fusion.md). Every other car: never. Both only ever add braking;
neither touches the set speed, the tap-latch speed, the planner's speed limits, or panda safety.

## 1. Radar lead lock (always on; hidden kill switch `/data/params_bogpilot/RadarLeadLock` = `0`)
Stock `match_vision_to_track` drops a radar match whose speed is 3 m/s (6.7 mph) or less when the camera's speed for the
lead differs by 10 m/s or more. That is meant for stationary clutter, but it also fires when the car we are already
following brakes to a stop while the camera still reads it at 30+ mph: the planner then follows a "moving" camera lead.

The lock keeps the radar track that was the camera-matched lead on the previous frame, only while all of these hold:
- the track is now at or below 3 m/s (where stock would drop it);
- the camera lead's distance still agrees (the stock 25% / 5 m (16 ft) distance gate);
- the track stays within 1 m (about 3 ft) of the model's planned path at its distance.
It is used only when stock has no radar match or matched a farther track. A stationary object that was never a matched
moving lead can never be locked.

## 2. Stopped lead gate (`AP1StoppedLeadGate`, **default on**)
Vehicle Controls row "Tesla AP1: Brake for Stopped Cars the Radar Sees"; file `/data/params_bogpilot/AP1StoppedLeadGate`
(`0` turns it off). Read once when radard starts (next car start).

From 11 mph up, a radar track becomes leadOne when, for a full 0.5 s:
- it is 15 to 150 m (49 to 492 ft) ahead, moving between -1.5 and 4 m/s (stopped or crawling), and closing;
- it is within 1 m (about 3 ft) of the planned path at its distance;
- the camera reports a lead (any confidence from 0.15) within 20% of its distance in at least 60% of the frames, and no
  moving radar car in our path sits at that camera distance (the camera is not simply seeing a moving car);
- its range change matches its Doppler speed within 2.5 m/s;
- if it first qualifies closer than 100 m (328 ft), stopping behind it needs no more than 3 m/s2 (returns that only line
  up that late were overhead signs, bridges and roadside objects in replay; real stopped cars were all caught earlier).
It does not replace a closer radar-backed lead, a slow lead already at about the same distance, or any lead that already
asks for more than 1 m/s2 of braking. It does replace a camera-only lead at about the same distance (the camera's own view
of the same car, read as moving). It holds while the camera keeps lining up (gaps up to 1 s).

The lead carries the mark `modelProb = 0.002`. The planner treats it like a Radar Priority lead: lead braking capped at
1.5 m/s2 (3.4 mph per second) and no cruise acceleration while it is present. When the camera agrees, stock matching takes
over and the cap no longer applies.

Because the stock lead MPC brakes for a far stopped car only late, the planner also adds one `min()` candidate while the mark
is present (`radar_priority.StoppedGateSettle`): the constant deceleration that stops 6 m behind the car, times 1.1, never more
than 1.5 m/s2, ramped on and off at 2 m/s3. It is always zero or negative, so it can only add braking.

Known cost: an overhead sign or bridge that the camera lines up with can cause a short, gentle slowdown. The radar's height
(dZ) is not in radarTracks, so it cannot be used to reject them.

## Tests
`selfdrive/controls/tests/test_stopped_lead_gate.py` (rules, switches, platforms, real RadarD),
`selfdrive/controls/tests/test_stopped_lead_gate_planner.py` (real planner; AGNOS only),
`selfdrive/ui/tests/test_ap1_stopped_lead_gate_row.py` (settings row).
