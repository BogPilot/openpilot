<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/bogpilot_logo_white.png">
  <img src="docs/media/bogpilot_logo_dark.png" alt="BogPilot" width="200">
</picture>

# BogPilot for legacy Tesla Model S and Model X

openpilot 0.11.2 for Autopilot 1 Model S, Autopilot 1 Model X, Pre-Autopilot Model S and Autopilot 2 / 2.5 Model S and Model X (beta), on the comma 3X, and confirmed working on the comma 4 with the Autopilot 1 Model S.

</div>

BogPilot is an independent community fork of openpilot 0.11.2 for legacy Tesla Model S and Model X, combining openpilot
with elements from FrogPilot, Tinkla, NotAutopilot (NAP), and Jetlink. It is alpha-quality research software—not a
product, with no warranty, and not affiliated with comma or Tesla. You are always responsible for driving: keep your
hands on the wheel and your eyes on the road, and be ready to take over at any time.

> [!IMPORTANT]
> **`bogpilot-tesla-connect` is supported and tested on the comma 3X on AGNOS 19.9.**
> A comma 3X, Konik A1M, or comma 4 that is on AGNOS 20.8 is downgraded to AGNOS 19.9 automatically during installation, so AGNOS 19.9 does not need to be installed first.
> It is also confirmed working on the comma 4 with the Autopilot 1 Model S.
> Install URL: `installer.bogpilot.app/connect` or `installer.bogpilot.app/bogpilot-tesla-connect`
>
> **comma 4:** confirmed working on the Autopilot 1 Model S. Autopilot 1 Model X and
> Pre-Autopilot Model S are untested on the comma 4.
>
> Installing on a comma 4, including the AGNOS 19.9 update on a new device: [docs/comma4_install.md](docs/comma4_install.md)
>
> **comma 3:** do not install `bogpilot-tesla`. comma does not officially support AGNOS 19.9 on comma 3 hardware.
> For comma 3 drivers, we now recommend `bogpilot-tesla-c3` (openpilot 0.11.2):
> `installer.bogpilot.app/c3`

> [!WARNING]
> **Autopilot 1 Model X and Pre-Autopilot Model S are untested on the comma 4.**
> If you try either, expect problems and report them in GitHub Issues.
> The comma 4 is confirmed working on the Autopilot 1 Model S. The comma 3X remains
> the supported device for every car in the table below.

| comma 3X | comma 4 |
|---|---|
| [![BogPilot on the comma 3X at night: a car passes on the right at over 100 mph (replay, signs and plates blurred).](docs/media/bogpilot_ui_replay_poster_c3x_pass.png)](docs/media/bogpilot_ui_demo_comma3x_regen_bar_github.mp4) | [![BogPilot on the comma 4 in daytime traffic, following a lead car (replay, signs and plates blurred).](docs/media/bogpilot_ui_replay_poster_c4_pass.png)](docs/media/bogpilot_ui_demo_comma4_regen_bar_github.mp4) |
| At night, a car passes on the right at over 100 mph. | Daytime traffic, following a lead car. |

*BogPilot on a legacy Model S, shown on the comma 3X and the comma 4 screens, with the new regen bar in the pedal gauge
(replay, signs and plates blurred). Click a picture for the video.*

## Supported cars

| Car | Platform | Steering | Speed control | Road testing so far |
|---|---|---|---|---|
| Model S, Autopilot 1 (2014 to 2016) | `TESLA_AP1_MODELS` | yes | openpilot longitudinal, including engage from a stop; or the car's own cruise (stock TACC) with Disable openpilot Longitudinal Control | Drive tested by the maintainer on this build line, the most tested car, and confirmed working on the comma 4 |
| Model X, Autopilot 1 (2016) | `TESLA_AP1_MODELX` | yes | openpilot longitudinal is on by default, including engage from a stop; stock TACC is still available with Disable openpilot Longitudinal Control | Drive tested on recent builds, with drive logs, with openpilot steering and with openpilot longitudinal |
| Model S, Pre-Autopilot (2012 to 2014) | `TESLA_PREAP_MODELS` | yes | only with a Comma Pedal. Without a pedal, a pull engages steering only and a double pull arms the car's own cruise | Drive tested on several Pre-AP cars, with drive logs, with and without the Comma Pedal and with the Bosch radar retrofit |
| Model S and Model X, Autopilot 2 / 2.5 (2016.5 to 2019) | `TESLA_AP2_MODELS`, `TESLA_AP2_MODELX` | yes | openpilot longitudinal only with a second panda on the powertrain bus; otherwise the car's own cruise (stock TACC) | **Beta.** Detected automatically at startup. Steering works with a single panda. With only one panda, an AP2 Model X is detected as an AP1 Model X, which uses the same steering. Confirmed on a real AP2 car with openpilot longitudinal and Experimental Mode; still in beta across AP2 / AP2.5 trims. Works with both AP2 harness types: Tinkla's AP2 harness and xnor's HW2 Dual CAN Harness Box. If you have an AP2 Model S or X and want to help, you can submit logs at [debug.bogpilot.app](https://debug.bogpilot.app). |

**Devices.** The comma 3X is supported on every car in the table. The comma 4 is confirmed working on the Autopilot 1 Model S. Autopilot 1 Model X and Pre-Autopilot Model S are untested on the comma 4.

**How the car is found.** AP1 cars have no firmware version rows, so they are recognised by their chassis CAN signature,
and a Model X is told apart from a Model S by its own CAN frames. A Pre-AP Model S is detected from a Comma Pedal with no
Mobileye on the camera bus. A Pre-AP Model S without a pedal is detected from the same chassis signature, no Autopilot
frames, and the gateway car configuration. BogPilot looks for the car at startup in this order: AP1, then Pre-AP, then AP2 / AP2.5. An AP2 / AP2.5 car is
detected from its own CAN frames, or, for an AP2 Model X, from the second panda's powertrain traffic. A car it detects
always wins. Car Selection is used only when no car is detected.

