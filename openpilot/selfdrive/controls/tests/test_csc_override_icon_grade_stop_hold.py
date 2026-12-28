"""Unit checks for the mid-curve override gate, curve icon direction, grade-aware approach, and Stop Hold."""
import math
from types import SimpleNamespace

from opendbc.car.tesla_ap1 import override as ov
from openpilot.selfdrive.controls.lib import curve_speed_planner as csp
from openpilot.selfdrive.controls.lib.ap1_curve_speed import DIR_HOLD_S, DIR_MIN_CURVATURE, Ap1CurveSpeed
from openpilot.selfdrive.controls.lib.stop_hold import (STOP_HOLD_DEFAULT_S, StopHold, StopHoldSetting, close_lead,
                                                        sanitize_stop_hold)
from openpilot.system.bogpilot.osm import mapd_v2


def _run(det, n, **kw):
  out = []
  for _ in range(n):
    out.append(det.update(True, kw.get("hands", 0), kw.get("torque", 0.0), kw.get("rate", 0.0),
                          kw.get("angle", 0.0), kw.get("cmd", None)))
  return out


def test_hands_free_apex_dip_does_not_fire_angle_error_or_rate():
  det = ov.DriverOverrideDetector(2)
  # command dips away from a wheel that is still turning into the curve; torsion bar well under a driver push
  sig = _run(det, 20, angle=78.0, cmd=71.0, rate=47.0, torque=0.34)
  assert set(sig) == {ov.SIGNAL_NONE}
  det.reset()
  sig = _run(det, 20, angle=-108.6, cmd=-106.1, rate=-55.0, torque=-1.15)
  assert ov.SIGNAL_RATE not in sig and ov.SIGNAL_ANGLE_ERROR not in sig


def test_single_tick_command_dip_does_not_fire_angle_error():
  det = ov.DriverOverrideDetector(2)
  for _ in range(12):
    det.update(True, 0, 0.2, -5.0, 0.0, 0.5)
  # one tick of a large error with opposing torque, then the command returns
  assert det.update(True, 0, -1.6, -30.0, 0.0, 6.0) == ov.SIGNAL_NONE
  sig = _run(det, 8, angle=0.0, cmd=0.5, rate=-5.0, torque=-0.2)
  assert ov.SIGNAL_ANGLE_ERROR not in sig


def test_real_override_with_opposing_torque_fires():
  det = ov.DriverOverrideDetector(2)
  n = ov.OVERRIDE_ERROR_FRAMES
  sig = _run(det, n, angle=0.0, cmd=6.0, rate=-40.0, torque=-2.0)
  assert sig[-1] in (ov.SIGNAL_ANGLE_ERROR, ov.SIGNAL_RATE, ov.SIGNAL_TORQUE)
  assert any(x != ov.SIGNAL_NONE for x in sig)
  det.reset()
  fired = set(_run(det, 6, angle=0.0, cmd=2.0, rate=-40.0, torque=-2.0))
  assert ov.SIGNAL_RATE in fired or ov.SIGNAL_TORQUE in fired or ov.SIGNAL_ANGLE_ERROR in fired


def test_map_polyline_left_turn_is_negative_right_turn_positive():
  # ENU: east then north is a left (counter-clockwise) turn; east then south is a right turn.
  left = [(float(i) * 5.0, 0.0) for i in range(12)] + [(55.0, float(i) * 5.0) for i in range(1, 12)]
  right = [(float(i) * 5.0, 0.0) for i in range(12)] + [(55.0, -float(i) * 5.0) for i in range(1, 12)]
  kl = [k for k in mapd_v2._polyline_curvatures(left) if k != 0.0]
  kr = [k for k in mapd_v2._polyline_curvatures(right) if k != 0.0]
  assert kl and all(k < 0.0 for k in kl)
  assert kr and all(k > 0.0 for k in kr)


def test_governing_envelope_keeps_map_sign():
  p = csp.CurveSpeedPlanner()
  # far map left curve, no vision curve
  p.update(20.0, 0.05, 2.0, vision=(csp.np.zeros(0), csp.np.zeros(0)), map_points=[(120.0, -0.01)], active=True)
  assert p.envelope_is_map
  assert p.envelope_curvature < 0.0
  p.update(20.0, 0.05, 2.0, vision=(csp.np.zeros(0), csp.np.zeros(0)), map_points=[(120.0, 0.01)], active=True)
  assert p.envelope_curvature > 0.0


