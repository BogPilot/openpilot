"""Golden replay harness for the longitudinal stack: radard, LongitudinalPlanner, LongControl and the car controller.

In process, no device. A small scripted world (ego point mass with a first-order actuator lag, other cars, a stop line, a
curve) produces synthetic modelV2, radarTracks, carState, controlsState, selfdriveState and carControl. Recorded per tick:
  inputs  ego distance and speed at each 20 Hz tick (the radard replay input)
  radar   radarState leadOne / leadTwo (20 Hz)
  plan    longitudinalPlan aTarget / shouldStop / longitudinalPlanSource / fcw / allowThrottle / hasLead (20 Hz)
  bp      every bogpilotPlan field and its valid flag (20 Hz)
  ctrl    LongControl accel and state, CarController accel, the packed DAS_control frame (AP1) or the Comma Pedal
          GAS_COMMAND frame and the VirtualDAS / pedal authority state (Pre-AP) (100 Hz)

Golden files: tests/fixtures/golden_replay/<scenario>.json.xz. They change only with an intended behavior change:
  python -m openpilot.selfdrive.controls.tests.golden_replay_harness --update [scenario ...]
  python -m openpilot.selfdrive.controls.tests.golden_replay_harness --determinism [scenario ...]

test_planner_golden_replay.py runs the closed loop with radarState pinned to the golden one (the planner side does not depend
on radard), test_radard_golden_replay.py runs radard alone on the golden ego trajectory. Both compare bit for bit.

Determinism: Params and the file-backed toggles point at a fresh temp dir (registry defaults plus the scenario's overrides);
the RAM and map stores point there too; every clock the stack reads (time.monotonic / time.time, also when bound as a default
argument or a module global) is a fake clock advanced with the simulation; there is no randomness. A run fails if the stack
opens a file under /data or /dev/shm outside the temp dir, logs an exception (a silent fallback path), or still holds a real
clock after the run.

Synthetic closed loop, not a log replay and not a drive. Stubs: the AP1 cluster (display only) frames are not built; the HUD FCW
alert is taken straight from longitudinalPlan.fcw; radard is built the way radard.main() builds it, with the setting files read
from the temp dir; radard and the planner get a SubMaster stand-in with synthetic 50 ms logMonoTime / recv_frame; the wall clock
and date start at a fixed epoch; each scenario builds a fresh planner (and MPC solver). Pre-AP: the real PreApCarController
(pedal path: PreAPLongController, VirtualDAS, PedalAuthority, the zero-torque learner) runs on a CarState double (PreApCS) and
its GAS_COMMAND frames are recorded; the plant follows the VirtualDAS jerk-limited accel while the pedal is enabled (else
LongControl's accel). Timing outputs (MPC solve time, processing delay) are not recorded.

Plants (Scenario.plant). "ideal": the car delivers whatever acceleration is sent, after the first-order lag TAU, down to the
VirtualDAS / ACCEL_MIN floor; every golden recorded before the regen plant uses it, the Pre-AP ones included (the "ideal-decel
Pre-AP set"). "preap_regen" (scenarios named *_regen): the simulated Pre-AP car physically delivers at most the measured
regen-only decel at its speed (preap_regen_ceiling), has no friction brake, and answers after a 0.16 s command delay and a
0.19 s lag (90 % of a step in about 0.6 s, matching the measured 0.36-0.51 s clean pedal releases after the 0.14-0.19 s command
path). "preap_regen_slow": the same with a 0.37 s lag (90 % in about 1.0 s, the 0.85 s median over all measured pedal ramps), used
by the sweeps as a sensitivity check. The plant only limits what the car DELIVERS: the planner, LongControl and the pedal controller
are untouched and request whatever they want (the request is recorded next to what was delivered).
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import json
import lzma
import math
import os
import subprocess
import sys
import tempfile
import time
import types
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

SCHEMA = 1
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "golden_replay"
CARS = {"S": "TESLA_AP1_MODELS", "X": "TESLA_AP1_MODELX", "PREAP": "TESLA_PREAP_MODELS"}
PREAP_PEDAL_FILES = (("PedalDetected", "1"), ("PedalCalibDone", "1"), ("PedalCalibZero", "5.0"), ("PedalCalibFactor", "1.5"))
PREAP_PEDAL_UNCALIBRATED_FILES = (("PedalDetected", "1"),)   # pedal on the bus, never calibrated: no CSC, plain min() planner path

DT_CTRL = 0.01
CTRL_PER_TICK = 5             # 100 Hz controls, 20 Hz model / radard / planner
TAU = 0.3                     # s, sent accel to measured accel (plant)
T0 = 1000.0                   # fake monotonic clock at the first frame
WALL0 = 1.8e9                 # fake wall clock offset
RADAR_RANGE_M = 170.0
CAMERA_RANGE_M = 160.0
IN_PATH_Y_M = 1.6
LANE_Y = (5.4, 1.8, -1.8, -5.4)   # laneLines 0..3 lateral position, left positive (model y is right positive)
ROAD_EDGE_Y = (9.0, -9.0)
RADAR_TO_CAMERA = 1.52

# Measured Pre-AP regen-only decel (m/s^2, positive = slowing), grade-corrected, warm weather, pedal at zero: median about 1.40
# from 5 to 20 m/s, essentially none below about 3 m/s (only rolling resistance, about 0.1; creep is not modeled), ramping between 3
# and 5 m/s (median 0.65 at 3-4 m/s, 1.39 at 4-5 m/s). Above 20 m/s nothing was measured: a power-limited projection with the
# highest regen power seen (59 kW): 1.13 at 25, 1.01 at 30, 0.94 at 35 m/s (held above 35).
PREAP_REGEN_POINTS = ((3.0, 0.10), (3.5, 0.65), (4.5, 1.39), (5.0, 1.40), (20.0, 1.40), (25.0, 1.13), (30.0, 1.01), (35.0, 0.94))
PREAP_COAST_DECEL = 0.10
PREAP_REGEN_DELAY = 0.16          # s, pedal command to the car (measured 0.14-0.19 s)
PLANTS = {"ideal": None, "preap_regen": 0.19, "preap_regen_slow": 0.37}   # lag time constant toward more decel, s


def preap_regen_ceiling(v: float) -> float:
  """Most decel (m/s^2, positive) the simulated Pre-AP car can deliver at speed v with the pedal at zero (regen only, no brake)."""
  if v <= PREAP_REGEN_POINTS[0][0]:
    return PREAP_COAST_DECEL
  return float(np.interp(v, [p[0] for p in PREAP_REGEN_POINTS], [p[1] for p in PREAP_REGEN_POINTS]))


class RegenPlant:
  """Pre-AP plant with the measured regen limit: the sent accel reaches the car after PREAP_REGEN_DELAY, is floored at minus the
  regen ceiling at the current speed (no friction brake), then followed with a first-order lag (PLANTS[name] toward more decel,
  TAU toward less decel, which was not measured). Positive accel is not limited. Only the delivered accel is limited; the request is
  not changed."""

  def __init__(self, name: str, a0: float):
    self.tau_down = PLANTS[name]
    self.pipe = deque([a0] * int(round(PREAP_REGEN_DELAY / DT_CTRL)))
    self.floor = -preap_regen_ceiling(0.0)
    self.target = a0

  def step(self, sent: float, a: float, v: float) -> float:
    self.pipe.append(sent)
    arrived = self.pipe.popleft()
    self.floor = -preap_regen_ceiling(v)
    self.target = max(arrived, self.floor)
    tau = self.tau_down if self.target < a else TAU
    return a + (self.target - a) * DT_CTRL / tau


LEAD_FIELDS = ("present", "dRel", "yRel", "vRel", "vLead", "vLeadK", "aLeadK", "aLeadTau", "modelProb", "radar", "radarTrackId")
PLAN_FIELDS = ("aTarget", "shouldStop", "source", "fcw", "allowThrottle", "hasLead")
FORBIDDEN_PREFIXES = ("/data/", "/dev/shm/", "/persist/")
REPO_ROOT = str(Path(__file__).resolve().parents[4]) + os.sep   # the source tree itself may live under /data


# ---------------------------------------------------------------- scenarios

@dataclass(frozen=True)
class Car:
  """Another car. Positions are ahead of the ego start, y is lateral (left positive), both piecewise linear in time."""
  id: int
  s0: float
  v0: float
  y: tuple = ((0.0, 0.0),)          # ((t, y), ...) linear between points, held outside
  accel: tuple = ()                 # ((t_start, a), ...) piecewise constant, speed floored at 0
  cam: tuple | None = None          # ((t_start, prob), ...) model lead prob while in path; None = 0.9 in camera range
  fixed_d: float | None = None      # radar-only ghost: always this far ahead of the ego, relative speed zero, whatever the ego does


@dataclass(frozen=True)
class Scenario:
  name: str
  v0: float
  v_set: float
  seconds: float
  cars: tuple = ()
  stop_line: float | None = None    # stop line position ahead of the ego start (model stops there)
  force_decel_t: float | None = None
  curve: tuple | None = None        # (s_start, curvature 1/m, length m) ahead of the ego start
  lane_change: tuple | None = None  # (t_start, t_end): human left lane change, laneChangeStarting
  params: tuple = ()                # ((key, value), ...) on top of the registry defaults
  a0: float = 0.0
  car: str = "S"                    # CARS key; openpilot longitudinal on
  radar: bool | None = None         # radar tracks published; None = AP1 yes, Pre-AP no (no Bosch retrofit)
  files: tuple = ()                 # ((name, text), ...) BogPilot file store (/data/params_bogpilot) entries
  preap_pedal_live: bool = True     # Pre-AP: carState pedal detected / calibrated / responding, pull FSM in FULL
  stalk: tuple = ()                 # ((t_start, t_end, "accel" | "decel" | "resume"), ...) cruise stalk held
  gas: tuple = ()                   # ((t_start, t_end, accel), ...) driver gas: longActive off, the car follows the pedal
  dash_limit: float = 0.0           # carState.bogpilot.dashboardSpeedLimit, m/s (0 = none)
  experimental: bool = False        # selfdriveState.experimentalMode (the planner's e2e candidate), whole run
  experimental_windows: tuple = ()  # ((t_start, t_end), ...) Experimental Mode switched on for these windows
  cruise_off: tuple = ()            # ((t_start, t_end), ...) cruise disengaged: cruiseState off, longActive off, no steering
  phantom_stops: tuple = ()         # ((s_from, s_to, d_ahead), ...) the synthetic model ends its plan d_ahead m in front of the car
                                    # while the car is between s_from and s_to, with nothing in the world there (a false stop)
  model_launch: bool = False        # the synthetic model plans to pull away to the set speed when nothing blocks the path
  plant: str = "ideal"              # PLANTS key: "ideal" (every golden before the regen plant) or the measured Pre-AP regen limit

  @property
  def has_radar(self):
    return (self.car != "PREAP") if self.radar is None else self.radar

  def window(self, items, t):
    return next((it for it in items if it[0] <= t + 1e-9 < it[1]), None)


def _scenarios():
  out = []
  for d in (15.0, 50.0, 150.0):
    for v in (5.0, 15.0, 25.0, 35.0):
      out.append(Scenario(f"stopped_lead_{int(d)}m_from_{int(v)}ms", v0=v, v_set=v, seconds=20.0, cars=(Car(1, d, 0.0),)))
  out += [
    # a slower car in the left lane moves into ours 25 m ahead
    Scenario("cut_in", v0=25.0, v_set=25.0, seconds=15.0,
             cars=(Car(1, 30.0, 20.0, y=((0.0, 3.6), (2.0, 3.6), (4.0, 0.0))),)),
    # stop behind a stopped car that then pulls away (the stop release and the launch)
    Scenario("stop_and_go", v0=10.0, v_set=10.0, seconds=22.0, cars=(Car(1, 40.0, 0.0, accel=((10.0, 1.5),)),)),
    Scenario("lead_brake_minus3", v0=25.0, v_set=25.0, seconds=18.0, cars=(Car(1, 40.0, 25.0, accel=((3.0, -3.0),)),)),
    # Force Stops on. A slower car ahead turns off and we accelerate back to the engage set speed toward a red light;
    # the force stop confirms while the plan is still accelerating.
    Scenario("red_light_force_stop", v0=12.0, v_set=25.0, seconds=26.0, stop_line=120.0,
             cars=(Car(1, 25.0, 8.0, y=((0.0, 0.0), (6.0, 0.0), (7.5, -3.6))),),
             params=(("ForceStops", "1"), ("Phase3ForceStopsEnabled", "1"))),
    # the same light at a steady 12 m/s (the confirmation comes too late to stop at the line; recorded as is)
    Scenario("red_light_force_stop_cruising", v0=12.0, v_set=25.0, seconds=20.0, stop_line=170.0, a0=1.0,
             params=(("ForceStops", "1"), ("Phase3ForceStopsEnabled", "1"))),
    Scenario("force_decel_15", v0=15.0, v_set=15.0, seconds=15.0, force_decel_t=2.0),
    Scenario("force_decel_25", v0=25.0, v_set=25.0, seconds=15.0, force_decel_t=2.0),
    Scenario("curve_above_set", v0=28.0, v_set=22.0, seconds=18.0, curve=(120.0, 1.0 / 150.0, 250.0)),
    # human left lane change while a closer car stays in our lane; a faster car in the left lane
    Scenario("hlc_closer_inlane", v0=25.0, v_set=27.0, seconds=12.0, lane_change=(3.0, 6.0),
             cars=(Car(1, 35.0, 22.0), Car(2, 55.0, 26.0, y=((0.0, 3.6),)))),
    # radar-only in-lane car the camera sees late (low lead prob until 5 s)
    Scenario("radar_priority_late_camera", v0=25.0, v_set=25.0, seconds=15.0,
             cars=(Car(1, 95.0, 17.0, cam=((0.0, 0.3), (5.0, 0.95))),)),
    # Speed Limit Controller on a 45 mph posted limit: a held up stalk overrides it, then a tap during the override
    Scenario("slc_override_then_tap", v0=20.0, v_set=20.0, seconds=16.0, dash_limit=20.1168,
             stalk=((2.0, 3.2, "accel"), (8.0, 8.15, "accel"))),
    # gas held (longitudinal off, lateral only) with a tap while the gas is down, then release
    Scenario("tap_in_lat_only_gas_hold", v0=20.0, v_set=20.0, seconds=14.0, dash_limit=20.1168,
             gas=((2.0, 7.0, 0.6),), stalk=((4.0, 4.15, "accel"),)),
    # AP1 Model X with openpilot longitudinal
    Scenario("x_stopped_lead_150m_from_25ms", v0=25.0, v_set=25.0, seconds=20.0, cars=(Car(1, 150.0, 0.0),), car="X"),
    Scenario("x_curve_above_set", v0=28.0, v_set=22.0, seconds=18.0, curve=(120.0, 1.0 / 150.0, 250.0), car="X"),
    # Pre-AP with a calibrated Comma Pedal (camera-only leads unless the radar retrofit is on); pedal CSC on and off
    Scenario("preap_curve_above_set_pedal_csc_on", v0=28.0, v_set=22.0, seconds=18.0, curve=(120.0, 1.0 / 150.0, 250.0),
             car="PREAP", files=PREAP_PEDAL_FILES),
    Scenario("preap_curve_above_set_pedal_csc_off", v0=28.0, v_set=22.0, seconds=18.0, curve=(120.0, 1.0 / 150.0, 250.0),
             car="PREAP", files=PREAP_PEDAL_FILES, preap_pedal_live=False),
    Scenario("preap_stopped_lead_150m_from_25ms", v0=25.0, v_set=25.0, seconds=20.0, cars=(Car(1, 150.0, 0.0),), car="PREAP",
             files=PREAP_PEDAL_FILES),
    # stop behind a stopped car that pulls away: the pedal goes from full regen to a launch (positive pedal, zero-torque learn)
    Scenario("preap_stop_and_go", v0=10.0, v_set=10.0, seconds=30.0, cars=(Car(1, 40.0, 0.0, accel=((10.0, 1.5), (18.0, 0.0))),),
             car="PREAP", files=PREAP_PEDAL_FILES),
    Scenario("preap_radar_lead_brake_minus3", v0=25.0, v_set=25.0, seconds=18.0, cars=(Car(1, 40.0, 25.0, accel=((3.0, -3.0),)),),
             car="PREAP", radar=True, files=PREAP_PEDAL_FILES),
  ]
  # Shipped AP1 longitudinal profile (bogpilot_ap1_profile.LEGACY_TESLA_LONG_PROFILE as written on AP1 Model S / X: Eco+
  # deceleration, -0.875 floor with no lead) on top of the registry defaults (Eco, -1.75) the scenarios above run with.
  # New goldens next to the Eco ones, not a re-baseline of them.
  ap1 = _ap1_shipped_long_params()
  by_name = {s.name: s for s in out}
  out += [replace(by_name[n], name=f"{n}_ap1_profile", params=by_name[n].params + ap1)
          for n in ("stopped_lead_50m_from_15ms", "stopped_lead_150m_from_25ms", "cut_in", "stop_and_go", "lead_brake_minus3",
                    "red_light_force_stop_cruising", "force_decel_25", "curve_above_set", "radar_priority_late_camera",
                    "x_stopped_lead_150m_from_25ms", "x_curve_above_set")]
  out += [
    # Experimental Mode on: the e2e candidate takes part (AP1: comfort arbiter path)
    Scenario("experimental_stopped_lead_50m_from_15ms", v0=15.0, v_set=15.0, seconds=20.0, cars=(Car(1, 50.0, 0.0),), experimental=True),
    Scenario("experimental_stop_and_go", v0=10.0, v_set=10.0, seconds=22.0, cars=(Car(1, 40.0, 0.0, accel=((10.0, 1.5),)),),
             experimental=True),
    # Pre-AP with the pedal on the bus but never calibrated: openpilot longitudinal is on, CSC is not available, so the planner
    # takes the plain min() path (no comfort arbiter); the car controller commands no pedal and the plant follows LongControl
    Scenario("preap_uncal_stopped_lead_50m_from_15ms", v0=15.0, v_set=15.0, seconds=20.0, cars=(Car(1, 50.0, 0.0),), car="PREAP",
             files=PREAP_PEDAL_UNCALIBRATED_FILES, preap_pedal_live=False),
    Scenario("preap_uncal_radar_lead_brake_minus3", v0=25.0, v_set=25.0, seconds=18.0, cars=(Car(1, 40.0, 25.0, accel=((3.0, -3.0),)),),
             car="PREAP", radar=True, files=PREAP_PEDAL_UNCALIBRATED_FILES, preap_pedal_live=False),
    Scenario("preap_uncal_curve_above_set", v0=28.0, v_set=22.0, seconds=18.0, curve=(120.0, 1.0 / 150.0, 250.0), car="PREAP",
             files=PREAP_PEDAL_UNCALIBRATED_FILES, preap_pedal_live=False),
    Scenario("preap_uncal_experimental_stopped_lead_50m_from_15ms", v0=15.0, v_set=15.0, seconds=20.0, cars=(Car(1, 50.0, 0.0),),
             car="PREAP", files=PREAP_PEDAL_UNCALIBRATED_FILES, preap_pedal_live=False, experimental=True),
  ]
  FS = (("ForceStops", "1"), ("Phase3ForceStopsEnabled", "1"))
  tap_20 = {"v0": 20.0, "v_set": 20.0, "dash_limit": 20.1168}
  out += [
    # leadOne is a camera-late (radar-priority marked) car; leadTwo, behind it, brakes first and hard
    Scenario("lead_two_braking", v0=25.0, v_set=25.0, seconds=20.0,
             cars=(Car(1, 70.0, 22.0, cam=((0.0, 0.3), (6.0, 0.95)), accel=((4.5, -3.0),)), Car(2, 120.0, 22.0, accel=((3.0, -3.0),)))),
    # a stalk tap on the same tick as a change of the cruise / gas state
    Scenario("tap_with_gas_release_same_tick", seconds=14.0, gas=((2.0, 7.0, 0.6),), stalk=((7.0, 7.15, "accel"),), **tap_20),
    Scenario("tap_with_gas_start_same_tick", seconds=12.0, gas=((4.0, 6.0, 0.6),), stalk=((4.0, 4.15, "accel"),), **tap_20),
    Scenario("tap_with_cruise_engage_same_tick", seconds=12.0, cruise_off=((3.0, 6.0),), stalk=((6.0, 6.15, "accel"),), **tap_20),
    Scenario("tap_with_cruise_disengage_same_tick", seconds=12.0, cruise_off=((6.0, 9.0),), stalk=((6.0, 6.15, "accel"),), **tap_20),
    Scenario("resume_with_cruise_engage_same_tick", seconds=12.0, cruise_off=((3.0, 6.0),), stalk=((6.0, 6.15, "resume"),), **tap_20),
    # the comfort request crosses the -1.0 m/s^2 bypass: braking for a tight curve, then easing off after it
    Scenario("slew_cross_tight_curve", v0=30.0, v_set=30.0, seconds=24.0, curve=(300.0, 1.0 / 80.0, 150.0)),
    Scenario("slew_cross_curve_above_set", v0=32.0, v_set=28.0, seconds=24.0, curve=(300.0, 1.0 / 100.0, 120.0)),
    # engage and re-engage ticks with a car ahead
    Scenario("engage_with_lead_ahead", v0=15.0, v_set=20.0, seconds=14.0, cars=(Car(1, 45.0, 12.0),), cruise_off=((0.0, 2.0),)),
    Scenario("disengage_reengage_lead_braking", v0=22.0, v_set=25.0, seconds=16.0, cruise_off=((4.0, 7.0),),
             cars=(Car(1, 70.0, 20.0, accel=((3.0, -2.0), (8.0, 0.0))),)),
    # Experimental Mode on for the whole run, and switched on and off during one
    Scenario("experimental_cut_in", v0=25.0, v_set=25.0, seconds=15.0, experimental=True,
             cars=(Car(1, 30.0, 20.0, y=((0.0, 3.6), (2.0, 3.6), (4.0, 0.0))),)),
    Scenario("experimental_lead_brake_minus3", v0=25.0, v_set=25.0, seconds=18.0, experimental=True,
             cars=(Car(1, 40.0, 25.0, accel=((3.0, -3.0),)),)),
    Scenario("experimental_curve_above_set", v0=28.0, v_set=22.0, seconds=18.0, curve=(120.0, 1.0 / 150.0, 250.0), experimental=True),
    Scenario("experimental_red_light_force_stop", v0=12.0, v_set=25.0, seconds=26.0, stop_line=120.0, experimental=True,
             cars=(Car(1, 25.0, 8.0, y=((0.0, 0.0), (6.0, 0.0), (7.5, -3.6))),), params=FS),
    Scenario("experimental_toggle_lead_brake", v0=25.0, v_set=25.0, seconds=18.0, experimental_windows=((5.0, 11.0),),
             cars=(Car(1, 60.0, 25.0, accel=((3.0, -2.0), (8.0, 0.0))),)),
    # a car the camera and radar both see that keeps its range while the ego speeds up (the Pre-AP stuck track filter drops the radar track)
    Scenario("ghost_track_while_speeding_up", v0=10.0, v_set=22.0, seconds=20.0, radar=True,
             cars=(Car(1, 0.0, 0.0, fixed_d=35.0),)),
    # a stopped car only the radar sees, 15 m ahead of an ego creeping at 1.5 m/s (the low speed lead override: on for AP1, off on Pre-AP)
    Scenario("stopped_lead_radar_only", v0=1.5, v_set=1.5, seconds=16.0, radar=True, cars=(Car(1, 15.0, 0.0, cam=((0.0, 0.0),)),)),
    # Force Stops on, the model's plan ends short for a moment with nothing there: crest, curve, overhead gantry or sign, rail crossing
    Scenario("nostop_crest_20ms", v0=20.0, v_set=20.0, seconds=30.0, params=FS, phantom_stops=((300.0, 330.0, 45.0),)),
    Scenario("nostop_crest_short_20ms", v0=20.0, v_set=20.0, seconds=30.0, params=FS, phantom_stops=((300.0, 312.0, 45.0),)),
    Scenario("nostop_curve_20ms", v0=20.0, v_set=20.0, seconds=30.0, params=FS, curve=(300.0, 1.0 / 120.0, 120.0),
             phantom_stops=((285.0, 320.0, 40.0),)),
    Scenario("nostop_gantry_25ms", v0=25.0, v_set=25.0, seconds=30.0, params=FS, phantom_stops=((300.0, 315.0, 35.0),)),
    Scenario("nostop_gantry_slow_12ms", v0=12.0, v_set=12.0, seconds=30.0, params=FS, phantom_stops=((300.0, 315.0, 35.0),)),
    Scenario("nostop_rail_crossing_15ms", v0=15.0, v_set=15.0, seconds=30.0, params=FS, phantom_stops=((300.0, 345.0, 60.0),)),
    # the same artifacts lasting seconds instead of a moment
    Scenario("nostop_crest_long_20ms", v0=20.0, v_set=20.0, seconds=30.0, params=FS, phantom_stops=((300.0, 380.0, 45.0),)),
    Scenario("nostop_gantry_long_15ms", v0=15.0, v_set=15.0, seconds=30.0, params=FS, phantom_stops=((300.0, 345.0, 40.0),)),
    Scenario("nostop_rail_crossing_long_10ms", v0=10.0, v_set=10.0, seconds=40.0, params=FS, phantom_stops=((300.0, 340.0, 40.0),)),
    # the synthetic model plans a launch (the plain synthetic model only holds the current speed): see experimental_stop_and_go
    Scenario("experimental_stop_and_go_model_launch", v0=10.0, v_set=10.0, seconds=22.0, experimental=True, model_launch=True,
             cars=(Car(1, 40.0, 0.0, accel=((10.0, 1.5),)),)),
  ]
  # every scenario above on the other two fingerprints: AP1 Model X, Pre-AP with the pedal calibrated and live (the comfort arbiter
  # is there), Pre-AP with the pedal not calibrated (CSC unavailable, the planner's plain min() path)
  base = [sc for sc in out if sc.car == "S" and not sc.name.endswith("_ap1_profile")]
  have = list(out)
  for sc in base:
    for suffix, kw in (("x", {"car": "X"}),
                       ("preap", {"car": "PREAP", "files": sc.files + PREAP_PEDAL_FILES}),
                       ("preap_uncal", {"car": "PREAP", "files": sc.files + PREAP_PEDAL_UNCALIBRATED_FILES, "preap_pedal_live": False})):
      new = replace(sc, name=f"{sc.name}_{suffix}", **kw)
      if not any(replace(new, name=h.name) == h for h in have):   # an existing scenario already is this one
        out.append(new)
  # Pre-AP specific extras
  out += [
    Scenario("preap_auto_speed_tap", car="PREAP", files=PREAP_PEDAL_FILES + (("TeslaPreApAutoSpeed", "1"),), seconds=16.0,
             stalk=((2.0, 3.2, "accel"), (8.0, 8.15, "accel")), **tap_20),
    Scenario("preap_ghost_track_radar_retrofit", car="PREAP", files=PREAP_PEDAL_FILES, v0=10.0, v_set=22.0, seconds=20.0, radar=True,
             cars=(Car(1, 0.0, 0.0, fixed_d=35.0),)),
  ]
  # Pre-AP with the radar retrofit (the matrix above is camera only) on the scenarios where a radar track decides the lead
  for n in ("stopped_lead_50m_from_15ms", "cut_in", "stop_and_go", "radar_priority_late_camera", "hlc_closer_inlane", "lead_two_braking"):
    sc = next(s for s in base if s.name == n)
    out.append(replace(sc, name=f"{n}_preap_radar", car="PREAP", radar=True, files=sc.files + PREAP_PEDAL_FILES))
  # every Pre-AP scenario with a live, calibrated pedal again on the measured regen plant (*_regen); the ideal-decel Pre-AP set
  # above stays as it is, under its old names
  out += [replace(sc, name=f"{sc.name}_regen", plant="preap_regen") for sc in list(out) if sc.car == "PREAP" and sc.preap_pedal_live]
  return {s.name: s for s in out}


def _ap1_shipped_long_params():
  # One legacy Tesla long profile since the Eco+ default change (no per-car helper any more); the AP1 Model S values are the same.
  from openpilot.common.bogpilot_ap1_profile import LEGACY_TESLA_LONG_PROFILE
  return tuple((k, v) for group in LEGACY_TESLA_LONG_PROFILE.values() for k, v in group.items())


SCENARIOS = _scenarios()


def _step_value(points, t, default):
  v = default
  for t0, val in points:
    if t + 1e-9 >= t0:
      v = val
  return v


def _lin(points, t):
  xs = [p[0] for p in points]
  ys = [p[1] for p in points]
  return float(np.interp(t, xs, ys))


class World:
  """Other cars, integrated at the control rate; independent of the ego (so radard can replay from the ego trajectory)."""

  def __init__(self, sc: Scenario):
    self.sc = sc
    self.cars = {c.id: [c.s0, c.v0] for c in sc.cars}

  def step(self, t):
    for c in self.sc.cars:
      st = self.cars[c.id]
      a = _step_value(c.accel, t, 0.0)
      st[1] = max(0.0, st[1] + a * DT_CTRL)
      st[0] += st[1] * DT_CTRL

  def objects(self, t, ego_s):
    out = []
    for c in self.sc.cars:
      s, v = self.cars[c.id]
      a = _step_value(c.accel, t, 0.0) if v > 0.0 else 0.0
      out.append((c, s - ego_s, _lin(c.y, t), v, a))
    return out


def curvature_at(sc: Scenario, s: float) -> float:
  if sc.curve is None:
    return 0.0
  start, k, length = sc.curve
  return k if start <= s < start + length else 0.0


# ---------------------------------------------------------------- hermetic environment

class FakeClock:
  def __init__(self):
    self.t = T0

  def monotonic(self):
    return self.t

  def monotonic_ns(self):
    return int(round(self.t * 1e9))

  def time(self):
    return WALL0 + self.t

  def time_ns(self):
    return int(round((WALL0 + self.t) * 1e9))

  def now_dt(self):
    return datetime.datetime.fromtimestamp(WALL0 + self.t, tz=datetime.UTC)


_REAL_CLOCK_NAMES = ("monotonic", "monotonic_ns", "time", "time_ns")
_REAL_CLOCKS = {id(getattr(time, n)): n for n in _REAL_CLOCK_NAMES}
_AUDIT = {"on": False, "allow": None, "hits": []}


def _audit(event, args):
  if not _AUDIT["on"] or event != "open" or not args:
    return
  path = args[0]
  if isinstance(path, bytes):
    path = path.decode(errors="replace")
  if not isinstance(path, str):
    return
  path = os.path.abspath(path)
  if path.startswith(FORBIDDEN_PREFIXES) and not path.startswith(_AUDIT["allow"]):
    _AUDIT["hits"].append(path)


_AUDIT_INSTALLED = False


def _install_audit():
  global _AUDIT_INSTALLED
  if not _AUDIT_INSTALLED:
    sys.addaudithook(_audit)
    _AUDIT_INSTALLED = True


def _import_stack():
  """Every module the stack can reach, imported up front so their clock defaults and module globals can be pinned."""
  import importlib
  names = [
    "openpilot.selfdrive.controls.radard", "openpilot.selfdrive.controls.lib.longitudinal_planner",
    "openpilot.selfdrive.controls.lib.longcontrol", "openpilot.selfdrive.controls.lib.phase3_speed_control",
    "openpilot.selfdrive.controls.lib.phase3_lanechange", "openpilot.selfdrive.controls.lib.phase3_long_stopping",
    "openpilot.selfdrive.controls.lib.phase3_long_accel", "openpilot.selfdrive.controls.lib.phase3_following",
    "openpilot.selfdrive.controls.lib.bogpilot_csc", "openpilot.selfdrive.controls.lib.bogpilot_radar",
    "openpilot.selfdrive.controls.lib.ap1_curve_speed", "openpilot.selfdrive.controls.lib.radar_priority",
    "openpilot.common.bogpilot_store", "openpilot.common.bogpilot_ram_params", "openpilot.common.bogpilot_onroad_toggles",
    "openpilot.system.bogpilot.osm.consumer", "openpilot.system.bogpilot.osm.memparams", "openpilot.system.bogpilot.osm.mapd_v2",
    "openpilot.system.bogpilot.osm.mapbox",
    "opendbc.car.tesla_ap1.carcontroller", "opendbc.car.tesla_ap1.interface", "opendbc.car.tesla_ap1.lead_side_check",
    "opendbc.car.tesla_ap1.regen_brake", "opendbc.car.tesla_ap1.regen_aware", "opendbc.car.tesla_ap1.ic_lanes",
    "opendbc.car.tesla_ap1.toggles", "opendbc.car.tesla_ap1.ride_height", "opendbc.car.tesla_ap1.trims",
    "opendbc.car.tesla_ap1.cruise_set", "opendbc.car.tesla_ap1.phase3_stalk_controls", "opendbc.car.tesla_ap1.tesla_tuning",
    "opendbc.car.tesla_ap1.preap.params", "opendbc.car.tesla_ap1.preap.calib", "openpilot.selfdrive.controls.lib.csc_platform",
    "opendbc.car.tesla_ap1.preap.carcontroller", "opendbc.car.tesla_ap1.preap.long_controller",
    "opendbc.car.tesla_ap1.preap.virtual_das", "opendbc.car.tesla_ap1.preap.pedal_controller",
  ]
  for n in names:
    importlib.import_module(n)


def _stack_modules():
  return [m for name, m in list(sys.modules.items())
          if isinstance(m, types.ModuleType) and name.startswith(("openpilot.", "opendbc.")) and ".tests." not in name]


def _clock_patches(clock: FakeClock):
  """(target, attr, fake) for every real clock bound as a module global or a default argument in the stack."""
  fakes = {"monotonic": clock.monotonic, "monotonic_ns": clock.monotonic_ns, "time": clock.time, "time_ns": clock.time_ns}
  out = [(time, n, fakes[n]) for n in _REAL_CLOCK_NAMES]

  def fix_defaults(fn):
    fn = getattr(fn, "__func__", fn)
    if not isinstance(fn, types.FunctionType):
      return
    d = fn.__defaults__
    if d:
      new = tuple(_fake_default(v, fakes, clock) for v in d)
      if any(a is not b for a, b in zip(new, d, strict=True)):
        out.append((fn, "__defaults__", new))
    kd = fn.__kwdefaults__
    if kd:
      new_kd = {k: _fake_default(v, fakes, clock) for k, v in kd.items()}
      if any(new_kd[k] is not kd[k] for k in kd):
        out.append((fn, "__kwdefaults__", new_kd))

  for mod in _stack_modules():
    for name, val in list(vars(mod).items()):
      if id(val) in _REAL_CLOCKS and val is getattr(time, _REAL_CLOCKS[id(val)]):
        out.append((mod, name, fakes[_REAL_CLOCKS[id(val)]]))
      elif isinstance(val, types.FunctionType) and val.__module__ == mod.__name__:
        fix_defaults(val)
      elif isinstance(val, type) and val.__module__ == mod.__name__:
        for attr in vars(val).values():
          fix_defaults(attr)
  return out


def _fake_default(v, fakes, clock):
  if id(v) in _REAL_CLOCKS and v is getattr(time, _REAL_CLOCKS[id(v)]):
    return fakes[_REAL_CLOCKS[id(v)]]
  if isinstance(v, types.FunctionType) and v.__name__ == "<lambda>" and "datetime" in v.__code__.co_names:
    return clock.now_dt
  return v


def _real_clocks_left(roots):
  """Paths to any real clock still reachable from the stack objects after a run (must be empty)."""
  seen, hits = set(), []
  stack = [(r, n) for n, r in roots.items()]
  while stack:
    obj, path = stack.pop()
    if id(obj) in seen:
      continue
    seen.add(id(obj))
    if id(obj) in _REAL_CLOCKS and obj is getattr(time, _REAL_CLOCKS[id(obj)]):
      hits.append(path)
      continue
    if isinstance(obj, dict):
      stack += [(v, f"{path}[{k!r}]") for k, v in obj.items()]
    elif isinstance(obj, (list, tuple, set, deque)):
      stack += [(v, f"{path}[{i}]") for i, v in enumerate(obj)]
    elif type(obj).__module__.startswith(("openpilot.", "opendbc.")) and hasattr(obj, "__dict__"):
      stack += [(v, f"{path}.{k}") for k, v in vars(obj).items()]
  return hits


@contextlib.contextmanager
def hermetic(params=(), files=()):
  """Fresh Params / BogPilot file store / RAM store under a temp dir, fake clocks, and the open() audit."""
  _install_audit()
  _import_stack()
  from openpilot.common import bogpilot_ram_params, bogpilot_store
  from openpilot.common.swaglog import cloudlog
  from openpilot.system.bogpilot.osm import memparams
  from opendbc.car.tesla_ap1 import (cruise_set, ic_lanes, lead_side_check, phase3_stalk_controls, regen_aware, regen_brake,
                                     ride_height, tesla_tuning, toggles, trims)
  from opendbc.car.tesla_ap1.preap import long_controller as preap_long, params as preap_params, pedal_controller, virtual_das
  # long_smooth freezes its TeslaTuning constants when it is imported: they must be the shipped ones (no saved rows found then)
  assert not tesla_tuning._cache, f"TeslaTuning rows were read at import (set BOGPILOT_PARAMS_DIR first): {tesla_tuning._cache}"
  clock = FakeClock()
  errors = []
  with tempfile.TemporaryDirectory(prefix="golden_replay_") as tmp, contextlib.ExitStack() as es:
    root = Path(tmp).resolve()
    dirs = {k: root / k for k in ("params", "bp", "ram", "mem")}
    for d in dirs.values():
      d.mkdir()
    bp = dirs["bp"]
    es.enter_context(mock.patch.dict(os.environ, {"PARAMS_ROOT": str(dirs["params"]), "BOGPILOT_PARAMS_DIR": str(bp)}))
    for target, attr, value in (
      (bogpilot_store, "_store", None),
      (bogpilot_ram_params, "RAM_ROOT", dirs["ram"]),
      (memparams, "MEM_ROOT", dirs["mem"]), (memparams, "PERSIST_ROOT", dirs["params"] / "d"),
      (lead_side_check, "_side_check_path", bp / lead_side_check.SIDE_CHECK_KEY),
      (lead_side_check, "SIDE_CHECK_PATH", bp / lead_side_check.SIDE_CHECK_KEY),
      (regen_brake, "REGEN_COMFORT_DIR", bp), (regen_brake, "_regen_comfort_path", bp / "RegenComfortBrake"), (regen_brake, "_legacy_regen_aware_path", bp / "RegenAwareStop"),
      (ic_lanes, "ICLANES_PATH", bp / "ICLanes"), (toggles, "IC_INTEGRATION_DIR", bp), (ride_height, "PARAMS_DIR", bp),
      (trims, "TRIM_PATH", bp / "TeslaTrim"), (trims, "DETECTED_PATH", bp / "TeslaTrimDetected"),
      (cruise_set, "CRUISE_SET_SCALE_FIX_PATH", bp / "TeslaCruiseSetScaleFix"),
      (phase3_stalk_controls, "CONFIG_PATH", bp / "StalkControls.json"),
      (preap_params, "PARAMS_DIR", bp), (preap_params, "_params_dir", bp),
      (preap_long, "PERSONALITY_PATHS", (bp / "LongitudinalPersonality", dirs["params"] / "d" / "LongitudinalPersonality")),
      (virtual_das, "FF_TABLE_PATH", str(bp / "vdas_ff_table.json")),
      # the zero-torque learner is a module singleton: a fresh one per run, so a run never sees an earlier run's learning
      (pedal_controller, "_zero_torque", pedal_controller.PedalZeroTorque()),
    ):
      if hasattr(target, attr):
        es.enter_context(mock.patch.object(target, attr, value))
    # default arguments that captured the real store roots at import
    es.enter_context(mock.patch.object(bogpilot_ram_params.RamParams.__init__, "__defaults__", (dirs["ram"],)))
    es.enter_context(mock.patch.object(memparams.MemParams.__init__, "__defaults__", (dirs["mem"], None)))
    es.enter_context(mock.patch.object(virtual_das.FeedforwardModel.__init__, "__defaults__", (str(bp / "vdas_ff_table.json"),)))
    for target, attr, value in _clock_patches(clock):
      es.enter_context(mock.patch.object(target, attr, value))

    def record_exception(msg, *args, **kwargs):
      errors.append(msg % args if args else str(msg))
    es.enter_context(mock.patch.object(cloudlog, "exception", record_exception))
    # the pedal path reports its fallbacks (command failed, acquisition failed) on its own logger
    es.enter_context(mock.patch.object(preap_long._log, "exception", record_exception))
    es.enter_context(mock.patch.object(preap_long._log, "error", record_exception))
    store = bogpilot_store.ParamStore()
    for key, value in params:
      assert store.put(key, value, block=True), key
    for name, text in files:
      (bp / name).write_text(text)
    _AUDIT.update(on=True, allow=(str(root), REPO_ROOT), hits=[])
    try:
      yield NS(clock=clock, root=root, bp=bp, errors=errors)
    finally:
      _AUDIT["on"] = False
    hits = sorted(set(_AUDIT["hits"]))
    assert not hits, f"the stack opened files outside the temp dir: {hits}"
    assert not errors, f"the stack logged exceptions (a fallback path ran): {errors}"


# ---------------------------------------------------------------- stack

def car_params(sc: Scenario):
  """CarParams for the scenario's car with openpilot longitudinal (Pre-AP: pedal long, openpilot owns the engage state)."""
  from opendbc.car.tesla_ap1.interface import CarInterface
  cp = CarInterface.get_non_essential_params(CARS[sc.car])
  cp.openpilotLongitudinalControl = True
  if sc.car == "PREAP":
    cp.pcmCruise = False
    cp.radarUnavailable = not sc.has_radar
  return cp


