<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/bogpilot_logo_white.png">
  <img src="docs/media/bogpilot_logo_dark.png" alt="BogPilot" width="200">
</picture>

# BogPilot for legacy Tesla Model S and Model X

openpilot 0.11.2 for legacy Tesla Model S and Model X: Autopilot 1 Model S, Autopilot 1 Model X, Pre-Autopilot Model S, and Autopilot 2 / 2.5 Model S and Model X (beta and auto-detected on this comma 3 branch and the comma 3X branches). Confirmed working on the comma 4 with the Autopilot 1 Model S.

</div>

> [!CAUTION]
> **This branch, `bogpilot-tesla-c3`, is for the comma 3 only, and is in development.**
> It is a separate branch for the comma 3 (AGNOS 18.4 userspace). Do not install it on a comma 3X or a comma 4, and do
> not install the comma 3X branches on a comma 3. What this branch changes, and what is in place so far, is listed in
> [docs/tesla/DIVERGENCES_C3.md](docs/tesla/DIVERGENCES_C3.md).
>
> **On this branch:** install on a comma 3 with `installer.bogpilot.app/bogpilot-tesla-c3` (or `installer.bogpilot.app/c3`);
> see [docs/tici/INSTALLER.md](docs/tici/INSTALLER.md) and [docs/tici/BETA_TESTING.md](docs/tici/BETA_TESTING.md).
> This branch supports the Pre-Autopilot Model S and the Autopilot 1 Model S and Model X, includes beta
> Autopilot 2 / 2.5 Model S and Model X support (openpilot longitudinal needs a second panda on the powertrain bus), and adds
> the optional Pre-Autopilot Tinkla Buddy instrument cluster display. The comma 3X and comma 4 notes below describe
> the comma 3X branches.

BogPilot is a community fork of FrogPilot, which is a fork of openpilot. It is not a comma product. You are always
responsible for driving: keep your hands on the wheel and your eyes on the road, and be ready to take over at any time.

> [!IMPORTANT]
> **`bogpilot-tesla` is supported and tested on the comma 3X on AGNOS 19.9.**
> It is also confirmed working on the comma 4 with the Autopilot 1 Model S.
> Install URL: `installer.bogpilot.app/bogpilot-tesla`
>
> **comma 4:** confirmed working on the Autopilot 1 Model S. Autopilot 1 Model X and
> Pre-Autopilot Model S, and Autopilot 2 / 2.5 Model S and Model X are untested on the comma 4.
>
> Installing on a comma 4, including the AGNOS 19.9 update on a new device: [docs/comma4_install.md](docs/comma4_install.md)
>
> **comma 3:** do not install `bogpilot-tesla`. comma does not officially support AGNOS 19.9 on comma 3 hardware.
> Use `bogpilot-tesla-c3` (AGNOS 18.4 userspace):
> `installer.bogpilot.app/bogpilot-tesla-c3` (or `installer.bogpilot.app/c3`).

> [!WARNING]
> **Autopilot 1 Model X, Pre-Autopilot Model S, and Autopilot 2 / 2.5 Model S and Model X are untested on the comma 4.**
> If you try one of these, expect problems and report them in GitHub Issues.
> The comma 4 is confirmed working on the Autopilot 1 Model S. The comma 3X remains
> the supported device for every car in the table below.