def test_direction_latch_holds_through_straight_noise_and_switches_on_s_curve():
  c = Ap1CurveSpeed.__new__(Ap1CurveSpeed)
  c._dir_sign = 0
  c._dir_opp_s = 0.0
  dt = 0.05
  # commit left (negative)
  assert c._latch_direction(-0.01, True, dt) < 0.0
  flips = 0
  prev = -1
  for i in range(40):
    k = 0.0004 if i % 2 == 0 else -0.0004   # straight-road vision noise, below the floor
    out = c._latch_direction(k, True, dt)
    sign = 1 if out > 0 else -1
    if sign != prev:
      flips += 1
    prev = sign
  assert flips == 0 and prev == -1
  # opposite governing curvature above the floor, shorter than the hold: stay left
  for _ in range(int(DIR_HOLD_S / dt) - 2):
    out = c._latch_direction(0.01, True, dt)
    assert out < 0.0
  # held long enough: switch to right
  switched = False
  for _ in range(6):
    out = c._latch_direction(0.01, True, dt)
    if out > 0.0:
      switched = True
  assert switched
  assert DIR_MIN_CURVATURE == 0.0015


def test_uphill_grade_raises_approach_decel_flat_and_downhill_do_not():
  p = csp.CurveSpeedPlanner()
  p.pitch = 0.0
  flat = p.approach_decel()
  p.pitch = -0.08
  down = p.approach_decel()
  p.pitch = 0.06
  up = p.approach_decel()
  p.pitch = 0.20
  steep = p.approach_decel()
  assert flat == down == csp.APPROACH_DECEL
  assert up > flat
  assert steep <= csp.APPROACH_DECEL_MAX + 1e-9
  assert steep >= up


def test_stop_hold_default_off_and_sanitize():
  assert STOP_HOLD_DEFAULT_S == 0.0
  assert sanitize_stop_hold(None) == 0.0
  assert sanitize_stop_hold("bad") == 0.0
  assert sanitize_stop_hold(0.05) == 0.05
  assert sanitize_stop_hold(0.60) == 0.60
  assert sanitize_stop_hold(0.9) == 0.60
  s = StopHoldSetting(cache_s=0.0, reader=lambda: None)
  assert s.get() == 0.0
  box = {"v": 0.30}
  s = StopHoldSetting(cache_s=0.0, reader=lambda: box["v"])
  assert s.get() == 0.30
  box["v"] = 0.45
  assert s.get() == 0.45


def test_stop_hold_close_lead_gate():
  assert close_lead(SimpleNamespace(present=True, dRel=8.0))
  assert not close_lead(SimpleNamespace(present=True, dRel=20.0))
  assert not close_lead(SimpleNamespace(present=False, dRel=5.0))
  h = StopHold(0.05, 0.45)
  assert h.update(0.0, True) is True
  # no close lead: release as soon as the plan asks to move
  assert h.update(0.0, False, hold_allowed=False) is False
  h = StopHold(0.05, 0.45)
  h.update(0.0, True)
  held = [h.update(0.0, False, hold_allowed=True) for _ in range(3)]
  assert held[0] is True
  off = StopHold(0.05, 0.0)
  off.update(0.0, True)
  assert off.update(0.0, False, hold_allowed=True) is False


def test_curve_entry_feather_and_bypass():
  from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
  p = lp.LongitudinalPlanner.__new__(lp.LongitudinalPlanner)
  p.dt = 0.05
  p.curve_entry_t = 0.0
  p._curve_tracking_prev = False
  lead = SimpleNamespace(present=False, dRel=100.0)
  cap = p._curve_entry_jerk(True, False, 20.0, 20.2, 0.0, 0.0, False, 0.0, False, lead)
  assert cap == lp.CURVE_ENTRY_JERK
  # tight curve: speed error well below -0.75
  p._curve_tracking_prev = False
  cap = p._curve_entry_jerk(True, False, 18.0, 20.0, -0.2, 0.0, False, 0.0, False, lead)
  assert cap is None
  # lead braking bypass
  p._curve_tracking_prev = False
  lead_on = SimpleNamespace(present=True, dRel=20.0)
  cap = p._curve_entry_jerk(True, False, 20.0, 20.2, 0.0, -0.8, False, 0.0, False, lead_on)
  assert cap is None
  # e2e stopping bypass
  p._curve_tracking_prev = False
  cap = p._curve_entry_jerk(True, True, 20.0, 20.2, 0.0, 0.0, False, -0.5, True, lead)
  assert cap is None
  # after the feather window, full jerk
  p._curve_tracking_prev = False
  p._curve_entry_jerk(True, False, 20.0, 20.2, 0.0, 0.0, False, 0.0, False, lead)
  p.curve_entry_t = lp.CURVE_ENTRY_FEATHER_S
  p._curve_tracking_prev = True
  cap = p._curve_entry_jerk(True, False, 20.0, 20.2, 0.0, 0.0, False, 0.0, False, lead)
  assert cap is None