**Starting steering values.** paramsd starts from a steer ratio of 14.0 on the AP1 and Pre-AP Model S, 16.8 on the AP1
Model X, and 15.0 on the AP2 / AP2.5 Model S and Model X, then learns each car's own value. A learned value you already have is kept. The panda steering limits do not
depend on these numbers.

### Optional hardware
- **Comma Pedal (Pre-AP):** needed for openpilot speed control on a Pre-AP car. It must be calibrated while parked
  (Vehicle Settings). A wired but uncalibrated pedal gives steering only. openpilot cancels the car's own cruise only
  when it is really on, so engaging never sends an extra stalk message that could give a single wipe with the wipers in
  Auto.
- **Bosch radar retrofit (Pre-AP):** radar gateway in the panda, donor type and donor VIN settings, Flip Radar, Radar
  Offset, Test Radar and Calibrate Radar. Off by default. Drive tested on Pre-AP cars with the retrofit; final
  confirmation is pending.
- **Retrofitted AP1 stalk (Pre-AP):** detected automatically after you hold two different follow distances for about
  2.5 s each.
- **Air suspension (AP1 Model S and Model X):** Auto Height, see below.
- **Tinkla Buddy instrument cluster (Pre-AP Model S with an MCU1 screen and a Tinkla Buddy, optional, off by
  default):** turn on **Pre-AP: Tinkla Buddy Instrument Cluster** in BogPilot > Vehicle Settings (shown only on
  Pre-AP). BogPilot then sends the Autopilot display messages (driving state, set speed, speed limit, lane path and
  lead cars) on the chassis bus, so the Tinkla Buddy can show them on the instrument cluster. Display only: it never
  steers, accelerates or brakes. The internal panda only lets these messages through while the setting is on, so the
  panda updates itself once on the next start. Takes effect the next time the car starts.

## What's new

This list covers the work since the last update of this branch, newest first. Full notes are in `RELEASES.md`, and
every change from the references is listed in `docs/tesla/DIVERGENCES.md`.

### Latest build
- **Map data waits for a good GPS fix (Curve Speed Control and Map Data, mapd v2).** Map curve speeds and map speed
  limits are ignored until GPS has a valid, accurate fix (within 30 m), so a cold GPS start or a temporary loss of fix
  no longer causes false slowdowns.
- **Jetlink "Communication Issue Between Processes" fixed (comma 3X and comma 4).** With Jetlink on, repeated
  disengages about a minute into a drive are fixed: the updater and Jetlink no longer open extra car state
  subscriptions that overflowed the reader limit.
- **Automatic Lane Changes defaults (still off by default).** On a new install, or when these have never been set,
  Minimum Lane Change Speed now starts at 35 mph (was 20 mph) and Lane Change Delay at 1.5 seconds (was 1.0 second).
  Values you already set are kept.
- **Vehicle Info blind spot row.** BogPilot > Vehicle Settings > Vehicle Info has a new read-only Blind Spot
  Monitoring row that shows Yes, No or Unavailable for the car.
- **Tinkla Buddy instrument cluster (Pre-AP Model S with an MCU1 screen and a Tinkla Buddy, optional, off by
  default).** Turn on **Pre-AP: Tinkla Buddy Instrument Cluster** in BogPilot > Vehicle Settings (shown only on
  Pre-AP). BogPilot then sends the Autopilot display messages (driving state, set speed, speed limit, lane path and
  lead cars) on the chassis bus, so the Tinkla Buddy can show them on the instrument cluster. Display only: it never
  steers, accelerates or brakes. The internal panda only lets these messages through while the setting is on, so the
  panda updates itself once on the next start. Takes effect the next time the car starts.
- **Autopilot 2 / 2.5 Model S and Model X (beta).** Openpilot longitudinal now works when a second panda is connected
  to the powertrain bus. The second panda can be a black panda (older USB panda) or an external comma panda. If the
  second panda cannot be used, an alert says so and the car keeps its own cruise control; steering is unchanged. An
  AP2 / AP2.5 Model S is also recognized as AP2 when the AP2-only frames arrive only from the Autopilot computer side.
- **Better lead car detection from the radar and the comma camera together (Tesla AP1 with openpilot longitudinal, and
  Pre-AP Model S with the Bosch radar retrofit and Comma Pedal).** The radar and the comma camera's view of the car
  ahead are combined more carefully, so a real car ahead is found sooner and held more steadily, and objects that are
  not a car are less often taken for one.
- **Smarter cruise stalk taps (Tesla AP1 and Pre-AP).** The tap logic was reworked: the first tap moves the set from
  your current speed, later taps step as expected, and taps keep working while you press the accelerator.
- **Jetlink on every branch (comma 3X and comma 4).** Jetlink is now an option on all BogPilot Tesla branches. It uses
  the Tesla's own GPS from the car's CAN bus as the primary position source, for a faster lock and better accuracy,
  and to avoid the known comma 3X GPS interference when Jetlink uses its second USB-C port.
- **Faster steering turn-in (AP1 Model S, AP1 Model X and Pre-AP).** Between about 5 and 65 mph the wheel now turns in
  to a corner faster, for example 44 deg/s at 34 mph and 28 deg/s at 45 mph (both were 15 deg/s), so openpilot follows
  corners it can take comfortably and asks you to take over less often. It stays inside the stock lateral jerk limit
  and the panda's limits. At highway speed the wheel returns toward center more gently (about 20 deg/s at 55 mph
  instead of 40).
