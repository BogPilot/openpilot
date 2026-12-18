"""AP1 standby DAS_control with the accelerator pressed: accelMin 0 instead of the standby braking value.

The DI reports cruise on a few ms before CarControl.enabled. In that step the panda already has controls allowed, and with the gas
pressed it accepts only accelMin = accelMax = 0 (the standby shape is for disengaged only). The logged drives had 195 such refused
frames (1 to 7 per engage); 193 of them had carState.gasPressed already true on the host.
"""
from collections import deque
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.car.tesla.compat097 import structs
from openpilot.selfdrive.car.tesla import toggles
from openpilot.selfdrive.car.tesla.actuator_plan import AP1_STANDBY_ACCEL_MIN, build_actuator_plan
from openpilot.selfdrive.car.tesla.tests.ap1_harness import make_controller, record_requests
from openpilot.selfdrive.car.tesla.tests.test_modelx_standstill_engage import _das, _libsafety
from openpilot.selfdrive.car.tesla.values import CAR

S = CAR.TESLA_AP1_MODELS
S_LONG_STANDSTILL = 8 | 1 | 16
GearShifter = structs.CarState.GearShifter


@pytest.fixture(autouse=True)
def _files(tmp_path, monkeypatch):
  monkeypatch.setattr(toggles, "_ap1x_op_long_path", tmp_path / "AP1XOpenpilotLong")
  monkeypatch.setattr(toggles, "_ap1_standstill_path", tmp_path / "AP1StandstillEngage")


def _plan(gas, standby=True):
  return build_actuator_plan(0, False, False, True, False, False, 0.0, 0.0, 0.0, 0.0, 0.0, 0, deque([1, 2]), False,
                             chassis_das_only=True, epas_error="EAC_ERROR_IDLE", eac_status="EAC_AVAILABLE",
                             gas_pressed=gas, standby=standby)


def test_standby_frame_keeps_its_braking_value_without_gas():
  plan = _plan(False)
  assert [c.min_accel for c in plan.longitudinal] == [AP1_STANDBY_ACCEL_MIN, AP1_STANDBY_ACCEL_MIN]
  assert all(c.max_accel == 0.0 and c.target_speed == 0.0 for c in plan.longitudinal)


def test_standby_frame_asks_for_nothing_with_gas():
  plan = _plan(True)
  assert len(plan.longitudinal) == 2
  for c in plan.longitudinal:
    assert c.min_accel == 0.0 and c.max_accel == 0.0 and c.target_speed == 0.0
    assert c.jerk_min is not None   # still the standby frame (fixed jerk fields), not the engaged neutral frame


def test_no_standby_frame_when_not_allowed():
  assert _plan(True, standby=False).longitudinal == ()


def _cs(gas):
  return SimpleNamespace(
    out=SimpleNamespace(steeringAngleDeg=0.0, vEgo=8.0, vEgoRaw=8.0, gasPressed=gas, standstill=False, gearShifter=GearShifter.drive),
    steer_warning="EAC_ERROR_IDLE", hands_on_level=0, eac_fault=False, eac_status="EAC_AVAILABLE",
    acc_state=2, das_control_counters=deque([1]), msg_stw_actn_req={}, cluster_stock={},
    stock_steer_counters=[3], stock_ap_active=False,
  )


@pytest.mark.parametrize("gas", [False, True])
def test_controller_standby_frame_follows_the_pedal(gas):
  c = make_controller(long=True, fingerprint=S, safety_param=S_LONG_STANDSTILL)
  CC = structs.CarControl()
  CC.enabled = False
  reqs = record_requests(c)
  c.update(CC, _cs(gas), 10_000_000)
  das = [vals for name, vals, _bus in reqs if name == "DAS_control"]
  assert das
  expect = 0.0 if gas else AP1_STANDBY_ACCEL_MIN
  assert das[0]["DAS_accelMin"] == pytest.approx(expect, abs=0.04)
  assert das[0]["DAS_accelMax"] == pytest.approx(0.0, abs=0.04)


def test_panda_takes_the_gas_frame_in_every_state_the_braking_one_only_disengaged():
  lp = _libsafety()
  l = lp.libsafety
  tesla = int(structs.CarParams.SafetyModel.tesla)
  braking, neutral = _das(0.0, 4, AP1_STANDBY_ACCEL_MIN, 0.0), _das(0.0, 4, 0.0, 0.0)
  for allowed, gas_prev, ok_braking in ((False, False, True), (False, True, True), (True, True, False)):
    l.set_timer(1000)
    assert l.set_safety_hooks(tesla, S_LONG_STANDSTILL) == 0
    l.set_controls_allowed(allowed)
    l.set_gas_pressed_prev(gas_prev)
    assert bool(l.safety_tx_hook(lp.make_CANPacket(0x2b9, 0, braking))) is ok_braking, (allowed, gas_prev)
    assert bool(l.safety_tx_hook(lp.make_CANPacket(0x2b9, 0, neutral))), (allowed, gas_prev)