def make_radard(CP, env):
  """radard.main()'s RadarD, with its setting files read from the temp dir and without the fail-closed fallbacks."""
  from openpilot.common.bogpilot_store import ParamStore
  from openpilot.selfdrive.controls import radard
  from openpilot.selfdrive.controls.lib.phase3_following import FollowingToggles, lead_detection_threshold
  from openpilot.selfdrive.controls.lib.phase3_lanechange import LaneChangeSettingsReader
  from openpilot.selfdrive.controls.lib.phase3_long_stopping import LongStoppingRuntime
  from openpilot.selfdrive.controls.lib.radar_priority import radar_priority_enabled
  from opendbc.car.tesla_ap1.lead_side_check import side_check_active
  from opendbc.car.tesla_ap1.values import is_preap
  op_long = bool(CP.openpilotLongitudinalControl)
  return radard.RadarD(
    CP.radarDelay, ap1_lead_filter=radard.ap1_lead_filter_platform(CP.carFingerprint, op_long),
    stopping_runtime=LongStoppingRuntime(ParamStore(cache_ttl=1.0), CP),
    lane_change_settings=LaneChangeSettingsReader(CP=CP),
    lead_threshold=lead_detection_threshold(FollowingToggles.read(ParamStore(), CP)),
    preap=is_preap(CP.carFingerprint),
    vision_only_gate=radard.vision_only_gate_platform(CP.carFingerprint, op_long),
    side_check=side_check_active(CP.carFingerprint, op_long),
    radar_only_lead=radard.radar_only_lead_enabled(CP.carFingerprint, op_long, path=str(env.bp / "RadarOnlyCloseLead")),
    radar_priority=radar_priority_enabled(CP.carFingerprint, op_long, path=str(env.bp / "RadarPriorityLead")))


