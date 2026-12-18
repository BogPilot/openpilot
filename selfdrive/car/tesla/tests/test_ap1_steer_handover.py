"""AP1 steering handover window (steer_handover.py) and how the AP1 CarController drives it.

The window covers the quiet-hands wait after a driver override, the measured-angle soft-start and the engage ramp, plus
HANDOVER_TAIL_S. It only feeds controlsd's saturation check; the 0x488 frames are unchanged (checked below).
"""
from collections import deque
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.car.tesla.compat097 import structs
from openpilot.selfdrive.car.tesla.preap import params
from openpilot.selfdrive.car.tesla.steer_handover import HANDOVER_TAIL_FRAMES, Ap1SteerHandover
from openpilot.selfdrive.car.tesla.tests.ap1_harness import make_controller
from openpilot.selfdrive.car.tesla.values import CAR


@pytest.fixture(autouse=True)
def _params_dir(tmp_path, monkeypatch):
  monkeypatch.setattr(params, "_params_dir", tmp_path)
  yield tmp_path


# ---- window ------------------------------------------------------------------------------------

def test_off_without_a_lateral_session():
  h = Ap1SteerHandover()
  assert h.update(False, True, True, True) is False
  assert h.tail == 0


@pytest.mark.parametrize("phase", ["yield", "soft", "ramp"])
def test_each_phase_opens_the_window_and_the_tail_is_half_a_second(phase):
  h = Ap1SteerHandover()
  args = {"yield": (True, False, False), "soft": (False, True, False), "ramp": (False, False, True)}[phase]
  assert h.update(True, *args) is True
  tail = [h.update(True, False, False, False) for _ in range(HANDOVER_TAIL_FRAMES + 5)]
  assert HANDOVER_TAIL_FRAMES == 50
  assert all(tail[:HANDOVER_TAIL_FRAMES]) and not any(tail[HANDOVER_TAIL_FRAMES:])


def test_disengage_closes_the_window_at_once():
  h = Ap1SteerHandover()
  h.update(True, True, False, False)
  assert h.update(False, False, False, False) is False
  assert h.update(True, False, False, False) is False


def test_quiet_engaged_driving_never_opens_it():
  h = Ap1SteerHandover()
  assert not any(h.update(True, False, False, False) for _ in range(500))


# ---- AP1 controllers ---------------------------------------------------------------------------

class Car:
  """AP1 controller at 100 Hz; the wheel follows the last angle sent unless `follow` is off."""

  def __init__(self, platform):
    self.t = 0
    self.angle = 0.0
    self.torque = 0.0
    self.rate = 0.0
    self.hands = 0
    self.planned = 0.0
    self.follow = True
    self.ctl = make_controller(long=False, fingerprint=platform)

  def cs(self):
    out = SimpleNamespace(steeringAngleDeg=self.angle, steeringTorque=self.torque, steeringRateDeg=self.rate,
                          vEgo=8.5, gasPressed=False, standstill=False)
    return SimpleNamespace(out=out, steer_warning="EAC_ERROR_IDLE", hands_on_level=self.hands, eac_fault=False,
                           eac_status="EAC_ACTIVE", acc_state=4, das_control_counters=deque(), msg_stw_actn_req={},
                           cluster_stock={}, stock_steer_counters=[(self.t // 2) % 16], stock_ap_active=False)

  def step(self):
    CC = structs.CarControl()
    CC.enabled = True
    CC.latActive = True
    CC.actuators.steeringAngleDeg = self.planned
    out, _can = self.ctl.update(CC.as_reader(), self.cs(), self.t * 10_000_000)
    self.t += 1
    if self.follow:
      self.angle = out.steeringAngleDeg
    return self.ctl.ap1_steer_handover.active, out.steeringAngleDeg


@pytest.mark.parametrize("platform", [CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX])
def test_engage_window_ends_after_soft_start_plus_tail(platform):
  car = Car(platform)
  flags = [car.step()[0] for _ in range(200)]
  assert flags[0] is True
  # 30-frame soft-start, no ramp (plan == wheel), then the 50-frame tail
  assert all(flags[:80]) and not any(flags[82:])


@pytest.mark.parametrize("platform", [CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX])
def test_override_release_covers_wait_soft_start_and_ramp(platform):
  car = Car(platform)
  for _ in range(200):
    car.step()
  # driver takes the wheel (hands 2) and turns it away from the plan
  car.hands, car.torque, car.follow = 2, 3.0, False
  car.planned = 30.0
  for _ in range(50):
    car.angle -= 1.0
    assert car.step()[0] is True
  # lets go: quiet hands, the plan is 50 deg away, so the ramp runs
  car.hands, car.torque, car.follow = 0, 0.0, True
  res, ramp = [], []
  for _ in range(300):
    res.append(car.step())
    ramp.append(car.ctl.ap1_steer_ramp.active)
  flags = [f for f, _ in res]
  assert all(flags[:100])                         # wait (0.3 s) + soft-start (0.3 s) + the ramp starts
  assert any(ramp)                                # the plan was 50 deg away, so the engage ramp ran
  end = flags.index(False)
  ramp_end = max(i for i, r in enumerate(ramp) if r) + 1
  # the window closes exactly the tail after the ramp, after the output reached the plan
  reached = next(i for i, (_f, a) in enumerate(res) if abs(a - 30.0) < 0.5)
  assert reached < end
  assert end == ramp_end + HANDOVER_TAIL_FRAMES
  assert not any(flags[end:])


def test_window_does_not_change_what_is_sent():
  """Same inputs, window object replaced by a stub: identical angle outputs (the window only reports)."""
  a, b = Car(CAR.TESLA_AP1_MODELS), Car(CAR.TESLA_AP1_MODELS)
  b.ctl.ap1_steer_handover = SimpleNamespace(update=lambda *args: False, active=False)
  for c in (a, b):
    c.planned = 20.0
  out_a = [a.step()[1] for _ in range(300)]
  out_b = [b.step()[1] for _ in range(300)]
  assert out_a == out_b