- **Steering comes back sooner after you touch the wheel (AP1 and Pre-AP).** After a pause from your hands on the
  wheel, steering resumes once the hands-on level drops to 1 with low torque for 0.3 s, which helps in corners. Each
  steering session starts from the measured wheel angle, so the first command after a pause is no longer refused.
- **First engage no longer dropped (AP1 Model S and Model X).** A stalk pull at the start of a drive is no longer
  cancelled by a brief blip; a real refusal still cancels a fraction of a second later.
- **Cruise stalk taps (AP1 Model S and Model X with openpilot longitudinal, Pre-AP with the Comma Pedal).** The first
  tap while moving, light or deep, leaves the Speed Limit Controller. While moving, the first tap up steps up from
  your cruise target speed (the set speed you had): 1 more with a light tap, or 5 more with a deep tap, and never
  lower than your current speed plus the same step. The first tap down sets your current speed: 1 less with a light
  tap, or the previous multiple of 5 with a deep tap. Later taps step normally: a light tap changes the set by 1 (hold
  it to keep stepping), a deep tap goes to the next or previous 5, and up taps keep stepping from a set you already
  raised. If Curve Speed Control or a lead car has slowed you below the set, a later down tap sets your current speed
  instead. The tapped set holds through lower limits and school zones until you
  pull the stalk. A tap with the gas pressed keeps that speed; pressing the gas alone does not. Only a forced stop, or
  openpilot slowing because you did not respond to driver monitoring, can still bring you below it.
  On the Model X these taps use the Model S stalk signals, which are not yet confirmed on a real Model X drive log, so Model X taps are provisional.
- **Radar backs up the camera on the lead car (AP1 Model S and Model X with openpilot longitudinal, and Pre-AP Model S
  with the Bosch radar retrofit and Comma Pedal).** A car ahead in your lane, moving at 9 mph or more, that the radar
  has followed steadily and that you are closing on is used as the lead when the camera misses it or has its distance
  wrong. It can only add braking, at most 1.5 m/s² until the camera confirms it, and while it closes fast inside about
  330 ft the cruise plan stops asking for acceleration. A far camera-only lead that a steady radar track confirms is no
  longer dropped. The optional radar-only close in-lane lead (off by default) now works when turned on.
- **Adaptive Accel Near Lead is on by default (AP1 Model S, AP1 Model X and Pre-AP Model S, on the comma 3X and the
  comma 4).** Close behind a slower car it eases the acceleration so the car does not surge toward it and then brake.
  This update turns it on once, even if you had it off; if you turn it off again, it stays off.
- **Smoother stops and set speed changes (AP1 and Pre-AP with openpilot longitudinal).** Stopped behind a car, the
  brake is no longer let go and re-applied while the car ahead's speed reading jitters, and the launch waits until the
  car ahead has been moving off for 0.75 s. A down tap or lower set speed that leaves you above the new set stops the
  acceleration at once; braking still ramps in smoothly. On AP1, no drive torque is carried into a braking plan.
- **Pre-AP with the Comma Pedal.** A pedal whose readings freeze for more than 1 s counts as not responding, and the
  panda checks every pedal frame, so a bad frame is never taken as a gas press. Engaging right after you let go of the
  accelerator no longer regens first: speed control picks up from your press. After the engage ramp, acceleration
  stays within your driving personality's limit. Curve Speed Control may use full regen, down to your Pedal Regen
  Limit, when a curve needs it, and the "Brake if needed" alert asks you to brake if regen is not enough. That alert
  has its own Regen Limit Volume row in the Alert Volume Controller (Pre-AP only).
- **Engage and disengage chimes play once (AP1 and Pre-AP).** When a stalk pull, stalk cancel, brake or accelerator
  press would play the same sound twice within 3 s, only the first plays. Disengages and faults openpilot starts
  itself always keep their sound. With the Alert Volume Controller on, Prompt and Warning alerts never play quieter
  than the automatic volume.
- **Map Curve Speed brakes for a bend on time (AP1 and Pre-AP).** When the map lowers the speed for a bend you are
  already approaching, the car keeps counting down to that bend instead of treating it as a new one further away, so
  curve braking starts about 1 s sooner.
- **No more repeating 'cruise control unavailable' popup (AP1 Model S and Model X).** In rain or with a dirty
  windshield, the car's popup and beeps no longer come back every second while openpilot drives.
- **Forced stops** show a countdown ("Stopping in 150 ft"), then "Holding at a forced stop" until you press the gas or
  Resume. **Green Light and Lead Departed** now work at most stops.
- **comma 4:** the driver camera shows in reverse, as on the comma 3X; the speed pill shows the orange curve speed
  slot; Custom Log Upload Stats (off by default) can show on the home screen; the steering arc no longer grows tall at
  large angles; and the personality and screen recorder buttons have bigger tap areas. The installer no longer stops
  at 10% on a new or freshly flashed comma 4.
- **comma 3X sidebar:** the MODELD box is removed. The CPU box taps through CPU and GPU, and the onroad middle box
  through Vehicle, CPU and GPU.
- **Driver steering arc (comma 3X and comma 4):** the color fade now runs from 120° to the 260° marker, so the yellow
  is spread out instead of flashing by.
- **Pre-AP Bosch radar retrofit:** Flip Radar and Radar Offset are kept in the settings backup with the other radar
  settings.
- **Installer and boot image:** a stalled download is retried, a failed install shows the reason and returns to setup,
  and the BogPilot boot image shows from the first boot.
