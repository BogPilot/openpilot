"""AP1 0x349 hold clear: sent only while the stock 0x349 has the resume prompt set.

Before: an all-zero 0x349 about once a second whenever openpilot longitudinal was allowed (100 Hz at ACC_HOLD). The panda forwards
the stock 0x349 as well, so the cluster saw the stock camera / windshield warnings go 1, 0, 1, 0 each second and popped the
message and chimed again each time. Now the clear goes out only while the stock frame shows DAS_w194_accDriverResumeRqrd.
Synthetic CAN bytes only.
"""
from collections import deque
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.car.tesla.compat097 import Bus, structs
from openpilot.selfdrive.car.tesla.actuator_plan import ACC_HOLD, ACC_ON, ap1_should_send_hold_clear
from openpilot.selfdrive.car.tesla.carstate import STOCK_WARNING_MAX_AGE_S, CarState
from openpilot.selfdrive.car.tesla.tests.ap1_harness import make_controller
from openpilot.selfdrive.car.tesla.values import CAR

CARS = (CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX)
ADDR = 0x349
GearShifter = structs.CarState.GearShifter


# --- pure gate ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("acc_state", [0, ACC_ON, ACC_HOLD])
def test_prompt_set_sends(acc_state):
  assert ap1_should_send_hold_clear(True, True, acc_state, True) is True


@pytest.mark.parametrize("acc_state", [0, ACC_ON, ACC_HOLD])
def test_prompt_clear_sends_nothing_even_in_hold(acc_state):
  assert ap1_should_send_hold_clear(True, True, acc_state, False) is False


def test_unknown_prompt_falls_back_to_the_old_hold_trigger():
  assert ap1_should_send_hold_clear(True, True, ACC_HOLD, None) is True
  assert ap1_should_send_hold_clear(True, True, ACC_ON, None) is False


@pytest.mark.parametrize("prompt", [True, False, None])
def test_never_without_ap1_or_long_allowed(prompt):
  assert ap1_should_send_hold_clear(False, True, ACC_HOLD, prompt) is False
  assert ap1_should_send_hold_clear(True, False, ACC_HOLD, prompt) is False


# --- carState read of the stock frame ----------------------------------------------------------------------------------------

def frame(bits=()):
  v = 0
  for b in bits:
    v |= 1 << b
  return v.to_bytes(8, "little")


class Car:
  def __init__(self, fingerprint):
    self.CP = SimpleNamespace(carFingerprint=fingerprint)
    self.state = CarState(self.CP)
    self.parsers = CarState.get_can_parsers(self.CP)
    self.t = 1_000_000_000

  def step(self, dat=None, bus=2, dt=10_000_000):
    self.t += dt
    msgs = [(ADDR, dat, bus)] if dat is not None else []
    for p in self.parsers.values():
      p.update([(self.t, msgs)])
    self.state.update(self.parsers)
    return self.state.stock_resume_prompt


@pytest.mark.parametrize("fp", CARS)
def test_cam_parser_subscribes_stock_0x349(fp):
  assert "DAS_warningMatrix3" in Car(fp).parsers[Bus.cam].vl


@pytest.mark.parametrize("fp", CARS)
def test_no_frame_yet_is_unknown(fp):
  assert Car(fp).step() is None


@pytest.mark.parametrize("fp", CARS)
def test_resume_bit_is_read_and_other_bits_do_not_count(fp):
  car = Car(fp)
  assert car.step(frame([1])) is True
  assert car.step(frame([0, 29])) is False        # windshield + camera blind only: no prompt
  assert car.step(frame([0, 1, 29])) is True      # prompt together with the others


@pytest.mark.parametrize("fp", CARS)
def test_silent_stock_frame_goes_unknown(fp):
  car = Car(fp)
  assert car.step(frame([1])) is True
  assert car.step(dt=int((STOCK_WARNING_MAX_AGE_S - 0.5) * 1e9)) is True
  assert car.step(dt=int(1.0 * 1e9)) is None


@pytest.mark.parametrize("fp", CARS)
def test_the_chassis_bus_copy_is_not_the_stock_source(fp):
  # Our own zero frames come back on bus 0 / loopback; only bus 2 (the stock DAS) is read.
  car = Car(fp)
  assert car.step(frame([1]), bus=0) is None


# --- controller wiring -------------------------------------------------------------------------------------------------------

def _cs(prompt, acc_state=ACC_ON):
  return SimpleNamespace(
    out=SimpleNamespace(steeringAngleDeg=0.0, vEgo=8.0, vEgoRaw=8.0, gasPressed=False, standstill=False,
                        steeringTorque=0.0, steeringRateDeg=0.0, gearShifter=GearShifter.drive),
    steer_warning="EAC_ERROR_IDLE", hands_on_level=0, eac_fault=False, eac_status="EAC_AVAILABLE",
    acc_state=acc_state, das_control_counters=deque([1]), msg_stw_actn_req={}, cluster_stock={},
    stock_steer_counters=[3], stock_ap_active=False, stock_resume_prompt=prompt,
  )


def _steps(fp, prompts, engaged=True, acc_state=ACC_ON):
  ctl = make_controller(long=True, fingerprint=fp)
  sent = []
  for i, p in enumerate(prompts):
    CC = structs.CarControl()
    CC.enabled = engaged
    CC.longActive = engaged
    _out, can = ctl.update(CC, _cs(p, acc_state), 10_000_000 * (i + 1))
    sent.append([bytes(m[1]) for m in can if m[0] == ADDR])
  return sent


@pytest.mark.parametrize("fp", CARS)
def test_nothing_on_0x349_while_the_prompt_is_clear_over_many_seconds(fp):
  sent = _steps(fp, [False] * 350)          # 3.5 s: the old code sent a frame at step 0 and 100 and 200 and 300
  assert all(s == [] for s in sent)


@pytest.mark.parametrize("fp", CARS)
def test_clear_goes_out_every_step_while_the_prompt_is_set_and_is_all_zero(fp):
  sent = _steps(fp, [False] * 5 + [True] * 20 + [False] * 5)
  assert [len(s) for s in sent] == [0] * 5 + [1] * 20 + [0] * 5
  assert all(s[0] == bytes(8) for s in sent if s)


@pytest.mark.parametrize("fp", CARS)
def test_nothing_when_not_engaged_even_with_the_prompt(fp):
  assert all(s == [] for s in _steps(fp, [True] * 30, engaged=False))


@pytest.mark.parametrize("fp", CARS)
def test_unknown_stock_state_uses_hold_only(fp):
  assert all(s == [] for s in _steps(fp, [None] * 30, acc_state=ACC_ON))
  assert all(len(s) == 1 for s in _steps(fp, [None] * 30, acc_state=ACC_HOLD))