[![BogPilot on a legacy Model S (replay, signs and plates blurred).](docs/media/bogpilot_ui_replay_poster.png)](https://github.com/user-attachments/assets/bd31ac4c-b7e6-4b28-ac7b-2f897dcfb026)

*BogPilot on a legacy Model S (replay, signs and plates blurred). Click the picture for the video.*

## Supported cars

| Car | Platform | Steering | Speed control | Road testing so far |
|---|---|---|---|---|
| Model S, Autopilot 1 (2014 to 2016) | `TESLA_AP1_MODELS` | yes | openpilot longitudinal, including engage from a stop; or the car's own cruise (stock TACC) with Disable openpilot Longitudinal Control | Drive tested by the maintainer on this build line, the most tested car, and confirmed working on the comma 4 |
| Model X, Autopilot 1 (2016) | `TESLA_AP1_MODELX` | yes | openpilot longitudinal is on by default, including engage from a stop; stock TACC is still available with Disable openpilot Longitudinal Control | Drive tested on recent builds, with drive logs, with openpilot steering and with openpilot longitudinal |
| Model S, Pre-Autopilot (2012 to 2014) | `TESLA_PREAP_MODELS` | yes | only with a Comma Pedal. Without a pedal, a pull engages steering only and a double pull arms the car's own cruise | Drive tested on several Pre-AP cars, with drive logs, with and without the Comma Pedal and with the Bosch radar retrofit |
| Model S and Model X, Autopilot 2 / 2.5 (2016.5 to 2019) | `TESLA_AP2_MODELS`, `TESLA_AP2_MODELX` | yes | openpilot longitudinal, including Experimental Mode, only with a second panda (an external black panda or an external H7 panda) on the powertrain bus. Without it the car is steering only and keeps its own cruise | Beta and auto-detected on this comma 3 branch and the comma 3X branches (works with Tinkla's AP2 harness and xnor's HW2 Dual CAN Harness Box). Confirmed on a real AP2 car on the comma 3X with openpilot longitudinal and Experimental Mode; still in beta across AP2 / AP2.5 trims. Not yet road-tested on the comma 3. With only one panda, an AP2 Model X is detected as an AP1 Model X, which uses the same steering |

**Devices.** The comma 3X is supported on every car in the table. The comma 4 is confirmed working on the Autopilot 1 Model S. Autopilot 1 Model X, Pre-Autopilot Model S, and Autopilot 2 / 2.5 Model S and Model X are untested on the comma 4.

**How the car is found.** AP1 cars have no firmware version rows, so they are recognised by their chassis CAN signature,
and a Model X is told apart from a Model S by its own CAN frames. A Pre-AP Model S is detected from a Comma Pedal with no
Mobileye on the camera bus. A Pre-AP Model S without a pedal is detected from the same chassis signature, no Autopilot
frames, and the gateway car configuration. An Autopilot 2 / 2.5 Model S or Model X is detected after the AP1 and
Pre-AP checks, from its own CAN markers or from powertrain traffic on the second panda (beta and auto-detected on
this comma 3 branch and the comma 3X branches). Any Pre-AP car, and an Autopilot 2 / 2.5 car, can also be picked in
Car Selection. Car Selection is
only a fallback: a car that detection recognises always wins over a saved Car Selection choice.

**Starting steering values.** paramsd starts from a steer ratio of 14.0 on the AP1 and Pre-AP Model S, 16.8 on the AP1
Model X, and 15.0 on the AP2 / AP2.5 Model S and Model X, then learns each car's own value. A learned value you already have is kept. The panda steering limits do not
depend on these numbers.

### Optional hardware
- **Comma Pedal (Pre-AP):** needed for openpilot speed control on a Pre-AP car. It must be calibrated while parked
  (Vehicle Settings). A wired but uncalibrated pedal gives steering only.
- **Bosch radar retrofit (Pre-AP):** radar gateway in the panda, donor type and donor VIN settings, Flip Radar, Radar
  Offset, Test Radar and Calibrate Radar. Off by default. Drive tested on Pre-AP cars with the retrofit; final
  confirmation is pending.
- **Retrofitted AP1 stalk (Pre-AP):** detected automatically after you hold two different follow distances for about
  2.5 s each.
- **Air suspension (AP1 Model S and Model X):** Auto Height, see below.
- **Second panda (Autopilot 2 / 2.5):** an external black panda or an external H7 panda on USB, used
  for the powertrain bus (buses 4 to 7). The comma 3's internal panda stays the main panda. The second panda's app
  firmware is updated automatically only if it already has a development bootloader and the ignition is off; the
  bootloader is never written and DFU is never used. An offroad alert says when a second panda is not used.
- **Tinkla Buddy (Pre-AP):** Pre-AP: Tinkla Buddy Instrument Cluster in BogPilot > Vehicle Settings
  (shown only on Pre-AP, off by default). When on, BogPilot sends the Autopilot display messages on the chassis bus so
  a Tinkla Buddy can show them on the instrument cluster of a Pre-AP Model S with an MCU1 screen. Display only.

## What's new

This list covers the work since the last update of this branch, newest first. Full notes are in `RELEASES.md`, and
every change from the references is listed in `docs/tesla/DIVERGENCES.md`.

### Latest build
- **Pre-AP Tinkla Buddy instrument cluster (optional, Pre-AP only, off by default):** on a Pre-AP Model S with an MCU1
  screen, BogPilot sends the Autopilot display messages on the chassis bus so a Tinkla Buddy can show them. Display only.
- **Autopilot 2 / 2.5 Model S and Model X (beta):** auto-detected (AP1 by CAN, then Pre-AP by CAN, then AP2, with Car
  Selection as a fallback only) and driven with AP1 steering, stalk controls, radar and lead filters, instrument cluster
  takeover and regen / decel tuning. Works with Tinkla's AP2 harness and the HW2 Dual CAN Harness Box.
- **Second panda on the comma 3 (AP2 / AP2.5 openpilot longitudinal and Experimental Mode):** an external black panda or
  external H7 panda on USB can join as the second panda for the powertrain bus. Its app firmware updates automatically
  only if it already has a development bootloader and the ignition is off.
- **Map data (mapd v2):** map curve speeds and speed limits are ignored whenever GPS has no usable fix or is stale
  (more than 3 s), which prevents false low curve targets during GPS cold starts.
- **Lane change defaults on new installs:** minimum lane change speed 35 mph and lane change time 1.5 s. Automatic Lane
  Changes stays off, and saved settings are kept.
- **Jetlink on the comma 3:** while driving with Jetlink on, Jetlink reads the car's state from the driving model's own
  connection instead of opening a second one, so the programs reading the car's state stay below the messaging limit.
- **comma 3 settings storage:** pandad keeps settings and panda state in `/data/params`, so they are kept across restarts
  and updates.
- **AP1 Model X with openpilot longitudinal:** Gas / Brake shows the Speed Limit Controller page and the standstill tap
  speed row, and Tesla Tuning shows the Standby Brake Limit, Standby Jerk Down and Standby Jerk Up rows, as on the
  Model S. No default changed.

### Earlier update
- **Map curve speed holds through short map data gaps.** When mapd briefly stops reporting a curve (for example when it
  switches to the next road segment), the curve point is kept for up to 3 s instead of being released at once, so the car
  no longer speeds up into a curve and then brakes late.
- **Software update button greyed out while onroad.** The updater only runs offroad, so
  the button now reads "available when offroad" instead of doing nothing.
- **Steer ratio starting value 14.0 for the AP1 and Pre-AP Model S** (was 15.0), where paramsd settled on real Model S
  drives. The AP1 Model X stays at 16.8.
- **Fewer storage writes:**
  - Learned values and counters now save on the same 10 to 60 s cadence as stock openpilot: curve speed learning every
    60 s and only when it learned something, Tesla trim refinements at most every 60 s, drive stats every 60 s, speed
    limit memory at most every 10 s.
  - The Pre-AP pedal status row reads the car's own message; the pedal heartbeat files are gone.
  - The stalk Experimental Mode toggle saves without blocking the car process.
  - Curve speed data is capped at 5,000 entries; the least recently seen entry is dropped first.
  - Auto Height settings save like a stock toggle (synced to storage), off the UI thread.
  - Map downloads started while driving are limited to 5 Mbit/s, run at the lowest normal priority and stay on cores
    0 to 2, away from the driving processes. Automatic map updates wait until the car is off.
- **Settings writes are never lost.** A setting saved in the background while another save was queued could be dropped;
  it is now always written.
- **Logging resync.** loggerd now resyncs with the video encoder when it rotates to a new segment ahead of it.
- **Pre-AP with the Comma Pedal: no stray wiper sweep.** openpilot cancels the car's own cruise only when it is really on,
  so engaging no longer sends an extra stalk message that could trigger a single wipe with the wipers in Auto.
- **AP1 stalk follow distance:** turning the follow distance ring while engaged no longer raises a Communication Issue
  alert. The personality on screen follows the ring at once and is saved once, 0.3 s after the ring stops.

### AP1 Model X
- openpilot longitudinal is on by default on a detected AP1 Model X, with engage from a stop, the Model S comfort
  features, stalk follow distance, stalk personality sync, Stalk Controls and single pull Speed Limit Control.
  Disable openpilot Longitudinal Control is the single row to go back to stock TACC with openpilot steering.
- With openpilot longitudinal on, the AP1 Model X also gets the Speed Limit Controller page and the standstill tap speed row
  under Gas / Brake, and the Standby Brake Limit, Standby Jerk Down and Standby Jerk Up rows under Tesla Tuning, as on the
  AP1 Model S. These rows were hidden on the Model X before; the car already used them at their default values, and no
  default changed. Human-Like Lane Changes is on by default on the Model X as on the Model S (it needs the radar and
  openpilot longitudinal; a saved Off is kept).
- Every default setting matches the AP1 Model S. Only the measured steering values, the Model X regen stop numbers and
  the Very Low height below are specific to the Model X.
- Blind spot monitoring as on the Model S: border, lane fill, the passing car effect and Loud Blindspot Alert, and lane
  changes wait for a clear side.
- Dash Cluster Integration as on the Model S: lane lines, engaged state and warnings on the instrument cluster, and
  openpilot's set speed with openpilot longitudinal.
- Steering uses a steer ratio of 16.8 and a steering delay of 0.15 s, measured on a real Model X. Wheelbase 2.965 m.
- Auto Height adds Very Low, the lowest height the Model X touchscreen offers (allowed by the panda only on a Model X).

### All supported cars
- **Curve Speed Control:** one planner slows for camera and map curves on AP1 and Pre-AP, starting earlier and easing out.
  mapd v2 and Map Curve Speed are on by default.
- **Auto Height (AP1 air suspension, off by default):** asks for your Park height when you shift into Park and your Drive
  height when you shift from Park into Drive. The panda allows it only while stopped, never while moving or engaged.
- **Drive Summary** after each drive on the home screen: percent of the drive with openpilot steering, distance,
  drive time and percent in Experimental Mode.
- **Map downloads on the device:** pick countries or U.S. states under Navigation > Maps.
- **Driving Model page:** extra models, including comma.ai's Cheddar, can be downloaded while the car is off or in Park. Each is
  checked before use and falls back to the stock model, which stays the default. Cheddar has not yet been driven.
- **Tesla Tuning page** (Advanced tuning level): acceleration ramp, comfort regen, stop shaper, curve braking and Pre-AP
  pedal limits, each starting at the car's current value.
- **Trim detection** on AP1 and Pre-AP: single or dual motor and Performance are read from the car. Display and comfort
  braking only.
- AP1 Model S and Model X openpilot longitudinal uses a 0.35 s actuator delay; Pre-AP stays at 0.4 s.
- Most settings can be changed while driving, as in FrogPilot 0.9.7. Settings the car reads only at start ask for a reboot;
  resets, downloads and pedal calibration still need Park or the car off.
- A tap up or down on the cruise stalk always sets your current speed, light or deep, on AP1 Model S and Model X with
  openpilot Longitudinal and on Pre-AP with the pedal. The tapped speed holds through speed limit changes until a stalk
  pull hands the speed back to the Speed Limit Controller. While stopped, the first detent changes the set speed by 1
  and the deep detent steps to the next 5.
  On the Model X these taps use the Model S stalk signals, which are not yet confirmed on a real Model X drive log, so Model X taps are provisional.
- AP1 steering recovers from temporary power steering faults (code 4 at any speed above about 0.7 mph, and a latched
  code 7) without a power cycle.
- New panda firmware (updates itself on the first start after updating): steering commands are limited to a safe
  cornering force on AP1 and Pre-AP and to ±360° of wheel angle, plus the Auto Height ride height rules above. Pre-AP
  steering requests stay within 20° of where the wheel is.

## Install

Requirements: on this comma 3 branch, a comma 3 and a harness for your car (see [docs/tici/BETA_TESTING.md](docs/tici/BETA_TESTING.md)). The comma 3X branches need a comma 3X or a comma 4 on AGNOS 19.9. The comma 4 is confirmed working on the Autopilot 1 Model S; Autopilot 1 Model X, Pre-Autopilot Model S, and Autopilot 2 / 2.5 Model S and Model X are untested on the comma 4.

1. On the setup screen, choose custom software and enter:
   comma 3 (this branch): `installer.bogpilot.app/bogpilot-tesla-c3` (or `installer.bogpilot.app/c3`).

   comma 3X / comma 4: `installer.bogpilot.app/bogpilot-tesla`

   comma 3X / comma 4 testing branch: `installer.bogpilot.app/bogpilot-tesla-alpha` (alpha, new fixes land here first).

   comma Connect branch (comma 3X / comma 4): `installer.bogpilot.app/connect` or `installer.bogpilot.app/bogpilot-tesla-connect` (branch `bogpilot-tesla-connect`, for comma Connect subscribers).
2. After install, check that Settings > Software shows branch `bogpilot-tesla-c3` on a comma 3 (or `bogpilot-tesla` on a comma 3X or comma 4).
3. Connect the harness and start the car. Vehicle settings appear once the car is detected.

The 0.9.7 / AGNOS 10.1 line stays on branch `bogpilot-tesla-0.9.7`. It has no shared history with this tree. Do not install
it on a comma 3X that is already on AGNOS 19.9.

## Features and defaults

A short list of BogPilot specific behaviour. Every setting has help text on the device.

- **comma 4: cruise chimes and the volume settings.** The comma 4 menu does not show the help text for these settings.
  - **Cruise Engage and Disengage Chimes** is an on/off switch, shown on AP1 and Pre-AP Teslas, and it is on by default. It decides whether openpilot plays its engage and disengage chime when cruise turns on or off. Turn it off if the car already chimes on its own, so the two sounds do not play together.
  - **Engage Volume** and **Disengage Volume**, in the Alert Volume Controller, set how loud those same two sounds are. Each one can be Muted, a fixed percent, or Auto. They are separate, so engage and disengage can be set differently.
  - Those volume settings are used only when **Alert Volume Controller** is on. If the controller is off, every alert follows the automatic volume, which follows how loud the cabin is, and a saved Muted on Engage Volume or Disengage Volume is not applied.
  - If the controller is on and one of those volume rows is Muted, that sound stays silent even when Cruise Engage and Disengage Chimes is on.

- **Pedal gauge** (Pedals on Screen, default On): three bars for brake, regen and acceleration while openpilot
  longitudinal is active. Display only.
- **Override Sensitivity** (default 2): how hard you push the wheel to take over steering, 2.5 Nm at level 1 down to
  1.5 Nm at level 5. The power steering hands on flag always counts as a takeover; panda steering limits do not change.
- **Stalk hold for Experimental Mode** (default 1.23 s): with openpilot longitudinal, a long stalk pull while engaged,
  or a long push while disengaged, switches between Chill and Experimental once.
- **Blind spot display** (AP1 Model S and Model X): Blind Spot Lane Fill and Blind Spot Border, both on by default.
- **Driver Camera in Reverse** (default On on a fresh install).
- **Experimental Mode on a fresh install:** the warning counts as accepted and driving starts in Chill. Updating changes
  nothing. Experimental Mode is still alpha.
- **Longitudinal profiles from 0.9.7** on AP1 and Pre-AP: applied once at start up without overwriting anything you
  changed. Turning Longitudinal Tuning off returns to the stock limits.
- **Camera View** (default Auto), **Confidence ball** (default On), **Sidebar** temperature, Power, GPU and MODELD
  readouts.

## Testing status

Read this before you drive.
- **AP1 Model S:** the most tested car. The maintainer drives it on this build line and reports the latest build working
  well.
- **AP1 Model X:** drive tested on recent builds with drive logs, with openpilot steering and with openpilot
  longitudinal. Some Model X comfort and stop values are still provisional.
- **Pre-AP Model S:** drive tested on several Pre-AP cars with drive logs, with and without the Comma Pedal. The Bosch
  radar retrofit is drive tested on Pre-AP cars that have it; final confirmation is pending.
- **comma 4:** confirmed working on the Autopilot 1 Model S. Autopilot 1 Model X, Pre-Autopilot Model S, and Autopilot 2 / 2.5 Model S and Model X are untested on the comma 4.
- Each build is checked with the openpilot and opendbc test suites, including the panda safety tests, before
  release.

## Privacy

BogPilot does not register with comma servers and does not upload driving data to comma by default.

## Credits

- comma.ai openpilot (MIT).
- FrogPilot by FrogAi (James) and contributors (MIT); BogPilot forks FrogPilot's work.
- NotAutopilot (NAP, MIT): the Pre-AP pedal longitudinal controller (VirtualDAS, pedal feedback and authority, the
  feedforward table), the radar donor VIN and the Pre-AP Bosch radar gateway are derived from NAP, some files copied with
  small changes and others adapted. NAP is also the reference for Pre-AP engagement and panda safety.
- Tinkla / BogGyver openpilot (MIT): CAN definitions, Model X fingerprints and rate tables, a few CAN helpers adapted
  in form, and the reference for the AP1 cluster, pedal calibration and radar behavior.
- BogPilot 0.9.7 (`bogpilot-tesla-0.9.7`): Pre-AP CAN definitions and the first Pre-AP port.
- mapd map data by pfeiferj (MIT).
- Beta tester **IRIT-able** (GitHub, fork `github.com/IRIT-able/bogpilot-openpilot`) contributed Pre-AP fixes.
  On Nov 5 2026 they fixed the Comma Pedal sensor bit layout (GAS_SENSOR state and counter nibbles), engaging only on a stalk pull, and re-arming on a new pull. BogPilot took those fixes in; the sensor layout and the panda re-arm on a new pull are still in this code, while the engagement logic has since been rewritten.
  On Nov 17 2026 they contributed five more Pre-AP fixes, which BogPilot merged with only small wording changes: the first pull engages without "Press Set to Engage", the Steering only banner times out, the radar status shows which fault bits are set, the Donor VIN entry row, and a fix for a stall on the first engage.
  Their drive testing and drive logs also guided other Pre-AP fixes. Thank you.
- Thanks to all the Model X and Pre-AP drivers who tested builds and shared their drive logs.

Lineage: BogPilot is forked from FrogPilot's work (FrogAi and contributors, MIT), which is itself a fork of openpilot (MIT,
Comma.ai, Inc.), and adds legacy Tesla support. Thank you to the FrogPilot team for their brilliant work. Which legacy
Tesla files come from NAP or Tinkla / BogGyver, and how, is listed in `docs/bogpilot_c3x_provenance.md`. BogPilot is not
a comma product and does not use the openpilot trademark as a product name for modified safety builds.

<details>
<summary>MIT Licensed</summary>

openpilot is released under the MIT license. Some parts of the software are released under other licenses as specified.

Any user of this software shall indemnify and hold harmless Comma.ai, Inc. and its directors, officers, employees, agents, stockholders, affiliates, subcontractors and customers from and against all allegations, claims, actions, suits, demands, damages, liabilities, obligations, losses, settlements, judgments, costs and expenses (including without limitation attorneys’ fees and costs) which arise out of, relate to or result from any use of this software by user.

**THIS IS ALPHA QUALITY SOFTWARE FOR RESEARCH PURPOSES ONLY. THIS IS NOT A PRODUCT.
YOU ARE RESPONSIBLE FOR COMPLYING WITH LOCAL LAWS AND REGULATIONS.
NO WARRANTY EXPRESSED OR IMPLIED.**
</details>