class SM:
  """SubMaster double: the planner/radard read sm[...], logMonoTime, alive, valid, seen, recv_frame, all_checks()."""

  def __init__(self, services):
    self.services = list(services)
    self.data = {}
    self.logMonoTime = dict.fromkeys(self.services, 0)
    self.alive = dict.fromkeys(self.services, True)
    self.valid = dict.fromkeys(self.services, True)
    self.seen = dict.fromkeys(self.services, False)
    self.updated = dict.fromkeys(self.services, False)
    self.recv_frame = dict.fromkeys(self.services, 0)
    self.frame = 0

  def feed(self, msgs, mono_ns, frame):
    self.frame = frame
    for k in self.services:
      self.data[k] = msgs[k]
      self.logMonoTime[k] = mono_ns
      self.seen[k] = self.updated[k] = True
      self.recv_frame[k] = frame

  def __getitem__(self, k):
    return self.data[k]

  def all_checks(self, services=None):
    return True

  def all_alive(self, services=None):
    return True

  def all_valid(self, services=None):
    return True


class FakePM:
  def __init__(self):
    self.sent = {}

  def send(self, name, msg):
    self.sent[name] = msg


def build_inputs(sc: Scenario, t: float, ego_s: float, v_ego: float, a_ego: float, objects, long_state, CP):
  """Synthetic messages for one 20 Hz tick. The model and radar parts depend only on (t, ego_s, v_ego) and the world."""
  import openpilot.cereal.messaging as messaging
  from openpilot.cereal import log
  from opendbc.car.structs import car
  from openpilot.selfdrive.modeld.constants import ModelConstants
  T = np.array(ModelConstants.T_IDXS)
  X = np.array(ModelConstants.X_IDXS)
  LT = np.array(ModelConstants.LEAD_T_IDXS)

  objects = [(o[0], o[0].fixed_d, o[2], max(v_ego, 0.0), 0.0) if o[0].fixed_d is not None else o for o in objects]
  in_path = sorted([o for o in objects if abs(o[2]) < IN_PATH_Y_M and o[1] > 0.0], key=lambda o: o[1])
  # where the model stops: the stop line, or a stopped car in our lane
  stops = []
  if sc.stop_line is not None and sc.stop_line - ego_s > 0.0:
    stops.append(sc.stop_line - ego_s)
  stops += [d for s_from, s_to, d in sc.phantom_stops if s_from <= ego_s < s_to]
  stops += [o[1] - 4.0 for o in in_path if o[3] < 1.0]
  v_now = max(v_ego, 0.0)
  stop_d = min(stops) if stops else None
  a_stop = 0.0
  if stop_d is not None:
    d_eff = max(stop_d, 0.5)
    a_stop = v_now * v_now / (2.0 * d_eff)
    if v_now * T[-1] < stop_d or a_stop < 0.3:
      stop_d, a_stop = None, 0.0
  launch = sc.model_launch and stop_d is None and not any(o[3] < 1.0 for o in in_path)
  if launch:
    # nothing blocks the path: the model plans a gentle pull away to the set speed (or the speed of the car in front)
    v_goal = min(sc.v_set, max(in_path[0][3], v_now)) if in_path else sc.v_set
    v_model = np.minimum(v_now + 1.0 * T, max(v_goal, v_now))
    x_model = np.concatenate([[0.0], np.cumsum((v_model[:-1] + v_model[1:]) / 2.0 * np.diff(T))])
  elif stop_d is None:
    v_model = np.full(len(T), v_now)
    x_model = v_now * T
  else:
    t_stop = v_now / a_stop if a_stop > 0 else 0.0
    tt = np.minimum(T, t_stop)
    v_model = np.maximum(v_now - a_stop * T, 0.0)
    x_model = v_now * tt - 0.5 * a_stop * tt * tt
  ks = np.array([curvature_at(sc, ego_s + float(x)) for x in x_model])

  e2e = 0.0
  if stop_d is not None:
    e2e = -a_stop
  if in_path:
    o = in_path[0]
    closing = v_now - o[3]
    if closing > 0.0:
      e2e = min(e2e, -closing * closing / (2.0 * max(o[1] - 6.0, 1.0)))
  if launch and v_model[-1] > v_now:
    e2e = 1.0
  e2e = float(np.clip(e2e, -3.5, 2.0))

  model = messaging.new_message('modelV2')
  m = model.modelV2
  m.position.x = [float(v) for v in x_model]
  m.position.y = [0.0] * len(T)
  m.position.t = [float(v) for v in T]
  m.velocity.x = [float(v) for v in v_model]
  m.velocity.t = [float(v) for v in T]
  m.acceleration.x = [float(-a_stop if (stop_d is not None and v > 0.0) else (1.0 if launch else 0.0)) for v in v_model]
  m.orientationRate.z = [float(k * v) for k, v in zip(ks, v_model, strict=True)]
  m.orientationRate.t = [float(v) for v in T]
  m.action.desiredAcceleration = e2e
  m.action.shouldStop = bool(stop_d is not None and v_now < 0.3 and stop_d < 8.0)
  m.meta.disengagePredictions.gasPressProbs = [1.0] * 6
  lines = m.init('laneLines', 4)
  for line, y in zip(lines, LANE_Y, strict=True):
    line.x = [float(v) for v in X]
    line.y = [float(-y)] * len(X)
    line.t = [float(v) for v in T]
  m.laneLineProbs = [0.9] * 4
  edges = m.init('roadEdges', 2)
  for edge, y in zip(edges, ROAD_EDGE_Y, strict=True):
    edge.x = [float(v) for v in X]
    edge.y = [float(-y)] * len(X)
  lc = sc.lane_change is not None and sc.lane_change[0] <= t + 1e-9 < sc.lane_change[1]
  if lc:
    m.meta.laneChangeState = log.LaneChangeState.laneChangeStarting
    m.meta.laneChangeDirection = log.LaneChangeDirection.left
  leads = m.init('leadsV3', 2)
  cams = [o for o in in_path if o[1] < CAMERA_RANGE_M]
  for i, lead in enumerate(leads):
    lead.t = [float(v) for v in LT]
    if i < len(cams):
      c, d, y, v, a = cams[i]
      prob = 0.9 if c.cam is None else float(_step_value(c.cam, t, 0.0))
      vk = np.maximum(v + a * LT, 0.0)
      xk = d + RADAR_TO_CAMERA + np.cumsum(np.concatenate([[0.0], np.diff(LT) * ((vk[:-1] + vk[1:]) / 2 - v_now)]))
      lead.prob = prob
      lead.x = [float(val) for val in xk]
      lead.y = [float(-y)] * len(LT)
      lead.v = [float(val) for val in vk]
      lead.a = [float(a)] * len(LT)
    else:
      lead.prob = 0.0
      lead.x = [0.0] * len(LT)
      lead.y = [0.0] * len(LT)
      lead.v = [0.0] * len(LT)
      lead.a = [0.0] * len(LT)
    lead.xStd = [1.0] * len(LT)
    lead.yStd = [0.5] * len(LT)
    lead.vStd = [1.0] * len(LT)
    lead.aStd = [0.5] * len(LT)

  rt = messaging.new_message('radarTracks').radarTracks
  pts = [o for o in objects if 0.5 < o[1] < RADAR_RANGE_M and abs(o[2]) < 10.0] if sc.has_radar else []
  points = rt.init('points', len(pts))
  for p, (c, d, y, v, _) in zip(points, pts, strict=True):
    p.trackId = c.id
    p.dRel = float(d)
    p.yRel = float(y)
    p.vRel = float(v - v_now)

  k_now = curvature_at(sc, ego_s)
  cs = messaging.new_message('carState').carState
  cs.vEgo = float(v_ego)
  cs.vEgoRaw = float(v_ego)
  cs.aEgo = float(a_ego)
  cs.vCruise = float(sc.v_set * 3.6)
  cs.vCruiseCluster = float(sc.v_set * 3.6)
  cs.standstill = v_ego < 0.01
  cs.leftBlinker = lc
  cs.canValid = True
  cs.gearShifter = car.CarState.GearShifter.drive
  cruise_off = sc.window(sc.cruise_off, t) is not None
  cs.cruiseState.enabled = not cruise_off
  cs.cruiseState.available = True
  cs.steeringAngleDeg = float(-math.degrees(k_now * CP.steerRatio * CP.wheelbase))
  cs.vEgoCluster = float(v_ego)
  gas = sc.window(sc.gas, t)
  cs.gasPressed = gas is not None
  press = sc.window(sc.stalk, t)
  bp = cs.bogpilot
  bp.accelPressed = press is not None and press[2] == "accel"
  bp.decelPressed = press is not None and press[2] == "decel"
  bp.resumePressed = press is not None and press[2] == "resume"
  bp.dashboardSpeedLimit = float(sc.dash_limit)
  if sc.car == "PREAP":
    bp.preapPedalDetected = sc.preap_pedal_live
    bp.preapPedalCalibrated = sc.preap_pedal_live
    bp.preapPedalUnavailable = not sc.preap_pedal_live
    bp.preapFsmMode = 4   # FULL: steering and speed control

  ctrl = messaging.new_message('controlsState').controlsState
  ctrl.longControlState = long_state
  ctrl.curvature = float(k_now)
  ctrl.forceDecel = bool(sc.force_decel_t is not None and t + 1e-9 >= sc.force_decel_t)
  ss = messaging.new_message('selfdriveState').selfdriveState
  ss.enabled = not cruise_off
  ss.active = not cruise_off
  ss.experimentalMode = bool(sc.experimental or sc.window(sc.experimental_windows, t) is not None)
  ss.personality = log.LongitudinalPersonality.standard
  cc = messaging.new_message('carControl').carControl
  cc.enabled = not cruise_off
  cc.latActive = not cruise_off
  cc.longActive = gas is None and not cruise_off
  cc.orientationNED = [0.0, 0.0, 0.0]
  vp = messaging.new_message('vehicleParameters').vehicleParameters
  return {'modelV2': m, 'radarTracks': rt, 'carState': cs, 'controlsState': ctrl, 'selfdriveState': ss,
          'carControl': cc, 'vehicleParameters': vp}