- **Lighter on the device:** the car, radar, alert and screen processes do less work on the busy cores, settings and
  learned values are written to storage less often, and a comma with no SIM no longer retries the modem every 1.6 s.
  Nothing changes in how the car drives.
- **New panda firmware** (updates itself once on the first start after updating): the unrestricted debug mode is
  removed.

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
  BogPilot uses mapd v2 for more accurate curve data, and mapd v2 and Map Curve Speed are on by default. When mapd briefly
  stops reporting a curve (for example when it switches to the next road segment), the curve is kept for up to 3 s, so the
  car no longer speeds up into a curve and then brakes late.
- **Auto Height (AP1 air suspension, off by default):** asks for your Park height when you shift into Park and your Drive
  height when you shift from Park into Drive. The panda allows it only while stopped, never while moving or engaged.
- **Drive Summary** after each drive on the comma 3X home screen: percent of the drive with openpilot steering, distance,
  drive time and percent in Experimental Mode.
- **Map downloads on the device:** pick countries or U.S. states under Navigation > Maps. Download the maps for your
  region before you drive for the most accurate Curve Speed Control responses. A download started while driving is limited
  to 5 Mbit/s, runs at the lowest priority and stays away from the driving processes. Automatic map updates wait until the
  car is off.
- **Driving Model page:** extra models, including comma.ai's Cheddar, can be downloaded while the car is off or in Park. Each is
  checked before use and falls back to the stock model, which stays the default. Cheddar has not yet been driven.
- **Increase Curve Target Speed** (Gas / Brake, right below Map Curve Speed, at every tuning level): raises the curve
  speeds that come from the maps by 0 to 20 %. It ships at 10 %. It needs Curve Speed Control and Map Curve Speed.
  Only the curve speeds from the maps are raised; the camera curve slowdown, braking for cars ahead and stopping are
  not changed. A faster curve speed means more sideways force: 10 % faster is about 21 % more, and 20 % about 44 % more
  (about 0.24 g and 0.29 g with the 0.20 g Curve Speed Lateral Cap). The curve braking limits stay the same.
- **Tesla Tuning page** (Advanced tuning level): acceleration ramp, comfort regen, stop shaper, curve braking and Pre-AP
  pedal limits, each starting at the car's current value.
- **Trim detection** on AP1 and Pre-AP: single or dual motor and Performance are read from the car. Display and comfort
  braking only.
- AP1 Model S and Model X openpilot longitudinal uses a 0.35 s actuator delay; Pre-AP stays at 0.4 s.
- Most settings can be changed while driving, as in FrogPilot 0.9.7. Settings the car reads only at start ask for a reboot;
  resets, downloads and pedal calibration still need Park or the car off. A setting saved in the background while
  another save is waiting is always written, never dropped.
- **Software updates:** update checks and downloads work with the car off, and while the car is on in Park. While
  driving, the comma 3X says "Updates are only downloaded while the car is off or in park." and the comma 4 reads
  "available in Park". Installing an update still needs the car off.
- On AP1 Model S and Model X with openpilot longitudinal and on Pre-AP with the pedal, while moving, the first tap up
  on the cruise stalk steps up from your cruise target speed (+1 light, +5 deep), and the first tap down sets your
  current speed; later taps step by 1 (light) or to the next 5 (deep). The tapped speed holds
  through speed limit changes until a stalk pull hands the speed back to the Speed Limit Controller. A tapped speed is
  a ceiling: openpilot does not go above it, only your accelerator can.
- **Stalk follow distance ring** (AP1 Model S, and Model X with openpilot longitudinal): turning it while engaged no
  longer raises a Communication Issue alert. The driving personality on screen follows the ring at once and is saved
  once, 0.3 s after the ring stops.
- AP1 steering recovers from temporary power steering faults (code 4 at any speed above about 0.7 mph, and a latched
  code 7) without a power cycle.
- New panda firmware (updates itself on the first start after updating): steering commands are limited to a safe
  cornering force on AP1 and Pre-AP and to ±360° of wheel angle, plus the Auto Height ride height rules above. Pre-AP
  steering requests stay within 20° of where the wheel is.
- **Storage and logs:** learned values and counters save on the same 10 to 60 s cadence as stock openpilot (curve
  speed learning, Tesla trim refinements, drive stats and speed limit memory). Curve speed data is capped at 5,000
  entries, dropping the least recently seen first. The Pre-AP pedal status row reads the car's own message instead of
  writing heartbeat files, the stalk Experimental Mode switch and Auto Height settings save without holding up the car
  or the screen, and driving logs stay lined up with the video when a new segment starts.

## Install

Requirements: a comma 3X, a Konik A1M, or a comma 4, and a harness for your car. BogPilot runs on AGNOS 19.9, and a comma 3X, Konik A1M, or comma 4 that is on AGNOS 20.8 is downgraded to AGNOS 19.9 automatically during installation, so you do not need to install AGNOS 19.9 first. The comma 4 is confirmed working on the Autopilot 1 Model S; Autopilot 1 Model X and Pre-Autopilot Model S are untested on the comma 4.

1. On the setup screen, choose custom software and enter:
   `installer.bogpilot.app/connect` or `installer.bogpilot.app/bogpilot-tesla-connect`

   Testing branch: `installer.bogpilot.app/bogpilot-tesla-alpha` (alpha, new fixes land here first).
2. After install, check that Settings > Software shows branch `bogpilot-tesla-connect`.
3. Connect the harness and start the car. Vehicle settings appear once the car is detected.

The 0.9.7 / AGNOS 10.1 line stays on branch `bogpilot-tesla-0.9.7`. It has no shared history with this tree. Do not install
it on a comma 3X that is already on AGNOS 19.9.

## Jetlink (experimental, off by default)

