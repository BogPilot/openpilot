"""Merged AP1/AP2 lead regen candidate + Pre-AP comfort regen v2 through the real LongitudinalPlanner.

On AP1/AP2: a_regen competes in min() before arbitration; off, or with a camera-only moving lead, the output is
bit-identical to a planner with regen off.
On Pre-AP: ComfortRegen v2 stays active post-arbitration with unchanged behavior.
"""
import numpy as np

from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs

V = 20.0


def new_planner(on, fp="TESLA_AP1_MODELS"):
  cp = ap1_cp()
  cp.carFingerprint = fp
  p = LongitudinalPlanner(cp, init_v=V)
  from openpilot.selfdrive.controls.lib.phase3_speed_control import Ap1SpeedControl
  p.speed_control = Ap1SpeedControl(p.CP, adopted=False)
  if fp == "TESLA_PREAP_MODELS":
    p.comfort_regen.enabled = on
  else:
    p.ap1_plan.regen_enabled = on
  return p


def drive(p, lead_fn, radar=True, steps=120):
  out = []
  for i in range(steps):
    m = msgs(V, 30.0, lead=lead_fn(i), a_ego=0.0)
    if lead_fn(i) is not None:
      m['radarState'].leadOne.radar = radar
      m['radarState'].leadOne.radarTrackId = 3
    p.update(SM(m))
    out.append(float(p.output_a_target))
  return np.array(out)


def test_ap1_never_above_stock_and_acts_on_far_slower_radar_lead():
  far_slower = lambda i: (95.0 - 3.0 * i * 0.05, V - 3.0)
  stock = drive(new_planner(False), far_slower)
  final = drive(new_planner(True), far_slower)
  assert np.all(final <= stock + 1e-12)
  assert np.any(final < stock - 0.05), "merged lead regen never acted on a far, slower radar lead"
  assert final.min() >= min(stock.min(), -1.0) - 1e-9


def test_ap1_off_and_camera_only_moving_lead_are_bit_identical_to_stock():
  far_slower = lambda i: (95.0 - 3.0 * i * 0.05, V - 3.0)
  off = drive(new_planner(False), far_slower)
  cam = drive(new_planner(True), far_slower, radar=False)
  assert np.array_equal(off, cam)


def test_ap1_no_lead_identical():
  assert np.array_equal(drive(new_planner(False), lambda i: None), drive(new_planner(True), lambda i: None))


def test_ap2_and_preap_routing(monkeypatch):
  import opendbc.car.tesla_ap1.regen_brake as rb
  monkeypatch.setattr(rb, "_read_file", lambda _p: "")
  for fp in ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_AP2_MODELS", "TESLA_AP2_MODELX"):
    cp = ap1_cp()
    cp.carFingerprint = fp
    p = LongitudinalPlanner(cp, init_v=V)
    assert p.ap1_plan.regen_enabled is True
    assert p.comfort_regen.enabled is False
  cp_preap = ap1_cp()
  cp_preap.carFingerprint = "TESLA_PREAP_MODELS"
  p_preap = LongitudinalPlanner(cp_preap, init_v=V)
  assert p_preap.ap1_plan.regen_enabled is False
  assert p_preap.comfort_regen.enabled is True
  from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import COMFORT_BRAKE
  assert COMFORT_BRAKE == 2.5