def _enum_int(x):
  raw = getattr(x, "raw", None)
  return int(raw) if raw is not None else int(x)


def _lead_record(lead):
  return {f: (bool(getattr(lead, f)) if f in ("present", "radar") else
              int(getattr(lead, f)) if f == "radarTrackId" else float(getattr(lead, f))) for f in LEAD_FIELDS}


def _radar_state_from(rec, i):
  from openpilot.cereal import log
  rs = log.RadarState.new_message()
  for side in ("leadOne", "leadTwo"):
    lead = getattr(rs, side)
    for f in LEAD_FIELDS:
      setattr(lead, f, rec[f"{side}.{f}"][i])
  return rs


class Recorder:
  def __init__(self):
    self.ch = {"inputs": {}, "radar": {}, "plan": {}, "bp": {}, "ctrl": {}}

  def add(self, channel, values):
    col = self.ch.setdefault(channel, {})   # "plant" only on the regen plant, so ideal-plant records keep their five channels
    for k, v in values.items():
      col.setdefault(k, []).append(v)


def _can_tuple(m):
  return (m.address, m.dat) if hasattr(m, "address") else (m[0], m[1])


PEDAL_ZERO_TORQUE_DI = 10.0   # plant stand-in: the motor torque the car reports is zero at this pedal DI
PEDAL_TORQUE_PER_DI = 3.0


