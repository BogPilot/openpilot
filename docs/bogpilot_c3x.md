# BogPilot on comma 3X (AGNOS 19.9)

This is the comma 3X build of BogPilot, published as `bogpilot-tesla`. BogPilot is a
community fork, not a comma product. See the README's testing status for what has
been tested. You are responsible for local laws and for staying attentive behind the wheel.

This page is the install and onboarding guide for the **openpilot 0.11.2 /
AGNOS 19.9** BogPilot comma 3X line. `bogpilot-tesla` is the repository's default
branch and the supported release.

## Install the correct branch

| What you want | Branch | Device | AGNOS | openpilot base | Install URL |
|---|---|---|---|---|---|
| **BogPilot release (supported)** | **`bogpilot-tesla`** | comma 3X, comma 4 | **19.9** | **0.11.2** | `installer.bogpilot.app/bogpilot-tesla` |
| Testing branch, new fixes land here first | `bogpilot-tesla-alpha` | comma 3X, comma 4 | 19.9 | 0.11.2 | `installer.bogpilot.app/bogpilot-tesla-alpha` |
| comma connect features | `bogpilot-tesla-connect` | comma 3X, comma 4 | 19.9 | 0.11.2 | `installer.bogpilot.app/connect` or `installer.bogpilot.app/bogpilot-tesla-connect` |
| BogPilot 1.0 testing (very early alpha, almost no road time) | `bogpilot-1.0-testing` | comma 3X, comma 4 | 20.8 | 1.0 | `installer.bogpilot.app/bp1.0-test` |
| BogPilot for comma 3 (beta, with AP2 / AP2.5 and Tinkla Buddy) | `bogpilot-tesla-c3` | comma 3 | 18.4 userspace | 0.11.2 | `installer.bogpilot.app/bogpilot-tesla-c3` |
| Legacy comma 3 line (older 0.9.7, no longer receiving feature updates) | `bogpilot-tesla-0.9.7` | comma 3 | 10.1 | FrogPilot 0.9.7 | `installer.comma.ai/BogPilot/bogpilot-tesla-0.9.7` |

- Public tree: https://github.com/BogPilot/openpilot/tree/bogpilot-tesla
- Custom-software installer URL (comma setup / Software panel):

```text
installer.bogpilot.app/bogpilot-tesla
```

- Testing branch: `installer.bogpilot.app/bogpilot-tesla-alpha` (alpha, new fixes land here first).

### Wrong-branch warning

- **On a comma 3, do not install `bogpilot-tesla`.** comma does not officially support AGNOS 19.9 on comma 3
  hardware. For comma 3 drivers, we now recommend `bogpilot-tesla-c3` (openpilot 0.11.2):
  `installer.bogpilot.app/c3`.
- The older 0.9.7 / AGNOS 10.1 line on `bogpilot-tesla-0.9.7` has **no shared history** with this tree. Installing it
  on a comma 3X that is already on AGNOS 19.9 will not give you this feature set and reflashes the OS down to 10.1.

## Hardware assumptions

- Device: **comma 3X**
- OS: **AGNOS 19.9** (see `launch_env.sh`: `AGNOS_VERSION="19.9"`). A comma 3X or Konik A1M on AGNOS 20.8 is
  downgraded to AGNOS 19.9 automatically during installation, so AGNOS 19.9 does not need to be installed first