Jetlink is off by default. On BogPilot it works on both the comma 4 and the comma 3X: BogPilot takes its GPS from the
Tesla's own bus, so a computer or phone on the comma's USB-C port does not cost you GPS. The BogPilot additions for
Jetlink (the Jetlink Model page, the comma download, the early warp) are new. Report problems in GitHub Issues.

### What Jetlink is

openpilot normally drives on the small driving model that runs on the comma itself. With Jetlink, a computer plugged
into the comma's USB-C port runs openpilot's larger driving model on every camera frame and sends the plan back to the
comma. The computer can be a Jetson, an Apple silicon Mac, a Linux PC with an NVIDIA GPU, or an iPhone or Android phone
running the Jetlink app. The computer side and its setup guides are in the Jetlink project
([github.com/zoompilot/jetlink](https://github.com/zoompilot/jetlink)).

How it behaves on the road:
- The big model takes over only while openpilot is not engaged. The comma tells you when it is ready, and a short
  moment where you cannot engage follows turning Jetlink on.
- If the link drops or lags while engaged, the comma says **TAKE CONTROL**, stays engaged and carries on with the small
  model.
- The comma must be powered by the car (the harness or its own power port), never by the computer. While Jetlink is on
  it holds the USB port, so ADB over USB is not available.
- With Jetlink set to Off, no Jetlink process runs and the car drives exactly as it does without Jetlink.

### Get Jetlink for your computer or phone

The computer and phone side comes from the Jetlink project, not from BogPilot. Get it from the Jetlink site,
[zoompilot.ai/jetlink](https://zoompilot.ai/jetlink/), which has a setup guide for each one. Those guides give the
settings of the zoompilot fork; on BogPilot, use the Jetlink row in Developer settings (see
[Turning Jetlink on](#turning-jetlink-on) below).

| Computer or phone | Download and guide | What it needs (from the Jetlink site) | BogPilot Jetlink mode |
|---|---|---|---|
| Mac | [Mac app (DMG) on Releases](https://github.com/zoompilot/jetlink/releases/latest) · [Mac guide](https://zoompilot.ai/wiki/jetlink/macos-app/) | Apple silicon, macOS 15 or later. 16 GB memory recommended | USB computer or Android |
| Linux PC | [Linux PC guide](https://zoompilot.ai/wiki/jetlink/linux-pc/) (terminal installer below) | NVIDIA GeForce RTX 20 series or newer GPU with driver 580 or newer. Ubuntu 22.04 or 24.04 | USB computer or Android |
| Jetson | [Jetson guide](https://zoompilot.ai/wiki/jetlink/jetson/) (terminal installer below) | Jetson Orin Nano Super Developer Kit (8 GB), a 64 GB or larger microSD card or NVMe SSD, JetPack 7.2.1, and a 12 V power supply | USB computer or Android |
| iPhone or iPad (experimental) | [Jetlink beta on TestFlight](https://testflight.apple.com/join/DAsYk5sP) · [iPhone and iPad guide](https://zoompilot.ai/wiki/jetlink/iphone-app/) | A USB-C iPhone or iPad with USB 3 (see below), iOS or iPadOS 26.1 or later | iPhone |
| Android phone (experimental) | [Android APK on Releases](https://github.com/zoompilot/jetlink/releases/latest) · [Android guide](https://zoompilot.ai/wiki/jetlink/android-app/) | Snapdragon 8 Gen 2 or newer with USB 3, Android 12 or later, and a USB 3 hub with USB-C power pass-through | USB computer or Android |

Linux PC and Jetson installer, run in a terminal on that computer:

```
curl -fsSL https://raw.githubusercontent.com/zoompilot/jetlink/main/install.sh | bash
```

**Every setup needs** a USB 3 data cable (USB-C to USB-C for a Mac, iPhone or iPad; USB-A to USB-C for a Linux PC or
Jetson; charge-only cables do not work) and separate power for the comma and the computer or phone.

**Minimum GPU.** The only GPU minimum Jetlink lists is for a Linux PC: an NVIDIA GeForce RTX 20 series or newer, with
driver 580 or newer. A Mac needs Apple silicon; the Jetson is the Orin Nano Super (8 GB). For a phone, Jetlink lists the
phone and chip instead of a GPU, says a compatible phone may still be too slow, and asks you to run the app's
Benchmark before you drive.

**Which USB-C phones work.** Every link in the chain (phone, cable and any hub) must be USB 3.
- **iPhone:** iPhone 15 Pro and later Pro models, on iOS 26.1 or later. Other USB-C iPhones and the cable in the iPhone
  box are USB 2.
- **iPad:** iPad Pro, iPad Air and iPad mini with USB-C, on iPadOS 26.1 or later. iPad (10th generation) and iPad
  (A16) are USB 2.
- **Android:** a phone with a Snapdragon 8 Gen 2 or newer, USB 3 and Android 12 or later, connected through a powered
  USB 3 hub. Jetlink does not list Android models and says phone performance is not established yet.
- On an iPhone or iPad, keep the Jetlink app on screen and the phone unlocked; switching apps or locking the phone drops
  the link. The comma does not charge the phone, so use a powered USB 3 hub to keep it charging.

### Supported hardware

Jetlink works on both the **comma 4** and the **comma 3X**. BogPilot uses the car's GPS from the Tesla bus, so
plugging Jetlink into the comma 3X's USB-C port does not cost you GPS. On a comma 3X, a shielded USB-C cable with
ferrite cores on it is a good choice.

**Konik A1M:** plug Jetlink into the USB port below the screen, under the removable 3D-printed cover. Do not use the
side USB port: it is tied to the main copper contacts on top of the slide mount (or shares their USB bus) and causes
major errors.

BogPilot runs on AGNOS 19.9 on both devices, and a comma 3X, Konik A1M, or comma 4 that is on AGNOS 20.8 is downgraded to AGNOS 19.9 automatically during installation. The cars are the ones in [Supported cars](#supported-cars) above;
on the comma 4, BogPilot is confirmed working on the Autopilot 1 Model S.

### Turning Jetlink on

With the car off and the computer or phone plugged into the comma's USB-C port, open Settings >
Developer > **Jetlink** and pick the mode that matches what is plugged in. On the comma 3X, step with - and +; on the
comma 4, tap the card to go to the next mode.
- **Off:** the default.
- **USB computer or Android:** a Jetson, an Apple silicon Mac, a Linux PC with an NVIDIA GPU, or an Android phone.
- **iPhone:** an iPhone or iPad. An iPhone app cannot use a raw USB link, so in this mode the comma puts a small
  network link on the cable for the phone to reach. **iPhone users: pick iPhone.** The USB mode never links with an
  iPhone.
- **Wi-Fi:** an iPhone over its Personal Hotspot, for testing. It is set over SSH, so the picker never sets it. If it
  was set that way, the row shows Wi-Fi, and stepping off it is fine.

A change made with the car on is saved at once and takes effect after the car restarts; turning Jetlink on or off is refused while
openpilot is engaged. Anything other than Off counts as on for the status line and the JETLINK
MODEL page below.

### Jetlink icon on the driving screen

While Jetlink is on, a jet in a round button on the driving screen shows how far Jetlink has got. On the comma 3X it
sits beside the driver monitor icon; on the comma 4 it is a small button above the no-GPS spot. It is hidden while
Jetlink is Off, and it is display only.

<p align="center">
  <img src="docs/media/jetlink_icon_states.png" alt="Jetlink icon states: slate grey jet, waiting for a link; white jet, linked and getting the big model ready; light blue jet, big model ready (Chill); green jet in a green ring, big model driving (Chill); orange-yellow jet, big model ready (Experimental); purple jet in a purple ring, big model driving (Experimental)." width="800">
</p>

| Icon | Color | Ring | Meaning |
|---|---|---|---|
| Slate grey jet | `#647280` | no | Jetlink is on, but no computer or phone is linked yet, or the link was lost. The small model drives. |
| White jet | `#FFFFFF` | no | The computer or phone is linked and is getting the big model ready. The small model drives. |
| Light blue jet (Chill) | `#5ACDFF` | no | The big model is ready and openpilot is not engaged. Engage to drive on it. |
| Green jet (Chill) | `#50EB1E` | green | openpilot is engaged and the big model is driving. |
| Orange-yellow jet (Experimental) | `#FFA000` | no | The big model is ready in Experimental Mode and openpilot is not engaged. Engage to drive on it. |
| Purple jet (Experimental) | `#9664FF` | purple | openpilot is engaged in Experimental Mode and the big model is driving. |

A ring means the big model is driving. With no ring, the small model on the comma drives.

### The Jetlink Model page and the status line

- **Status line (comma 3X and comma 4):** under the Jetlink row in Developer settings, a read-only line reads
  `Big model: <name>, <state>`. It shows only while Jetlink is not Off.
- **JETLINK MODEL page:** BogPilot > Driving Controls > **JETLINK MODEL**, shown only while Jetlink is not Off. The comma 4
  has the same page.
  - **Now:** the same text as the status line.
  - **Big model:** steps through Jetlink's models with - and +, Default first. Default runs the model picked on the
    computer, or else Jetlink's own default. A change is confirmed first, can be made with the car on too (it is used after the car restarts), and is
    used from the next time the computer loads a model.
  - **Model list:** REFRESH fetches Jetlink's model list from the internet. It is fetched only when you tap it; the page
    never checks on its own.
  - **Comma download:** see below.

### Model download on the comma

When the computer is offline and does not have the picked model, the comma can download it on its own connection and
hand it to the computer over USB.
- **Any time, on any network.** It runs while the car is parked or driving, over Wi-Fi or mobile data. Models are about
  0.8 to 1.8 GB, so use Wi-Fi if your plan is limited. It downloads in pieces over several connections and carries on
  after a dropped connection.
- **Needs room.** A download is refused when the comma does not have enough free space for the model.
- **Cancel and resume.** CANCEL stops the download and holds it, and the button changes to RESUME. RESUME carries on
  from where it stopped instead of starting over. A held download stays held after a restart until you tap RESUME.
- The download state shows on the Comma download row, the status line and the Now row.

### Early warp

Settings > Developer > **Jetlink early warp** is **on by default**. It starts preparing each camera
frame for the big model before the frame is complete, which shortens the delay on the link. It does something only
while Jetlink is on and the big model is driving, and then it costs some CPU and GPU time on the comma. With Jetlink off
it costs nothing. Turn it off to compare.

### Jetlink safety

The big model plans within the same limits as every other driving model. It never takes the car above your set speed or
above a tapped (latched) speed. Only your foot on the gas can take the car above them, and when you let off the car
settles back to the set speed. A test runs a big-model plan that asks for far more than the set speed
through the real longitudinal planner and checks that the car never passes it. Jetlink's setup on the comma never touches
the panda or its safety code.

### Network use with Jetlink on

When the link is set up, the comma fetches Jetlink's model list and the big model's files. The computer side downloads
models too. Nothing is sent about the car, the driver or your drives. With Jetlink set to Off, none of this happens.

## Features and defaults

A short list of BogPilot specific behaviour. Every setting has help text on the device.

- **comma 4: cruise chimes and the volume settings.** The comma 4 menu does not show the help text for these settings.
  - **Cruise Engage and Disengage Chimes** is an on/off switch, shown on AP1 and Pre-AP Teslas, and it is on by default. It decides whether openpilot plays its engage and disengage chime when cruise turns on or off. Turn it off if the car already chimes on its own, so the two sounds do not play together. When a stalk pull, stalk cancel, brake press or accelerator press would sound the same chime twice within 3 seconds (a double pull, or a brake press followed by the session ending), only the first one plays. A disengage that openpilot starts itself always keeps its sound.
  - **Engage Volume** and **Disengage Volume**, in the Alert Volume Controller, set how loud those same two sounds are. Each one can be Muted, a fixed percent, or Auto. They are separate, so engage and disengage can be set differently.
  - Those volume settings are used only when **Alert Volume Controller** is on. If the controller is off, every alert follows the automatic volume, which follows how loud the cabin is, and a saved Muted on Engage Volume or Disengage Volume is not applied.
  - If the controller is on and one of those volume rows is Muted, that sound stays silent even when Cruise Engage and Disengage Chimes is on.

- **Lead and adjacent lead speed boxes** (comma 3X and comma 4, with openpilot longitudinal): the driving screen draws
  a box on the car ahead with its speed. With Adjacent Lead Speed Boxes on (BogPilot > Appearance, default On), it
  also draws boxes with the speeds of cars the radar sees in the lanes beside you; those need a car with radar, such
  as the AP1 Model S and Model X. Hide Lead Marker (off by default) hides the boxes. Display only.
- **comma connect and log upload.** This branch includes comma connect (registration, QR pairing, uploads, the Connect
  link and the live cabin camera view with the car off). Uploads and the Connect link start only once the device is paired
  to a comma account and you allow uploads to that account on the device. It also includes an optional menu to upload sanitized rlogs from the device to BogPilot servers.
  See Privacy below.
- **Pedal gauge** (Pedals on Screen, default On): three bars for brake, regen and acceleration while openpilot
  longitudinal is active. The regen bar fills in a straight line up to the car's peak regen (42 kW on a single motor
  Model S; front plus rear motor on dual motor cars), and flashes light blue when openpilot asks for more regen than
  the motor can give. Display only.

  | Regen bar, comma 3X (12 s clip) | Regen bar, comma 4 |
  |---|---|
  | [![The regen bar on the comma 3X while openpilot slows for a lead car (replay, signs and plates blurred).](docs/media/bogpilot_ui_replay_poster_c3x_regen.png)](docs/media/bogpilot_ui_regen_clip_comma3x_github.mp4) | [![The regen bar on the comma 4 while openpilot slows in traffic (replay, signs and plates blurred).](docs/media/bogpilot_ui_replay_poster_c4_regen.png)](docs/media/bogpilot_ui_demo_comma4_regen_bar_github.mp4) |

- **Human-Like Acceleration** (BogPilot > Driving Controls > Gas / Brake > Longitudinal Tuning, default On on the AP1
  Model S, AP1 Model X and Pre-AP Model S with openpilot longitudinal): eases the throttle at low set speeds and as
  you near the set speed. Turn it off if you want acceleration closer to the stock profile. Braking is not affected.
- **Adaptive Accel Near Lead** (Gas / Brake > Longitudinal Tuning, default On on AP1 and Pre-AP): eases acceleration
  close behind a slower car. Braking and following distance are unchanged.
- **Override Sensitivity** (default 2): how hard you push the wheel to take over steering, 2.5 Nm at level 1 down to
  1.5 Nm at level 5. The power steering hands on flag always counts as a takeover; panda steering limits do not change.
- **Stalk hold for Experimental Mode** (default 1.23 s): with openpilot longitudinal, a long stalk pull while engaged,
  or a long push while disengaged, switches between Chill and Experimental once.
- **Blind spot display** (AP1 Model S and Model X): Blind Spot Lane Fill and Blind Spot Border, both on by default.
- **Driver Camera in Reverse** (default On on a fresh install).
- **Experimental Mode on a fresh install:** the warning counts as accepted and driving starts in Chill. Updating changes
  nothing. Experimental Mode is still alpha.
- **Driving in Experimental Mode:** it often drives slower than you would on open roads, but it handles most stop
  signs and red lights well and keeps to safer speeds in neighborhoods.
- **Longitudinal profiles from 0.9.7** on AP1 and Pre-AP: applied once at start up without overwriting anything you
  changed. Turning Longitudinal Tuning off returns to the stock limits.
- **Camera View** (default Auto), **Confidence ball** (default On), **Sidebar** temperature, Power and GPU
  readouts.

## Testing status

Read this before you drive.
- **AP1 Model S:** the most tested car. The maintainer drives it on this build line and reports the latest build working
  well.
- **AP1 Model X:** drive tested on recent builds with drive logs, with openpilot steering and with openpilot
  longitudinal. Some Model X comfort and stop values are still provisional.
- **Pre-AP Model S:** drive tested on several Pre-AP cars with drive logs, with and without the Comma Pedal. The Bosch
  radar retrofit is drive tested on Pre-AP cars that have it; final confirmation is pending.
- **comma 4:** confirmed working on the Autopilot 1 Model S. Autopilot 1 Model X and Pre-Autopilot Model S are untested on the comma 4.
- Each build is checked with the openpilot and opendbc test suites, including the panda safety tests, before
  release.

## Privacy

This branch includes comma connect, as in stock openpilot 0.11.2, and an optional way to send logs to BogPilot. Nothing
goes to comma until the device is paired and you allow it on the device, and nothing goes to BogPilot unless you turn the
log upload on.

- **Registration.** The device registers with comma (api.commadotai.com) on its first boot, so that first boot needs
  internet.
- **Pairing.** Pair the device with a comma account from Pair Device in Device settings on the comma 3X, or pair to
  connect on the device page on the comma 4. The pairing QR code is made on the device, so you can pair before anything
  else is sent. Pairing is optional.
- **comma connect, only once paired and allowed.** Until the device is paired it sends no logs to comma and the comma
  connect link stays off. Once it is paired, the device names the comma account it is paired to and asks first (Allow
  uploads to this account, or Don't upload). A used device can still be paired to the person who had it before, so check the
  account. Pairing to a different account asks again, and you can change your answer in Device settings. Once you allow
  it (no restart needed) it works as stock openpilot does: the small qlog and qcamera files of
  each drive and the boot log upload to comma, raw logs and full video are sent only when you ask for them in comma
  connect, and the cabin camera can be streamed live from comma connect while the car is off.
- **NoLogging.** With NoLogging on, nothing is recorded, so there is nothing to upload.
- **Optional BogPilot log upload.** This branch also has a menu (Developer > BogPilot Log Upload) to upload sanitized
  rlogs and error logs, with personal data removed on the device, straight from the device to BogPilot servers
  (realdata.bogpilot.app). It is off by default and you choose what is sent. It sends only after you link the device
  with an invite code from the BogPilot team, and only with the car off and on Wi-Fi. It is separate from comma
  connect: it does not need pairing and does not follow comma's upload settings. Details:
  `docs/tesla/DIVERGENCES_log_upload.md`.

## Credits

- comma.ai openpilot (MIT).
- FrogPilot by FrogAi (James) and contributors (MIT). BogPilot began as a fork of FrogPilot on openpilot 0.9.7
  (`bogpilot-tesla-0.9.7`); on 0.11.2 it is built directly on stock openpilot 0.11.2 and adapts FrogPilot's features,
  architecture and toggle/param design, with credit.
- NotAutopilot (NAP, MIT): Pre-Autopilot support in BogPilot draws on NotAutopilot (NAP) for the Comma Pedal
  controller, Bosch radar gateway and donor VIN design, and Pre-AP engagement reference, alongside Tinkla's legacy Tesla
  work. BogPilot's Pre-AP implementation on openpilot 0.11.2 is maintained independently by BogPilot and drive-tested on
  several Pre-AP cars; NAP is not affiliated with or actively developing BogPilot. In detail: the Pre-AP pedal
  longitudinal controller (VirtualDAS, pedal feedback and authority, the feedforward table), the radar donor VIN and the
  Pre-AP Bosch radar gateway are derived from NAP, some files copied with small changes and others adapted. NAP is also
  the reference for panda safety.
- Tinkla / BogGyver openpilot (MIT): CAN definitions, Model X fingerprints and rate tables, a few CAN helpers adapted
  in form, and the reference for the AP1 cluster, pedal calibration and radar behavior.
- BogPilot 0.9.7 (`bogpilot-tesla-0.9.7`): Pre-AP CAN definitions and the first Pre-AP port.
- mapd map data by pfeiferj (MIT).
- Beta tester **IRIT-able** (GitHub, fork `github.com/IRIT-able/bogpilot-openpilot`) contributed Pre-AP fixes.
  On Nov 5 2026 they fixed the Comma Pedal sensor bit layout (GAS_SENSOR state and counter nibbles), engaging only on a stalk pull, and re-arming on a new pull. BogPilot took those fixes in; the sensor layout and the panda re-arm on a new pull are still in this code, while the engagement logic has since been rewritten.
  On Nov 17 2026 they contributed five more Pre-AP fixes, which BogPilot merged with only small wording changes: the first pull engages without "Press Set to Engage", the Steering only banner times out, the radar status shows which fault bits are set, the Donor VIN entry row, and a fix for a stall on the first engage.
  Their drive testing and drive logs also guided other Pre-AP fixes. Thank you.
- Thanks to all the Model X and Pre-AP drivers who tested builds and shared their drive logs.

Lineage: BogPilot started on openpilot 0.9.7 as a fork of FrogPilot (FrogAi and contributors, MIT), which is itself a
fork of openpilot (MIT, Comma.ai, Inc.). On 0.11.2, BogPilot is built directly on stock openpilot 0.11.2 and adapts
FrogPilot's features, architecture and toggle/param design, alongside work from Tinkla / BogGyver, NotAutopilot (NAP)
and Jetlink, and adds legacy Tesla support. FrogPilot-derived code keeps its MIT license and attribution. Thank you to
the FrogPilot team for their brilliant work. Which legacy Tesla files come from NAP or Tinkla / BogGyver, and how, is
listed in `docs/bogpilot_c3x_provenance.md`. BogPilot is not a comma product and does not use the openpilot trademark as
a product name for modified safety builds.

<details>
<summary>MIT Licensed</summary>

openpilot is released under the MIT license. Some parts of the software are released under other licenses as specified.

Any user of this software shall indemnify and hold harmless Comma.ai, Inc. and its directors, officers, employees, agents, stockholders, affiliates, subcontractors and customers from and against all allegations, claims, actions, suits, demands, damages, liabilities, obligations, losses, settlements, judgments, costs and expenses (including without limitation attorneys’ fees and costs) which arise out of, relate to or result from any use of this software by user.

**THIS IS ALPHA QUALITY SOFTWARE FOR RESEARCH PURPOSES ONLY. THIS IS NOT A PRODUCT.
YOU ARE RESPONSIBLE FOR COMPLYING WITH LOCAL LAWS AND REGULATIONS.
NO WARRANTY EXPRESSED OR IMPLIED.**
</details>