class PreApCS:
  """Pre-AP CarState double for PreApCarController: engaged in FULL (double pull done) with a live, calibrated Comma Pedal.

  The pedal follows the last command (interceptor reading = commanded DI) and reports a counter that advances every
  GAS_SENSOR frame; the motor torque level is linear in the pedal DI around PEDAL_ZERO_TORQUE_DI (so the zero-torque learner
  runs). Brake, door, gear, EPAS and stalk inputs are idle. pedal_live False: no pedal heard (nothing is commanded)."""

  def __init__(self, pedal_live):
    from opendbc.car.tesla_ap1.preap.engagement import Mode
    self.hands_on_level = 0
    self.eac_status = "EAC_ACTIVE"
    self.steer_warning = "EAC_ERROR_IDLE"
    self.eac_fault = False
    self.preap_epas_refusing = False
    self.preap_pedal_detected = bool(pedal_live)
    self.preap_pedal_raw = None
    self.di_gas = 0.0
    self.pedal_bus = 2
    self.preap_pedal_bus_ok = True
    self.preap_fsm_mode = int(Mode.FULL)
    self.real_brake_pressed = False
    self.preap_panda_gas_pressed = False
    self.preap_gas_clear_updates = 100
    self.preap_standstill_hold = False
    self.cruise_buttons = 0
    self.prev_cruise_buttons = 0
    self.preap_di_cc_engaged = False
    self.preap_link = None
    self.msg_stw_actn_req = None
    self.pedal_interceptor_value = 0.0
    self.pedal = NS(available=bool(pedal_live), timeout=not pedal_live, interceptor_state=0, idx=0, torque_level=0.0,
                    interceptor_value=0.0, interceptor_value2=0.0)
    self.vdas_limited_accel = 0.0
    self.pedal_command_di = 0.0
    self.pedal_authority_state = 0
    self.pedal_brake_required = False
    self.out = None

  def step(self, frame, v, a, gas):
    from opendbc.car import structs
    di = float(self.pedal_command_di)
    self.pedal_interceptor_value = di
    if frame % 2 == 0 and self.pedal.available:
      self.pedal.idx = (self.pedal.idx + 1) % 16
      self.pedal.interceptor_value = self.pedal.interceptor_value2 = di
      self.pedal.torque_level = float(np.clip(PEDAL_TORQUE_PER_DI * (di - PEDAL_ZERO_TORQUE_DI), -100.0, 100.0))
    self.out = NS(steeringAngleDeg=0.0, vEgo=v, vEgoRaw=v, aEgo=a, gasPressed=bool(gas), standstill=v < 0.01, steeringTorque=0.0,
                  steeringRateDeg=0.0, gearShifter=structs.CarState.GearShifter.drive)


