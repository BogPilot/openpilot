"""Randomized whole chain for the AP1 brake latency rule: random plans through the real LongitudinalPlanner (MPC),
LongControl and the AP1 CarController, checked on the packed DAS_control frames.

Synthetic closed loop (point mass with an actuator lag), not a log replay and not a drive.
"""
import random
from collections import deque
from types import SimpleNamespace as NS

import pytest

from opendbc.car import DT_CTRL, structs
from opendbc.car.tesla_ap1.interface import CarInterface as Ap1Interface
from opendbc.car.tesla_ap1.long_smooth import AP1_BRAKE_ALLOWANCE_SHALLOW_S, AP1_BRAKE_ALLOWANCE_STRONG_S, AP1_BRAKE_LATENCY_MAX_S
from opendbc.car.tesla_ap1.tests.ap1_harness import decode, make_controller
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib.longcontrol import LongControl
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs, planner

LIMIT_FRAMES = round(AP1_BRAKE_LATENCY_MAX_S / DT_CTRL)
STEPS_PER_PLAN = round(DT_MDL / DT_CTRL)
SECONDS = 25.0
TAU = 0.3          # s, sent accel to measured accel
POS_EPS = 0.02     # m/s^2, half a DBC step: below this DAS_accelMax counts as 0


class Scenario:
  """Random cruise speed changes, a lead that appears, cuts in, brakes hard or leaves, and driver gas presses."""
  def __init__(self, seed):
    self.r = random.Random(seed)
    r = self.r
    self.v0 = r.uniform(5.0, 30.0)
    self.v_cruise = r.uniform(8.0, 33.0)
    self.lead = None if r.random() < 0.3 else [r.uniform(15.0, 90.0), self.v0 + r.uniform(-8.0, 3.0), 0.0]
    self.gas_left = 0.0
    self.gas_accel = 0.0

  def step_plan(self, v_ego):
    r = self.r
    if r.random() < 0.02:
      self.v_cruise = r.uniform(5.0, 33.0)
    if self.lead is None and r.random() < 0.02:
      self.lead = [r.uniform(8.0, 70.0), max(0.0, v_ego + r.uniform(-10.0, 2.0)), 0.0]   # pickup or cut-in
    elif self.lead is not None:
      if r.random() < 0.03:
        self.lead[2] = r.choice([0.0, 0.0, r.uniform(-4.0, 1.5)])                         # lead brakes or eases off
      if r.random() < 0.01:
        self.lead = None
    if self.gas_left <= 0.0 and r.random() < 0.015:
      self.gas_left = r.uniform(0.3, 2.5)
      self.gas_accel = r.uniform(0.3, 2.0)

  def move_lead(self, v_ego):
    if self.lead is not None:
      self.lead[1] = max(0.0, self.lead[1] + self.lead[2] * DT_CTRL)
      self.lead[0] = max(2.0, self.lead[0] + (self.lead[1] - v_ego) * DT_CTRL)


def _car_state(v, a, gas):
  return NS(out=NS(steeringAngleDeg=0.0, vEgo=v, gasPressed=gas, standstill=v < 0.01, aEgo=a),
            steer_warning="EAC_ERROR_IDLE", hands_on_level=0, eac_fault=False, eac_status="EAC_ACTIVE",
            acc_state=4, das_control_counters=deque([0]), msg_stw_actn_req={}, cluster_stock={})


def run_chain(seed):
  sc = Scenario(seed)
  cp = ap1_cp(long=True)
  p = planner(cp, toggle=False)
  loc = LongControl(cp)
  ctl = make_controller(long=True, raw=True)
  ctl.cluster = None
  v, a, sent_accel = sc.v0, 0.0, 0.0
  frames = []
  a_target, should_stop = 0.0, False
  for i in range(int(SECONDS / DT_CTRL)):
    gas = sc.gas_left > 0.0
    if i % STEPS_PER_PLAN == 0:
      sc.step_plan(v)
      lead = None if sc.lead is None else (sc.lead[0], sc.lead[1])
      p.update(SM(msgs(v, sc.v_cruise, lead=lead, a_ego=a)))
      a_target, should_stop = float(p.output_a_target), bool(p.output_should_stop)
    long_active = not gas
    lc_cs = NS(brakePressed=False, cruiseState=NS(standstill=False), aEgo=a, vEgo=v)
    if not long_active:
      loc.reset()
    request = float(loc.update(long_active, lc_cs, a_target, should_stop, Ap1Interface.get_pid_accel_limits(cp, v, sc.v_cruise)))

    CC = structs.CarControl()
    CC.enabled = True
    CC.latActive = True
    CC.longActive = long_active
    CC.actuators.accel = request
    cs = _car_state(v, a, gas)
    cs.das_control_counters = deque([i % 8])
    out, can = ctl.update(CC, cs, i * 10_000_000)
    wire = [decode(m[0], bytes(m[1]))[1] for m in can if m[0] == 0x2b9]
    assert len(wire) == 1
    das = wire[0]
    assert das["DAS_accelMin"] <= das["DAS_accelMax"] + 1e-6
    frames.append((request, das["DAS_accelMax"], das["DAS_accelMin"], long_active))

    # Plant: the driver's pedal while pressed, else the sent accel through a first-order lag.
    sent_accel = sc.gas_accel if gas else float(out.accel)
    a += (sent_accel - a) * DT_CTRL / TAU
    v = max(0.0, v + a * DT_CTRL)
    if v == 0.0:
      a = min(a, 0.0) if not gas else a
    sc.move_lead(v)
    sc.gas_left -= DT_CTRL
  return frames, ctl.ap1_brake_guard


def overlap_runs(frames):
  """Lengths of runs where long is active, the request brakes and DAS_control still asks for drive torque."""
  runs, run = [], 0
  for request, acc_max, _, active in frames:
    if active and request < 0.0 and acc_max > POS_EPS:
      run += 1
    elif run:
      runs.append(run)
      run = 0
  if run:
    runs.append(run)
  return runs


SEEDS = list(range(16))


def _strong_overlap_runs(frames):
  runs, run = [], 0
  for request, acc_max, _, active in frames:
    if active and request <= -1.0 and acc_max > POS_EPS:
      run += 1
    elif run:
      runs.append(run)
      run = 0
  if run:
    runs.append(run)
  return runs


@pytest.mark.parametrize("seed", SEEDS)
def test_random_plans_never_hold_drive_torque_into_braking(seed):
  frames, guard = run_chain(seed)
  runs = overlap_runs(frames)
  strong_runs = _strong_overlap_runs(frames)
  shallow_limit = round(AP1_BRAKE_ALLOWANCE_SHALLOW_S / DT_CTRL)
  strong_limit = round(AP1_BRAKE_ALLOWANCE_STRONG_S / DT_CTRL)
  assert max(runs, default=0) <= shallow_limit, (seed, max(runs), guard.fire_count)
  assert max(strong_runs, default=0) <= strong_limit, (seed, max(strong_runs), guard.fire_count)
  assert guard.fire_count == 0


def test_random_chain_covers_braking_after_drive():
  """The seeds really exercise the rule: drive torque handed over into braking plans, and gas releases."""
  handovers = gas_releases = 0
  for seed in SEEDS[:8]:
    frames, _ = run_chain(seed)
    for prev, cur in zip(frames[:-1], frames[1:], strict=True):
      if cur[3] and cur[0] < 0.0 and prev[1] > POS_EPS:
        handovers += 1
      if cur[3] and not prev[3]:
        gas_releases += 1
  assert handovers > 0 and gas_releases > 0
