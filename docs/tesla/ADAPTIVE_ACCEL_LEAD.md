# Adaptive Accel Near Lead (AP1 and Pre-AP)

Toggle `AdaptiveAccelLead`, Gas / Brake > Longitudinal Tuning, legacy Teslas only (AP1 Model S / X, Pre-AP Model S). ON by default
on all three, on the comma 3X and the comma 4 (same row, same place). The registry default is "1" (fresh installs and "Reset BogPilot
Settings to Defaults"); "Reset to stock" writes "0". Devices updated from an earlier build get it On once
(bogpilot_ap1_profile.py, apply_legacy_tesla_adaptive_lead_on_once, marker AdaptiveLeadForcedOn2), even if it was saved Off
or the Longitudinal Tuning page was used. After that the driver's own choice stays: changing the toggle in Settings writes the
marker too (so the force never overrides a choice), the marker is never cleared by a reset and it is not part of any settings
backup, so a restored backup keeps the value it holds.
Editable while driving, like the rest of Gas / Brake. Needs Longitudinal Tuning on.

Credit: NAP / sunnypilot Tesla Pre-AP "Adaptive Accel Limits" (MIT). The follow-limit table and the 1.2x..1.5x blend are NAP's values.

## What it does
Near a tracked lead the final planner accel is capped: `cap = ceiling*(1-s) + follow_limit(v)*s`, where `s` = clip(1 - (r - 1.2)/0.3, 0, 1),
`r` = (lead gap + v_lead^2 / 2*2.5) / (v^2 / 2*2.5 + t_follow*v + 6). `ceiling` = the accel max the cruise path may ask for now (the
Gas / Brake profile max, or the stock limit). Only a positive request is lowered; braking, stop logic, FCW and the MPC are untouched.
Cap code is not called at all when the toggle is off.

`follow_limit` (m/s -> m/s^2): 0:0.3  1.3:0.6  7.5:0.9  15:0.8  25:0.7  30:0.5  40:0.45  (NAP `ACCEL_PREAP_FOLLOW`, unchanged)

## Existing behaviour (before this change)
`Profiles.limits` and `get_cruise_accel` limit only the cruise-speed path by speed and profile. A lead only restores full braking
(`tracking_lead` -> minimum = ACCEL_MIN). Nothing lowers accel as the gap closes.

## Pull-away relaxation
When the lead pulls away from a stop, the cap used to hold the launch near its 0.3 m/s^2 table floor, and around 10-12 mph the
Human-Like Following time springs back from its low-speed value to the personality value (Relaxed 2.0 s). The longer following
time makes the cap read the gap as close again, so it clamped accel to about 0.9 m/s^2 while the lead was still faster and
still speeding up.

The cap now relaxes while the lead is pulling away:
- Pull-away means a tracked lead that is faster than the car by more than 0.3 m/s (about 0.7 mph) and is not slowing down
  (lead accel aLeadK >= 0).
- It must hold for 0.3 s (6 planner ticks) before the cap relaxes, so one noisy radar frame cannot trigger it.
- Once confirmed, the relaxation fades in over 0.5 s. While relaxed, less of the follow limit applies (none when fully
  relaxed), and the follow limit used by the cap is at least 0.8 m/s^2 instead of 0.3.
- While relaxed, the following time the cap uses never rises above the lowest value seen since the pull-away began, so the
  spring-back cannot re-clamp.
- Full cap strength returns on the first tick the lead stops pulling away: the lead levels off in speed with the car, the lead
  starts slowing, the car starts closing, or the lead is lost. Disengaging, or the driver pressing the accelerator pedal or
  the brake, also resets it.

The cap is still only a ceiling in the lowest-wins arbitration: it never raises a request, never touches braking, and never
commands above the set speed or a tap latch. With no lead, or a lead holding station or slowing, the cap is exactly as before.