def run_scenario(sc: Scenario, pinned_radar=None, observer=None):
  """Closed loop through radard, the planner, LongControl and the CarController. pinned_radar: the golden 'radar' channel,
  fed to the planner instead of the live radard output (radard is then not run). observer(tick, planner, radard, sm, plan):
  called after each planner update, read only (the stage record tests)."""
  from opendbc.car import structs
  from opendbc.car.tesla_ap1.carcontroller import CarController
  from opendbc.car.tesla_ap1.preap.carcontroller import PreApCarController
  from opendbc.car.tesla_ap1.interface import CarInterface
  from opendbc.car.tesla_ap1.values import DBC
  from opendbc.car.tesla_ap1.tests.ap1_harness import decode
  from openpilot.common.realtime import DT_MDL
  from openpilot.selfdrive.controls.lib.longcontrol import LongControl
  from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
  assert abs(DT_MDL - CTRL_PER_TICK * DT_CTRL) < 1e-12

  rec = Recorder()
  with hermetic(sc.params, sc.files) as env:
    CP = car_params(sc)
    rd = None if pinned_radar is not None else make_radard(CP, env)
    planner = LongitudinalPlanner(CP, init_v=sc.v0, init_a=sc.a0)
    loc = LongControl(CP)
    preap = sc.car == "PREAP"
    if preap:
      ctl = PreApCarController(DBC[CP.carFingerprint], CP)
      pcs = PreApCS(sc.preap_pedal_live)
    else:
      ctl = CarController(DBC[CP.carFingerprint], CP)
      ctl.cluster = None   # cluster frames are display only and never read by the actuator plan
    world = World(sc)
    rd_sm = SM(['modelV2', 'carState', 'radarTracks'])
    pl_sm = SM(['carControl', 'carState', 'controlsState', 'vehicleParameters', 'radarState', 'modelV2', 'selfdriveState'])
    pm = FakePM()
    v, a, ego_s = sc.v0, sc.a0, 0.0
    assert sc.plant == "ideal" or preap, "the regen plant is a Pre-AP plant"
    plant = RegenPlant(sc.plant, sc.a0) if sc.plant != "ideal" else None
    a_target, should_stop, fcw = 0.0, False, False
    n_frames = int(round(sc.seconds / DT_CTRL))
    FCW = structs.CarControl.HUDControl.VisualAlert.fcw
    for f in range(n_frames):
      t = f * DT_CTRL
      env.clock.t = T0 + t
      if f % CTRL_PER_TICK == 0:
        tick = f // CTRL_PER_TICK
        msgs = build_inputs(sc, t, ego_s, v, a, world.objects(t, ego_s), loc.long_control_state, CP)
        mono = int(round((T0 + t) * 1e9))
        rec.add("inputs", {"ego_s": float(ego_s), "v_ego": float(v)})
        if pinned_radar is None:
          rd_sm.feed(msgs, mono, tick + 1)
          rd.update(rd_sm, msgs['radarTracks'], traffic_mode=False)
          radar_state = rd.radar_state
        else:
          radar_state = _radar_state_from(pinned_radar, tick)
        rec.add("radar", {f"{side}.{k}": val for side in ("leadOne", "leadTwo")
                          for k, val in _lead_record(getattr(radar_state, side)).items()})
        msgs['radarState'] = radar_state
        pl_sm.feed(msgs, mono, tick + 1)
        planner.update(pl_sm)
        planner.publish(pl_sm, pm)
        planner.publish_bogpilot_plan(pm)
        lp = pm.sent['longitudinalPlan'].longitudinalPlan
        pl_sm.msgs = msgs
        if observer is not None:
          observer(tick, planner, rd, pl_sm, lp)
        a_target, should_stop, fcw, has_lead = float(lp.aTarget), bool(lp.shouldStop), bool(lp.fcw), bool(lp.hasLead)
        rec.add("plan", {"aTarget": a_target, "shouldStop": should_stop, "source": _enum_int(lp.longitudinalPlanSource),
                         "fcw": fcw, "allowThrottle": bool(lp.allowThrottle), "hasLead": bool(lp.hasLead)})
        bp_msg = pm.sent['bogpilotPlan']
        bp = bp_msg.bogpilotPlan.to_dict()
        bp["valid"] = bool(bp_msg.valid)
        rec.add("bp", bp)

      # controlsd: LongControl, then the car controller (100 Hz)
      gas = sc.window(sc.gas, t)
      cruise_off = sc.window(sc.cruise_off, t) is not None
      long_active = gas is None and not cruise_off
      lc_cs = NS(brakePressed=False, cruiseState=NS(standstill=False), aEgo=a, vEgo=v)
      if not long_active:
        loc.reset()
      accel = float(loc.update(long_active, lc_cs, a_target, should_stop, CarInterface.get_pid_accel_limits(CP, v, sc.v_set)))
      CC = structs.CarControl()
      CC.enabled = not cruise_off
      CC.latActive = not cruise_off
      CC.longActive = long_active
      CC.actuators.accel = accel
      CC.actuators.longControlState = loc.long_control_state
      CC.hudControl.leadVisible = has_lead
      if fcw:
        CC.hudControl.visualAlert = FCW
      cs = NS(out=NS(steeringAngleDeg=0.0, vEgo=v, vEgoRaw=v, gasPressed=gas is not None, standstill=v < 0.01, aEgo=a,
                     steeringTorque=0.0, steeringRateDeg=0.0, gearShifter=structs.CarState.GearShifter.drive),
              steer_warning="EAC_ERROR_IDLE", hands_on_level=0, eac_fault=False, eac_status="EAC_ACTIVE", acc_state=4,
              das_control_counters=deque([f % 8]), msg_stw_actn_req={}, cluster_stock={}, stock_steer_counters=(),
              stock_ap_active=False)
      if preap:
        CC.hudControl.setSpeed = float(bp["vCruise"])
        pcs.step(f, v, a, gas is not None)
        _, can = ctl.update(CC.as_reader() if hasattr(CC, "as_reader") else CC, pcs, int(round((T0 + t) * 1e9)))
        pedal = [bytes(m[1]) for m in map(_can_tuple, can) if m[0] == 0x551]
        pvals = decode(0x551, pedal[0])[1] if pedal else {}
        enabled = bool(pvals.get("ENABLE", 0))
        # the plant follows the VirtualDAS jerk-limited accel while the pedal is commanding, else LongControl (see PreApCS)
        cc_accel = float(pcs.vdas_limited_accel) if enabled else accel
        rec.add("ctrl", {"loc_accel": accel, "loc_state": _enum_int(loc.long_control_state), "cc_accel": cc_accel,
                         "pedal": pedal[0].hex() if pedal else "", "pedalCmd": float(pvals.get("GAS_COMMAND", math.nan)),
                         "pedalEnable": enabled, "vdasAccel": float(pcs.vdas_limited_accel), "pedalDi": float(pcs.pedal_command_di),
                         "authority": int(pcs.pedal_authority_state), "brakeRequired": bool(pcs.pedal_brake_required)})
      else:
        out, can = ctl.update(CC.as_reader() if hasattr(CC, "as_reader") else CC, cs, int(round((T0 + t) * 1e9)))
        cc_accel = float(out.accel)
        das = [bytes(m[1]) for m in can if m[0] == 0x2b9]
        das_hex = das[0].hex() if das else ""
        vals = decode(0x2b9, das[0])[1] if das else {}
        rec.add("ctrl", {"loc_accel": accel, "loc_state": _enum_int(loc.long_control_state), "cc_accel": cc_accel, "das": das_hex,
                         "accelMin": float(vals.get("DAS_accelMin", math.nan)), "accelMax": float(vals.get("DAS_accelMax", math.nan)),
                         "jerkMin": float(vals.get("DAS_jerkMin", math.nan)), "jerkMax": float(vals.get("DAS_jerkMax", math.nan))})

      # plant and world
      sent = cc_accel if long_active else (float(gas[2]) if gas is not None else 0.0)
      if plant is None:
        a += (sent - a) * DT_CTRL / TAU
      else:
        a = plant.step(sent, a, v)
        rec.add("plant", {"requested": sent, "regenFloor": plant.floor, "delivered": plant.target})
      v = max(0.0, v + a * DT_CTRL)
      if v == 0.0:
        a = min(a, 0.0)
      ego_s += v * DT_CTRL
      world.step(t)
    left = _real_clocks_left({"planner": planner, "radard": rd, "longcontrol": loc, "carcontroller": ctl})
    assert not left, f"real clocks still reachable from the stack: {left}"
  return {"schema": SCHEMA, "scenario": sc.name, "ticks": len(rec.ch["plan"]["aTarget"]), "frames": n_frames, **rec.ch}


