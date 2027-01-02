# AP2 / AP2.5 Model S and X: port plan and status

Status: auto-detection, AP1 dash takeover/features, regen/decel parity, and dual-panda longitudinal plumbing are all wired in the tree with synthetic and unit tests. Real-car confirmation has begun: an AP2 tester confirmed openpilot longitudinal control and Experimental Mode working on a real AP2 car. Items listed under "Still unknown" below remain to be verified across more AP2 and AP2.5 cars.

Stock openpilot v0.11.2 has no AP2 or AP2.5 Model S/X platform. Its Tesla support is the Model 3/Y port, and nothing from it is reused for AP2. The reference for the 2016-2019 S/X wiring is Tinkla's Tesla Unity C3 branch, read as data and design only.

## What Tinkla does for AP2

- Steering is the same as AP1: DAS_steeringControl (0x488) angle request on chassis bus 0, steer ratio 15, Model S wheelbase 2.959 m, Model X 2.964 m. One code path serves AP1 and AP2, S and X.
- Longitudinal is different. DAS_control goes out on the powertrain bus (host bus 4, id 0x2bf) through a second panda that runs its own safety config. It is sent on the powertrain bus only, once per 25 Hz stock period, with our own counter (up by one, mod 8, seeded from the stock counter on host bus 6 plus one); the stock chassis 0x2b9 is all zeros on AP2, so it is not sent.
- Without the second panda on the powertrain bus, the car is steering only.
- Tinkla's AP2 Model X CAN fingerprint is identical to its AP1 Model X one, so bus-0 CAN alone, without the second panda's powertrain traffic, cannot tell them apart. AP2 Model S has bus-0 addresses AP1 Model S lacks, from a single capture.
- Tinkla's Model X vehicle values are marked as unverified in its own source.

## What is built

1. **Auto-detection (startup order: AP1 by CAN -> Pre-AP by CAN -> AP2).**
   - car_helpers.py (legacy_tesla_can_platform and get_car) runs detect_ap1_candidate first, then detect_preap_candidate, then detect_ap2_candidate.
   - A positively detected car ALWAYS wins over a saved Car Selection choice; Car Selection is strictly the fallback when automatic detection returns None.
   - **AP2 Model S (TESLA_AP2_MODELS):** tesla_ap1/ap2_fingerprint.py holds AP2-S-only bus-0 addresses (Tinkla lengths; 3+ hits make detect_ap1_candidate return None and detect_ap2_candidate return TESLA_AP2_MODELS when match_ap1_chassis holds). A 2-panda AP2 Model S (powertrain buses 4 and 6 present, no Model X evidence) also auto-detects as TESLA_AP2_MODELS even if slow bus-0 markers miss the fingerprint window.
   - **AP2 Model X (TESLA_AP2_MODELX):** With the second panda present (ap2_powertrain_present: bus 4 0x106/0x116/0x1f8/0x256 and bus 6 0x2bf), detect_ap1_candidate returns None and detect_ap2_candidate positively auto-detects TESLA_AP2_MODELX on clean Model X evidence (match_ap1_modelx). If the second panda is missing at startup, Tinkla's AP2 Model X bus-0 CAN frames are byte-identical to AP1 Model X, so AP1 detection matches TESLA_AP1_MODELX (identical steering, stalks, radar, dash and regen; AP2 powertrain longitudinal requires the second panda anyway). If a future AP2 Model X has extra bus-0 frames that fail AP1 detection, Car Selection remains the fallback.
