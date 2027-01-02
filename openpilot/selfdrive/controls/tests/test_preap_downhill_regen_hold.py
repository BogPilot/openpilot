"""Pre-AP no-lead downhill regen hold: same guards as AP1/AP2, capped by the Pre-AP pedal regen limit."""
import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
from openpilot.selfdrive.controls.lib.downhill_regen import DOWNHILL_REGEN_MARGIN
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, Ap1Interface, ToggleStore, msgs, planner, road

MPH = 0.44704


def preap_cp(long=True):
  cp = Ap1Interface.get_non_essential_params("TESLA_PREAP_MODELS")
  cp.openpilotLongitudinalControl = long
  return cp


def _settle(p, n=25):
  for _ in range(n):
    p.update(SM(msgs(47.0 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))


def _stock_above_set(p, a_prev, v_ego=47.8 * MPH, v_set=47.0 * MPH):
  return lp.get_cruise_accel(False, v_set, v_ego, a_prev, 0.0, p.CP, DT_MDL, -0.3, True, (-0.875, 1.0),
                             ap1_shape=False, above_set=True, downhill_regen_cap=None)


def test_preap_platform_flags():
  p = planner(preap_cp())
  assert p.ap1_plan.active is False
  assert p.ap1_plan.downhill_hold_platform is True
  assert planner(preap_cp(long=False)).ap1_plan.downhill_hold_platform is False
  from opendbc.car.tesla_ap1.preap.vdas_constants import REGEN_MAX
  assert p.ap1_plan.preap_downhill_regen_cap() == pytest.approx(-REGEN_MAX)
  assert planner().ap1_plan.preap_downhill_regen_cap() is None   # AP1 keeps its own estimator


def test_preap_no_lead_downhill_hold_arms_and_is_regen_bounded():
  p = planner(preap_cp())
  _settle(p)
  assert p.downhill_hold_gate.armed is True
  a_prev = p.a_cruise
  p.update(SM(msgs(47.8 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
  stock = _stock_above_set(p, a_prev)
  assert p.a_cruise > stock + 1e-4            # gentler than the stock above-set response
  cap = p.ap1_plan.preap_downhill_regen_cap()
  assert p.a_cruise >= -DOWNHILL_REGEN_MARGIN * cap - 1e-6


def test_preap_stock_acc_unchanged():
  p = planner(preap_cp(long=False))
  _settle(p)
  a_prev = p.a_cruise
  p.update(SM(msgs(47.8 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
  assert p.downhill_hold_gate.armed is False
  assert p.a_cruise == pytest.approx(_stock_above_set(p, a_prev), abs=1e-6)


def _armed_then(p, mutate):
  _settle(p)
  p.update(SM(msgs(47.8 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
  assert p.downhill_hold_gate.armed is True
  a_before = p.a_cruise
  m = msgs(47.8 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)
  mutate(m)
  p.update(SM(m))
  assert p.downhill_hold_gate.armed is False
  return p, a_before


def test_preap_lead_disarms_same_tick():
  def lead(m):
    m["radarState"].leadOne.present = True
    m["radarState"].leadOne.dRel = 80.0
    m["radarState"].leadOne.vLead = 47.8 * MPH
  p, a_before = _armed_then(planner(preap_cp()), lead)
  # lead following itself is unchanged: the lead path output is not touched by the hold


def test_preap_driver_pedals_disarm():
  for pedal in ("gasPressed", "brakePressed"):
    def press(m, pedal=pedal):
      setattr(m["carState"], pedal, True)
    _armed_then(planner(preap_cp()), press)


def test_preap_force_decel_disarms():
  def fd(m):
    m["controlsState"].forceDecel = True
  _armed_then(planner(preap_cp()), fd)


def test_preap_set_drop_stays_crisp():
  p = planner(preap_cp())
  for _ in range(20):
    p.update(SM(msgs(54.5 * MPH, 55.0 * MPH, 0.0, road(), a_ego=0.0)))
  a_seq = []
  for _ in range(25):
    p.update(SM(msgs(54.5 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
    a_seq.append(float(p.output_a_target))
  assert p.downhill_hold_gate.armed is False
  assert min(a_seq) < -0.8


def test_preap_faint_stopped_lead_gate_lead_disarms_same_tick():
  from openpilot.selfdrive.controls.lib.stopped_lead_gate import SLG_MODEL_PROB, StoppedLeadGate
  from openpilot.selfdrive.controls.tests.test_stopped_lead_gate_faint_hint import PX, PY, track
  g = StoppedLeadGate(0.05, enabled=True)
  v_ego = 25.0 * MPH
  d = 45.0
  fired = None
  for _ in range(15):
    r = g.update(v_ego, {42: track(d, v_ego, y=2.5, tid=42, v=0.1, cnt=25)}, 0.07, d * 1.15, PX, PY,
                 False, float("nan"), float("nan"), 0.0, cam_v=0.8, cam_y=-2.35)
    if r is not None:
      fired = r
      break
    d -= v_ego * 0.05
  assert fired is not None and g._faint_active_id == 42

  def faint(m):
    l1 = m["radarState"].leadOne
    l1.present = True
    l1.radar = True
    l1.radarTrackId = fired.identifier
    l1.modelProb = SLG_MODEL_PROB
    l1.dRel = float(fired.dRel)
    l1.yRel = float(fired.yRel)
    l1.vLead = float(fired.vLead)
    l1.vRel = float(fired.vRel)
  _armed_then(planner(preap_cp()), faint)


FULL = 4   # preapFsmMode FULL: Pre-AP CSC brakes for curves only in FULL with a live pedal


def _pedal_live(m):
  bp = m["carState"].bogpilot
  bp.preapPedalDetected = True
  bp.preapPedalCalibrated = True
  bp.preapFsmMode = FULL
  return m


def test_preap_curve_disarms():
  cp = preap_cp()
  p = planner(cp)
  from openpilot.selfdrive.controls.lib.ap1_curve_speed import Ap1CurveSpeed
  p.curve_speed = Ap1CurveSpeed(cp, DT_MDL, ToggleStore(True), pedal_ok=True)   # stored calibrated pedal
  for _ in range(25):
    p.update(SM(_pedal_live(msgs(47.0 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0))))
  p.update(SM(_pedal_live(msgs(47.8 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0))))
  assert p.downhill_hold_gate.armed is True
  curve = road(0.0, 0.02, 1e9)   # 50 m radius curve starting now
  v = 47.8 * MPH
  for i in range(60):
    p.update(SM(_pedal_live(msgs(v, 47.0 * MPH, v * i * DT_MDL, curve, a_ego=0.0))))
    if p.curve_speed.a_curve is not None:
      break
  assert p.curve_speed.a_curve is not None
  assert p.downhill_hold_gate.armed is False