- Tesla **AP1 Model S** (`TESLA_AP1_MODELS`): drive tested, the most tested car (see the README's testing status)
- Tesla **AP1 Model X** (`TESLA_AP1_MODELX`): auto-detected from its Model X markers (strict marker auto-detect); Car Selection is only a fallback when no car is detected. Same defaults as the AP1 Model S: openpilot longitudinal on, including engage from a stop, with stock TACC through Disable openpilot Longitudinal Control. Drive tested on recent builds (see the README's testing status)
- Tesla **Pre-AP Model S** (`TESLA_PREAP_MODELS`): lateral through the Pre-AP safety flag, longitudinal only with a Comma Pedal; drive tested on several Pre-AP cars, with and without the Comma Pedal and with the Bosch radar retrofit
- Tesla **Model S / X AP2 / AP2.5** (`TESLA_AP2_MODELS`, `TESLA_AP2_MODELX`): beta, detected automatically at startup. AP2 / AP2.5 needs the second panda on the powertrain bus, using Tinkla's AP2 harness or xnor's HW2 Dual CAN Harness Box. If the second panda is missing at startup, an AP2 Model X can be detected as an AP1 Model X, which uses the same steering. If the second panda disconnects while driving, openpilot disengages. Confirmed on a real AP2 car with openpilot longitudinal and Experimental Mode; still in beta across AP2 / AP2.5 trims (see `docs/bogpilot_ap2_port_plan.md`)
- Signed TRES/H7 panda firmware in the tip is left byte-identical; do not flash
  alternate panda firmware from this guide

## Car detection (AP1)

AP1 has **empty `FW_VERSIONS`**. There is no ECU firmware table row that can
select Model S or Model X by itself. Detection therefore works like this:

1. **Preferred — live CAN** via `detect_ap1_candidate` (wired in
   `opendbc.car.car_helpers.get_car` when no other candidate matches):
   - **Model S AP1** when `match_ap1_chassis` is true and there is no Model X marker. This is the same rule as before:
     - **bus0 / chassis** must present all of: `0x45` (8), `0x118` (6), `0x370` (8), `0x20A` (8)
     - **bus2 / autopilot_chassis (stock Mobileye)** must present all of: `0x399` (8), `0x2B9` (8), `0x488` (4)
     - Chassis alone is not enough; Mobileye bus-2 must match too
   - **Model X AP1** only when that same chassis + Mobileye signature matches, at least one Model X-only marker is present, no Model S-only message is present, and every standard bus-0 frame matches Tinkla's Model X capture. An X-looking capture that is not a clean Model X (including an S/X conflict) is left undetected. Model S detection is unchanged when no X marker is present.
2. **Developer fixed fingerprint** — `get_car` honours the process environment
   variable `FINGERPRINT=TESLA_AP1_MODELS` or `FINGERPRINT=TESLA_AP1_MODELX` (standard openpilot fixed-fingerprint
   path). Use only when you intentionally bypass CAN selection (bench harness
   debugging, etc.)
3. **Car Selection (saved CarModel / ForceFingerprint)** — Vehicle Settings has a
   Car Selection page that saves `CarMake` / `CarModel` / `ForceFingerprint` for Auto, Tesla AP1 Model S, Tesla AP1 Model X, Tesla AP2 Model S, Tesla AP2 Model X, or Tesla Pre-AP Model S. `get_car`
   uses the saved model **only as a fallback when no car was positively detected**
   (CAN signature or env `FINGERPRINT` win). A saved choice can never override a
   detected different car. With no car attached and no saved choice, the result is
   still "no car / MOCK". Model X AP1 from this menu has the same defaults as a detected AP1 Model X.
   A saved (or `FINGERPRINT`) AP1 model on a car whose bus has the chassis messages but none of the Mobileye
   frames (0x399 / 0x2B9 / 0x488 on bus 2), such as a Pre-AP car, runs as dashcam only with the alert
   "AP1 selected but no Autopilot camera found / Choose Pre-AP or Auto". A saved Pre-AP choice is unchanged.

Model X AP2 / AP2.5 is a beta platform (`TESLA_AP2_MODELX`). It is detected as AP2 only when the second panda's powertrain traffic is present. If the second panda is missing at startup, its bus-0 frames are the same as an AP1 Model X, so it can be detected as an AP1 Model X, which uses the same steering. openpilot longitudinal on AP2 needs the powertrain bus and a second panda. Pre-AP Model S is supported and drive tested on several Pre-AP cars, with and without the Comma Pedal and with the Bosch radar retrofit (see the README's testing status).

If the device is on a bench **without** a car / harness, or CAN is incomplete,
**"no car detected" / MOCK is expected** for this codepath. Vehicle Controls
rows stay hidden until the fingerprint is `TESLA_AP1_MODELS`, `TESLA_AP1_MODELX`, `TESLA_AP2_MODELS`, `TESLA_AP2_MODELX` or `TESLA_PREAP_MODELS`.

## Menu map

Top-level settings in this release:

| Top-level | Role |
|---|---|
| Device / Network / Toggles / Software / Developer | Stock-style panels |
| **BogPilot** | BogPilot menu in the 0.9.7 layout: Alerts and Sounds, Driving Controls, Navigation, System Settings, Appearance, Vehicle Settings |

There is no separate Visuals panel: the onroad visuals are under **BogPilot > Appearance** (and the two navigation
widgets under BogPilot > Navigation).

### BogPilot

Active-only shell: empty groups are omitted. Every row has a real consumer and a
UI -> store -> consumer test.

- **Alerts and Sounds**
  - Alert Volume Controller (live reload in `soundd`; Prompt, Prompt Distracted and Warning alerts have a 25% audible floor in both the UI and soundd and cannot be muted; Engage/Disengage/Refuse can be muted)
  - BogPilot Alerts: **Green Light** and **Lead Departed** only (fresh default ON). Goat Scream is not shipped
- **Driving Controls**
  - Driving Model: only the stock **Default (stock)** driving model ships inside the build, and comma.ai's Cheddar is
    offered as an optional download (car off or in Park). A model you install yourself is checked
    (hashes and 0.11.2 compatibility) before it can be selected; see `tools/bogpilot/BOGPILOT_MODEL_SELECTOR.md`
  - Gas / Brake (needs openpilot longitudinal; edits only offroad): Advanced Longitudinal Tuning (actuator delay, max acceleration, Stop Acceleration and Stopping Rate; Stop Acceleration is limited to -0.5 m/s^2 or lower and Stopping Rate to 0.1 m/s^3 or higher in the UI and again in LongControl, so a stale saved value is clamped; defaults equal stock stopping, and a saved 0.9.7 value stays dormant until you change that row), Longitudinal Tuning (acceleration/deceleration profile, Human-Like Acceleration), Quality of Life (force stop at detected stops, increased stopped distance). Not everything starts stock-equivalent: on the legacy Teslas (AP1 Model S / X, Pre-AP Model S) the Longitudinal Tuning group (acceleration/deceleration profile, Human-Like Acceleration) is live from the first drive with its shown defaults (Sport, Human-Like Acceleration on) until you turn Longitudinal Tuning off, and Driving Personalities, Human-Like Following and the lead detection threshold use their saved or default values from the first drive. Advanced Longitudinal Tuning and Quality of Life stay stock-equivalent until you explicitly turn that group on offroad; their saved legacy values do not activate on their own. Turning a group on applies the values shown in its rows (for example Sport acceleration), so review them first
  - Settings reset (Utilities) restores the fresh-install table and clears all 13 Phase3 adoption markers, so gas/lane-change consumers return to stock until re-adopted.
  - Steering Tuning: Advanced Lateral Tuning parent, Actuator Delay, Steer Ratio, Pause Steering Below, Turn Signal Only (all default OFF/unset = stock steering; friction / lateral-accel rows appear only on torque-controlled cars). Lane Changes (Driving Controls > Steering > Lane Changes: Lane Changes, Automatic Lane Changes, delay, minimum speed, minimum lane width, one change per signal) is registered; Automatic (nudgeless) and One-per-signal stay dormant until you change a row offroad (saved legacy values never activate on their own). Blind-spot SNA, stale (>1.5 s without a good 0x399 frame) or invalid data counts as OCCUPIED and blocks lane changes. Human-Like Lane Changes has a row on Driving Controls > Gas / Brake > Longitudinal Tuning, right after Human-Like Following. It shows only when the car has openpilot longitudinal control and radar is not marked unavailable, Disable openpilot Longitudinal is off, Longitudinal Tuning is on, and the tuning level is Advanced or Developer (an unconfirmed tuning level counts as Developer). In this port that means an AP1 Model S or AP1 Model X with openpilot longitudinal, or a Pre-AP Model S with the pedal and the optional Bosch radar retrofit turned on (Vehicle Settings > Pre-AP: Bosch Radar, `TeslaRadarEnabled`, default Off). Without that toggle Pre-AP is marked radar-unavailable and does not show the row. It can be changed only offroad. It is on by default on the AP1 Model S and AP1 Model X, as in 0.9.7, and on a Pre-AP Model S that started with the Bosch radar on (decided at car start; a saved Off is kept); turning it off keeps the normal lead choice during lane changes. Turn Desires has no menu row in this build and stays dormant. Speed Limit Controller settings are under Driving Controls > Gas / Brake on an AP1 Model S or AP1 Model X with openpilot longitudinal control and on a Pre-AP Model S with the pedal. On those cars it is on by default (Speed Limit Controller switch, default On) and the switch turns it off. The set speed follows the dashboard speed limit plus the offset for that speed band, with Fallback Speed, Override Speed and limit confirmation; the AP1 Model S and Model X also have source priority and a map-data look-ahead toward a lower upcoming limit, and Pre-AP adds Match Speed Limit on Engage. The look-ahead needs offline map data that is not included in this build; you can download the maps on the Maps page (BogPilot > Navigation > Maps, `openpilot/selfdrive/ui/bogpilot/map_data_page.py`).
- **Vehicle Settings**
  - Car Selection (fallback only, see above)
  - Vehicle Controls (only on a detected AP1 Model S, AP1 Model X, AP2 / AP2.5 Model S or Model X, or Pre-AP Model S):
    - AP1 Model S and AP1 Model X (the same rows and defaults): Disable openpilot Longitudinal Control (off by default, so openpilot longitudinal is on); Dash Cluster Integration; Earlier, Gentler Regen Stops and Ignore Radar Cars to the Side (with openpilot longitudinal); Auto Height (with air suspension; the Model X adds Very Low)
    - Pre-AP Model S: Disable Pedal Longitudinal; Bosch Radar (retrofit, default Off), and while Bosch Radar is on: Radar Donor Type (default Model S pre-facelift) and Read Radar VIN (Radar Behind Nosecone is hidden; its saved value is kept but has no effect); Software and Panda Firmware (read-only); with pedal longitudinal, Comma Pedal status and Calibrate Pedal. Double Pull to Engage Pedal Longitudinal is hidden; its saved value is kept but has no effect. A single pull engages steering only, and a double pull adds speed control
  - Wheel Controls > Stalk Controls: twist follow, experimental pull/push with a hold time of 1.10-5.00 s, **default 1.23 s**
  - Vehicle Info: read-only last-detected / UNVERIFIED CarParams text
- **System Settings**
  - Data: delete driving data / error logs (confirm), screen recordings, storage use, toggle backups, BogPilot Stats view/reset (reset takes a durable backup first; Stats export is hidden)
  - Device Controls: shutdown timer, low-voltage cutoff, screen brightness/timeout/standby, the Screen Recorder Button. Fresh-install defaults: 6 hour shutdown timer (stock openpilot shuts down after 30 hours), 30 s offroad / 10 s onroad screen timeout, and 11.8 V low-voltage cutoff; the adjustable ranges are unchanged
  - Utilities: debug mode, Reset BogPilot Settings to Defaults (restores shipping defaults after a backup), Reset Toggles to Stock, clear caches, local debug report

### Appearance (BogPilot > Appearance)

Rows: Confidence Ball and Confidence Ball Side, Adjacent Lead Speed Boxes (default ON),
Blind Spot Lane Fill, Blind Spot Border, Bog to the Future, Driving Personality Button,
Pedals on Screen, Show Driver Camera When In Reverse, Camera View, the parent toggles
Quality of Life Visuals and Driving Screen Widgets, Dynamic Pedals, Lower Speed Limits Box,
and the developer rows (Show Accel Graph, Developer HUD, FPS Display, Developer Sidebar,
Show IP in Sidebar). The blind spot rows and Bog to the Future are hidden on a Pre-AP
Model S, which reports no blind spot data. Navigation Widgets and Show Speed Limits are
under BogPilot > Navigation. Temperature units, CPU and memory are not menu rows: tap the
sidebar box to cycle them. Defaults and details are in the README's Features and defaults.

### Not in this build

| Area | State |
|---|---|
| Lane Changes (automatic/nudgeless) | Integrated with adoption markers and BSM fail-closed; Human-Like Lane Changes has a row under Gas / Brake > Longitudinal Tuning on an AP1 Model S or AP1 Model X with openpilot longitudinal (gated as described under Driving Controls above) and is on by default there, as in 0.9.7; the Turn Desires consumer is present but has no menu row (dormant) |
| Drive stats producer (`trackd`) | Present but needs extra verification before relying on it |
| Driving Model | Only the stock model ships inside the build; comma.ai's Cheddar is offered as an optional download (car off or in Park); user-installed models are validated before they can be selected |
| Always-On Lateral (AOL) | **Blocked** (safety findings); out of runtime |
| The Bog | Not restored |

## Known limits

- Missing menus on a fresh install are often **by design** of the active-only build, not a failed publish
- Testing is as listed in the README's testing status: the AP1 Model S is the most tested car; the AP1 Model X and the Pre-AP Model S are drive tested on recent builds with drive logs, and some Model X comfort and stop values are still provisional
- AP1 fingerprint needs the CAN signature (or developer `FINGERPRINT`); empty FW table
- Drive Stats producer needs extra verification before you rely on it
- AOL core excluded; only the stock driving model ships inside the build (comma.ai's Cheddar is offered as an optional download, car off or in Park); Goat Scream skipped
- comma connect: registration, the athena link, the qlog/qcamera uploader and the offroad cabin live stream are as in stock 0.11.2, but uploads and the athena link start only once the device is paired; the first boot needs internet to register (see the README's Privacy section and `docs/tesla/DIVERGENCES_connect.md`)
- Lineage note: Pre-AP signal definitions come from BogPilot 0.9.7, Tinkla / BogGyver and NotAutopilot (NAP). The Pre-AP pedal longitudinal controller and the radar donor VIN are derived from NAP; see `docs/bogpilot_c3x_provenance.md`.

## After install checklist

1. Confirm Software / branch shows **`bogpilot-tesla-connect`** (or `bogpilot-tesla` for the release)
2. Confirm device is on **AGNOS 19.9**
3. Connect harness + car (or set developer `FINGERPRINT` only if you know why)
4. Expect Vehicle Controls only after an AP1 Model S, AP1 Model X, AP2 / AP2.5 Model S or Model X, or Pre-AP Model S fingerprint
5. Expect the BogPilot menu as above (Alerts and Sounds, Driving Controls, Navigation, System Settings, Appearance, Vehicle Settings); Lane Changes is under Driving Controls > Steering

## Related docs in this tree

- `docs/bogpilot_c3x_provenance.md` — provenance and credits
- `docs/c3x_startup_smoke.md` — startup lifecycle sandbox smoke
- `docs/c3x_settings_backup.md` / `docs/c3x_toggle_reset.md` — settings backup & reset
- `docs/rc_startup_gate.md` — RC startup gate