2. **Brand & AP1 dash takeover / feature parity:** TESLA_AP2_MODELS and TESLA_AP2_MODELX live in tesla_ap1 and share the full AP1 chassis steering path (hands pause, EAC handling, engage ramp, steer counter sync, steer resync), AP1 stalk controls, and now AP1 dash takeover and features:
   - Cluster substitution (AutopilotStatus 0x399, DAS_status2 0x389, DAS_lanes 0x239) via EnableICIntegration (default on; keeps stock DAS_accSpeedLimit when lateral-only without openpilot longitudinal).
   - IC lane lines using BogPilot's own AP1 lane fit and scaling (ic_lanes.py; never Tinkla's 0.5 scaling).
   - Blind spot display (has_blindspot_radar / blindspot.py from 0x399), map/GPS speed limits (UI_driverAssistMapData, UI_gpsVehicleSpeed, MCU_locationStatus, UI_driverAssistRoadSign, SLC_PLATFORMS), outside air temperature (GTW_ESP1 0x208), standstill engage (AP1StandstillEngage when openpilot longitudinal is on), and Auto Height (ride_height.py, including Very Low on Model X).
   - Regen and decel tuning parity with AP1 single-motor and dual-motor code (trims.py, tesla_trim_persist.py, comfort_regen.py, regen_brake.py, ap1_planning.py, tesla_tuning.py, csc_platform.py, phase3_following.py, throttle_gate.py, and Vehicle Settings / Tesla Tuning / pedal gauge UI).
3. **Steering and speed ship together; speed is gated.** openpilot longitudinal turns on only when the fingerprint shows the second panda's powertrain traffic (ap2_gate.py: 0x106 0x116 0x1f8 0x256 on bus 4 and 0x2bf on bus 6), which gives a second safety config, and Disable openpilot Longitudinal Control is off. Otherwise the car is steering only on its own cruise control.
4. **Steer delay 0.25 s and the AP1 panda rate table**, as the AP1 Model S. Vehicle values are Tinkla's (steer ratio 15.0, wheelbase 2.959 m S and 2.964 m X); paramsd learns each car's own steer ratio.
5. **Powertrain-panda safety:** SAFETY_TESLA param bit 512 (FLAG_TESLA_AP2_POWERTRAIN) together with AP1 (8) selects modes/tesla_ap2_pt.h: DAS_control 0x2bf on its bus 0 only, AP1 accel limits, AEB rule and no-reverse rule (both accel limits negative is blocked), accelerator, brake and cruise read from 0x106 0x116 0x1f8 0x256, every other frame blocked. Bits 128 and 256 are the Pre-AP radar bits and never select this mode. The AP1 chassis behaviour is unchanged. The second panda gets safety param 9 | 512 = 521 (chassis-only flags such as standstill and Auto Height stay on the chassis panda config only). Tests in safety/tests/test_tesla_ap2_pt.py.
6. **Multi-panda pandad:** pandad drives the internal panda on SPI and at most one external panda on USB. The external panda owns host buses 4-7 (its buses 0-3), gets safety_configs[1], and is set to no output without a config. The internal panda is checked and flashed as usual. A second panda on USB (a black panda or an external comma panda) is flashed automatically only when it already has a development bootloader and the ignition is known to be off, and only its app area is written. Its bootloader is never replaced and DFU is never used. If the second panda is missing at startup, nothing changes.

**Radar:** AP2 and AP2.5 use the AP1 Bosch radar path unchanged: the same radar DBC on bus 1, the same track messages (0x310-0x36E) and TeslaRadarSguInfo checks, and the same handling of a missing or faulted radar. This comes from Tinkla's code only (it treats the AP2 Model S radar like AP1). It is not verified on an AP2 or AP2.5 car log, and whether AP2.5 sends the same radar messages is unconfirmed. The AP1 lead filters (radar lead glitch filter, radar lead lock, lead side check and camera-only far lead gate) also run on AP2 and AP2.5, following the AP1 twin.

## Implemented vs still unverified on a real AP2 / AP2.5 car