def run_radard_replay(sc: Scenario, inputs):
  """radard alone on the golden ego trajectory (ego distance and speed per tick); same synthetic model and radar inputs."""
  from openpilot.selfdrive.controls.lib.longcontrol import LongCtrlState
  rec = Recorder()
  with hermetic(sc.params, sc.files) as env:
    CP = car_params(sc)
    rd = make_radard(CP, env)
    world = World(sc)
    sm = SM(['modelV2', 'carState', 'radarTracks'])
    n_frames = int(round(sc.seconds / DT_CTRL))
    for f in range(n_frames):
      t = f * DT_CTRL
      env.clock.t = T0 + t
      if f % CTRL_PER_TICK == 0:
        tick = f // CTRL_PER_TICK
        ego_s, v = inputs["ego_s"][tick], inputs["v_ego"][tick]
        msgs = build_inputs(sc, t, ego_s, v, 0.0, world.objects(t, ego_s), LongCtrlState.pid, CP)
        sm.feed(msgs, int(round((T0 + t) * 1e9)), tick + 1)
        rd.update(sm, msgs['radarTracks'], traffic_mode=False)
        rec.add("radar", {f"{side}.{k}": val for side in ("leadOne", "leadTwo")
                          for k, val in _lead_record(getattr(rd.radar_state, side)).items()})
      world.step(t)
    left = _real_clocks_left({"radard": rd})
    assert not left, f"real clocks still reachable from radard: {left}"
  return {"radar": rec.ch["radar"]}


