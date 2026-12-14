# AP2 / AP2.5 Model S and X: port plan and status

Status: code and tests are in the tree. **No AP2 or AP2.5 car and no AP2 capture has been used.** Everything below is checked with synthetic and unit tests only, and nothing has been tried on a car. AP2 is manual-select only: the car is a dashcam until Car Selection picks an AP2 platform.

Stock openpilot v0.11.2 has no AP2 or AP2.5 Model S/X platform. Its Tesla support is the Model 3/Y port, and nothing from it is reused for AP2. The reference for the 2016-2019 S/X wiring is Tinkla's Tesla Unity C3 branch, read as data and design only.

## What Tinkla does for AP2

- Steering is the same as AP1: DAS_steeringControl (0x488) angle request on chassis bus 0, steer ratio 15, Model S wheelbase 2.959 m, Model X 2.964 m. One code path serves AP1 and AP2, S and X.
- Longitudinal is different. DAS_control goes out on the powertrain bus (host bus 4, id 0x2bf) through a second panda that runs its own safety config. The same frame is also sent on chassis 0x2b9.
- With one panda the car is steering only.
- Tinkla's AP2 Model X CAN fingerprint is identical to its AP1 Model X one, so CAN alone cannot tell them apart. AP2 Model S has bus-0 addresses AP1 Model S lacks, from a single capture.
- Tinkla's Model X vehicle values are marked as unverified in its own source.

## What is built

1. **AP2 Model S detection guard.** tesla_ap1/ap2_fingerprint.py holds AP2-S-only bus-0 addresses (Tinkla lengths). Three or more hits make detect_ap1_candidate return None, so an AP2 Model S is never auto-picked as AP1 Model S.
2. **Brand:** the AP2 platforms live in tesla_ap1: TESLA_AP2_MODELS and TESLA_AP2_MODELX. They share the AP1 chassis steering path (hands pause, EAC handling, engage ramp, steer counter sync, steer resync). AP2 does not get cluster substitution, IC lanes, blind spot, map or GPS speed limits, outside temperature, standstill engage or Auto Height until an AP2 capture shows the frames they need. AP2 Model S gets the AP1 Model S stalk controls; AP2 Model X gets the AP1 Model X ones (only with openpilot longitudinal).
3. **Steering and speed ship together; speed is gated.** openpilot longitudinal turns on only when the fingerprint shows the second panda's powertrain traffic (ap2_gate.py: 0x106 0x116 0x1f8 0x256 on bus 4 and 0x2bf on bus 6), which gives a second safety config, and Disable openpilot Longitudinal Control is off. Otherwise the car is steering only on its own cruise control.
4. **Manual select only, dashcam until selected.** AP2 Model X is byte-identical to AP1 Model X on CAN, so a saved AP2 choice with ForceFingerprint on replaces only its AP1 twin (AP2 X over a detected AP1 X, AP2 S over a detected AP1 S). Any other detection still wins over a saved model. A selected AP2 car with no Autopilot computer frames on bus 2 runs as dashcam only.
5. **Steer delay 0.25 s and the AP1 panda rate table**, as the AP1 Model S. Vehicle values are Tinkla's (steer ratio 15.0, wheelbase 2.959 m S and 2.964 m X); paramsd learns each car's own steer ratio.
6. **Powertrain-panda safety:** SAFETY_TESLA param bit 512 (FLAG_TESLA_AP2_POWERTRAIN) together with AP1 (8) selects modes/tesla_ap2_pt.h: DAS_control 0x2bf on its bus 0 only, AP1 accel limits, AEB rule and no-reverse rule (both accel limits negative is blocked), gas, brake and cruise read from 0x106 0x116 0x1f8 0x256, every other frame blocked. Bits 128 and 256 are the Pre-AP radar bits and never select this mode. The AP1 chassis behaviour is unchanged. The second panda gets safety param 9 | 512 = 521. Tests in safety/tests/test_tesla_ap2_pt.py. The prebuilt panda firmware in this tree (debug-signed, like the rest of the firmware on this branch) is rebuilt with this mode in it, so the internal panda updates to it once at the next boot; the AP1, Pre-AP and other safety rules inside it are unchanged. There is no release-signed build.
7. **Multi-panda pandad:** pandad drives the internal panda on SPI and at most one external panda on USB. The external panda owns host buses 4-7 (its buses 0-3), gets safety_configs[1], and is set to no output without a config. Only the internal panda is ever checked or flashed. With one panda nothing changes.

**Radar:** AP2 and AP2.5 use the AP1 Bosch radar path unchanged: the same radar DBC on bus 1, the same track messages (0x310-0x36E) and TeslaRadarSguInfo checks, and the same handling of a missing or faulted radar. This comes from Tinkla's code only (it treats the AP2 Model S radar like AP1). It is not verified on an AP2 or AP2.5 car log, and whether AP2.5 sends the same radar messages is unconfirmed. The AP1 lead filters (radar lead glitch filter, radar lead lock, lead side check and camera-only far lead gate) also run on AP2 and AP2.5, following the AP1 twin: always on the Model S, and on the Model X only with openpilot longitudinal. The radar lead lock needs openpilot longitudinal on both, and the lead side check stays an opt-in setting, off by default. They are tuned on AP1 logs and not yet checked on an AP2 or AP2.5 car.

## What a tester needs

- An AP2 or AP2.5 Model S or Model X (2016.5-2019).
- Steering: the harness at the Autopilot computer, as for AP1, so the panda sits between the Autopilot computer and the chassis bus (0x488).
- Speed: a second harness on the powertrain bus and a second panda on USB, seen as host buses 4-6 (0x2bf). Without it the car is steering only on its own cruise.
- The second panda needs firmware with the AP2 powertrain mode. The prebuilt debug-signed firmware in this tree has it; there is no release-signed build and the second panda is never flashed by pandad.
- A short drive log (steering only is enough) to confirm the radar tracks and the cluster frames.

## Still unknown (nothing here is car-verified)

- Whether comma 3X and comma four accept and power a second USB panda next to the internal one.
- Whether powertrain traffic is visible on host buses 4 and 6 during fingerprinting.
- Whether the AP2 radar, and above all the AP2.5 radar, sends the AP1 radar messages on bus 1 as Tinkla's code assumes.
- AP2 steer-fault thresholds, and whether chassis 0x2b9 does anything on AP2.
- Whether the AP2 computer sends the cluster frames (0x399 / 0x389 / 0x239) the AP1 cluster, blind spot and IC lanes features read.
- The pandad USB transport has been compiled and its bus mapping unit-tested, but never run against a second panda.

## After AP2

Raven (2021+ Model S/X) is a separate, later plan. No Raven code is part of this work.

## Rules

- No Model 3/Y definitions, vehicle model, steer ratio 12, or EPAS3 messages for AP2.
- Longitudinal is gated on the second panda's traffic, never unconditional.