Implemented (built and checked with synthetic and unit tests):
- Startup auto-detection in the order AP1 by CAN, then Pre-AP by CAN, then AP2. AP2 Model S is detected from its AP2-S-only bus-0 markers, or from second-panda powertrain traffic on buses 4 and 6 with no Model X evidence. AP2 Model X is detected only when the second panda's powertrain traffic is present and the bus-0 frames are a clean Model X.
- A positively detected car always wins over a saved Car Selection choice. Car Selection is only the fallback when nothing is detected. The old rule that let a forced AP2 choice replace its detected AP1 twin is removed.
- AP1 dash takeover on AP2 / AP2.5: cluster substitution (0x399 / 0x389 / 0x239), IC lane lines with BogPilot's AP1 lane fit (unscaled, not Tinkla's 0.5), blind spot from 0x399, map/GPS speed limits, outside temperature, standstill engage with openpilot longitudinal, and Auto Height (Very Low on Model X). Auto Height reads the chassis panda config, which is the first safety config on a two-panda AP2.
- Regen and decel tuning as on the AP1 twin: regen-aware stop shaping and the Model X regen car, comfort regen, trim profiles (single / dual motor), Eco+ decel and legacy long defaults, Human-Like profiles default on, no-accel-above-set, throttle gate with openpilot longitudinal.

Still unverified on a real car:
- Whether an AP2 Model X whose second panda is missing at startup (bus-0 identical to AP1 Model X) is acceptable as AP1 Model X. It then gets AP1 Model X behaviour, including AP1 chassis longitudinal, which is not the AP2 powertrain path.
- Whether an AP1 car with a second panda wired to the powertrain bus would show buses 4 and 6 and be detected as its AP2 twin. AP1 installs use one panda.
- Every dash, regen, standstill and Auto Height item above on AP2 / AP2.5 hardware, including whether the AP2 computer sends the same cluster frames as AP1.

## What a tester needs

- An AP2 or AP2.5 Model S or Model X (2016.5-2019).
- Steering: the harness at the Autopilot computer, as for AP1, so the panda sits between the Autopilot computer and the chassis bus (0x488).
- Speed: a second harness on the powertrain bus and a second panda on USB, seen as host buses 4-6 (0x2bf). Without it at startup the car is steering only and keeps its own cruise control (stock TACC). Both AP2 harness types work: Tinkla's AP2 harness and dual-CAN HW2 harness boxes.
- The second panda needs firmware with the AP2 powertrain mode. The prebuilt debug-signed firmware in this tree has it. pandad writes this build's panda firmware to the second panda's app area automatically, only while the car is off and only when the second panda already has a development bootloader. Its bootloader is never replaced and DFU is never used. If the second panda cannot be used, an alert says so and the car keeps its own cruise control.
- A short drive log (steering only is enough) to confirm the radar tracks and the cluster frames.

## Still unknown (not yet confirmed across AP2 / AP2.5 cars)

- Whether comma 3X and comma four accept and power a second USB panda next to the internal one.
- Whether powertrain traffic is visible on host buses 4 and 6 during fingerprinting.
- Whether the AP2 radar, and above all the AP2.5 radar, sends the AP1 radar messages on bus 1 as Tinkla's code assumes.
- AP2 steer-fault thresholds, and whether the drive unit accepts our own-counter 0x2bf frames and what accState it needs while engaged (needs an engaged drive).
- Whether the AP2 computer sends the exact cluster frames (0x399 / 0x389 / 0x239) and GTW map/GPS/ambient frames the AP1 dash takeover, blind spot, IC lanes, speed limit, and outside-temp features read (all are registered with frequency 0 so missing frames never trip canValid).
- Earlier status: the pandad USB transport had been compiled and its bus mapping unit-tested, but not yet run against a second panda. Since then, second-panda support (detection, the powertrain safety mode and the gated app-area update above) is in the tree, with initial real-car confirmation of openpilot longitudinal and Experimental Mode on an AP2 car (broader AP2/AP2.5 coverage still in progress).

## After AP2

Raven (2021+ Model S/X) is a separate, later plan. No Raven code is part of this work.

## Rules

- No Model 3/Y definitions, vehicle model, steer ratio 12, or EPAS3 messages for AP2.
- Never use Tinkla's IC_LANE_SCALE = 0.5 scaling — IC lane lines use BogPilot's own AP1 lane fit and scaling.
- Longitudinal is gated on the second panda's traffic, never unconditional.