# ---------------------------------------------------------------- golden files

def canonical(obj) -> bytes:
  return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=True).encode()


def golden_path(name):
  return FIXTURE_DIR / f"{name}.json.xz"


def save_golden(rec):
  FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
  golden_path(rec["scenario"]).write_bytes(lzma.compress(canonical(rec), preset=9 | lzma.PRESET_EXTREME))


def load_golden(name):
  return json.loads(lzma.decompress(golden_path(name).read_bytes()))


def diff_channels(golden, fresh, channels):
  """[] when every listed channel is bit-identical, else readable first differences."""
  out = []
  for ch in channels:
    g, n = golden.get(ch, {}), fresh.get(ch, {})
    if canonical(g) == canonical(n):
      continue
    for key in sorted(set(g) | set(n)):
      gv, nv = g.get(key), n.get(key)
      if canonical(gv) == canonical(nv):
        continue
      if gv is None or nv is None:
        out.append(f"{ch}.{key}: present only in {'fresh' if gv is None else 'golden'}")
        continue
      idx = next((i for i, (a, b) in enumerate(zip(gv, nv, strict=False)) if canonical(a) != canonical(b)), min(len(gv), len(nv)))
      unit = "frame" if ch == "ctrl" else "tick"
      ga = gv[idx] if idx < len(gv) else "<end>"
      na = nv[idx] if idx < len(nv) else "<end>"
      out.append(f"{ch}.{key}: first difference at {unit} {idx}: golden {ga!r} != fresh {na!r} (lengths {len(gv)}/{len(nv)})")
  return out


def digest(rec) -> str:
  return hashlib.sha256(canonical(rec)).hexdigest()


def summary(rec) -> str:
  p, r, c, i, b = rec["plan"], rec["radar"], rec["ctrl"], rec["inputs"], rec["bp"]
  a = p["aTarget"]
  lead = r["leadOne.present"]
  rp = sum(1 for pr, m in zip(lead, r["leadOne.modelProb"], strict=True) if pr and abs(m - 0.001) < 1e-6)
  src = sorted(set(p["source"]))
  first_lead = next((k for k, x in enumerate(lead) if x), None)
  parts = [
    f"ticks={rec['ticks']} frames={rec['frames']} v0={i['v_ego'][0]:.1f} v_end={i['v_ego'][-1]:.2f} s_end={i['ego_s'][-1]:.1f}",
    f"a=[{min(a):.2f},{max(a):.2f}] shouldStop={sum(p['shouldStop'])} fcw={sum(p['fcw'])} sources={src}",
    f"lead1_ticks={sum(lead)} first_lead_tick={first_lead} rp_ticks={rp} lead2_ticks={sum(r['leadTwo.present'])}",
    f"cc=[{min(c['cc_accel']):.2f},{max(c['cc_accel']):.2f}] das={sum(1 for d in c.get('das', []) if d)}",
    f"pedalOn={sum(c.get('pedalEnable', []))}",
    f"forcingStop={sum(b.get('forcingStop', []) or [0])} redLight={sum(b.get('redLight', []) or [0])}",
    f"cscCtl={sum(b.get('cscControllingSpeed', []) or [0])} vCruise=[{min(b['vCruise']):.2f},{max(b['vCruise']):.2f}]",
    f"slcOverridden=[{min(b['slcOverriddenSpeed']):.2f},{max(b['slcOverriddenSpeed']):.2f}] exp={sum(b['experimentalMode'])}",
  ]
  return " ".join(parts)


def main(argv=None):
  ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
  ap.add_argument("--update", action="store_true", help="regenerate the golden files")
  ap.add_argument("--determinism", action="store_true", help="3 in-process runs plus one fresh process, identical bytes")
  ap.add_argument("--digest", action="store_true", help="print the sha256 of each fresh closed-loop run")
  ap.add_argument("--summary", action="store_true", help="print a short per-scenario summary of a fresh run")
  ap.add_argument("names", nargs="*")
  args = ap.parse_args(argv)
  names = args.names or list(SCENARIOS)
  rc = 0
  for name in names:
    sc = SCENARIOS[name]
    if args.update:
      rec = run_scenario(sc)
      save_golden(rec)
      print(f"{name}: ticks={rec['ticks']} frames={rec['frames']} bytes={golden_path(name).stat().st_size} sha256={digest(rec)}")
    elif args.summary:
      rec = run_scenario(sc)
      print(f"{name}: {summary(rec)}", flush=True)
    elif args.digest:
      print(f"{name} {digest(run_scenario(sc))}", flush=True)
    elif args.determinism:
      runs = [digest(run_scenario(sc)) for _ in range(3)]
      fresh = subprocess.run([sys.executable, "-m", "openpilot.selfdrive.controls.tests.golden_replay_harness", "--digest", name],
                             capture_output=True, text=True, check=True).stdout.split()[-1]
      golden = digest(load_golden(name)) if golden_path(name).exists() else "<no golden>"
      same = len(set(runs + [fresh, golden])) == 1
      rc |= 0 if same else 1
      print(f"{name}: {'IDENTICAL' if same else 'DIFFERENT'} runs={runs} fresh_process={fresh} golden={golden}", flush=True)
  return rc


if __name__ == "__main__":
  sys.exit(main())
