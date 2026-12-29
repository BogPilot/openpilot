"""Independent driver-override detector (override.py) and how each legacy Tesla controller uses it.

AP1 Model S, AP1 Model X and Pre-AP Model S read the same EPAS_sysStatus torque, hands level and
wheel rate and send the same DAS_steeringControl, so the detector and its numbers are shared.
Every platform case below drives the real controller with synthetic inputs.
"""
from collections import deque
from types import SimpleNamespace

import pytest

from opendbc.car import structs
from opendbc.car.tesla_ap1 import override as ov
from opendbc.car.tesla_ap1.hso import AP1_RESUME_HOLD_FRAMES, Ap1DriverYield
from opendbc.car.tesla_ap1.preap.carcontroller import PreApCarController
from opendbc.car.tesla_ap1.tests.ap1_harness import make_controller
from opendbc.car.tesla_ap1.tests.test_preap_carstate_controller import _params_dir  # noqa: F401  (autouse fixture)
from opendbc.car.tesla_ap1.values import CAR, DBC

S, X, P = CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX, CAR.TESLA_PREAP_MODELS
PLATFORMS = [S, X, P]


def run(det, n, engaged=True, hands=0, torque=0.0, rate=0.0, angle=0.0, cmd=None):
  out = []
  for _ in range(n):
    out.append(det.update(engaged, hands, torque, rate, angle, cmd))
  return out


# ---- detector ----------------------------------------------------------------------------------

def test_quiet_driving_never_fires():
  det = ov.DriverOverrideDetector(ov.SENSITIVITY_BASE_LEVEL)   # the module constants (level 3), not the default
  # Normal engaged driving seen in logs: torque to 1.3 Nm, rate to 25 deg/s, command tracking within 3 deg.
  sig = run(det, 500, torque=1.3, rate=25.0, angle=5.0, cmd=7.5)
  assert set(sig) == {ov.SIGNAL_NONE}


def test_torque_fires_on_the_third_frame_not_before():
  det = ov.DriverOverrideDetector(ov.SENSITIVITY_BASE_LEVEL)   # the module constants (level 3), not the default
  sig = run(det, 3, torque=-ov.OVERRIDE_TORQUE_NM)
  assert sig == [ov.SIGNAL_NONE, ov.SIGNAL_NONE, ov.SIGNAL_TORQUE]
  det.reset()
  sig = run(det, 2, torque=3.0) + run(det, 1, torque=0.5) + run(det, 2, torque=3.0)
  assert set(sig) == {ov.SIGNAL_NONE}, "a break in the push restarts the debounce"


def test_rate_needs_torque_as_well():
  det = ov.DriverOverrideDetector(ov.SENSITIVITY_BASE_LEVEL)   # the module constants (level 3), not the default
  assert set(run(det, 50, rate=130.0, torque=0.4)) == {ov.SIGNAL_NONE}, "fast wheel with no driver torque is not an override"
  det.reset()
  sig = run(det, 2, rate=-ov.OVERRIDE_RATE_DPS, torque=ov.OVERRIDE_RATE_TORQUE_NM)
  assert sig == [ov.SIGNAL_NONE, ov.SIGNAL_RATE]


def test_rate_ignores_wheel_motion_that_follows_the_command():
  # Logged: a curve ramp at -44 deg/s with 1.33 Nm on the column, wheel 5 deg behind a command it is moving toward.
  det = ov.DriverOverrideDetector()   # the shipped default (level 2): 33.75 deg/s with 1.125 Nm
  assert set(run(det, 50, angle=-27.8, cmd=-32.6, rate=-44.0, torque=-1.33)) == {ov.SIGNAL_NONE}
  det.reset()
  assert set(run(det, 50, angle=27.8, cmd=32.6, rate=44.0, torque=1.33)) == {ov.SIGNAL_NONE}, "mirrored"
  # Logged: a hands-free straight road, 1.3 deg of wheel jitter, +32 deg/s and 1.24 Nm for a frame or two.
  det.reset()
  assert set(run(det, 50, angle=0.8, cmd=1.2, rate=31.9, torque=1.24)) == {ov.SIGNAL_NONE}
  det = ov.DriverOverrideDetector(ov.SENSITIVITY_BASE_LEVEL)
  assert set(run(det, 50, angle=0.3, cmd=0.9, rate=-60.0, torque=1.5)) == {ov.SIGNAL_NONE}, "inside the follow margin, either sign"
  assert set(run(det, 50, angle=0.3, cmd=-0.6, rate=60.0, torque=1.5)) == {ov.SIGNAL_NONE}, "inside the follow margin, either sign"


def test_rate_still_counts_when_the_wheel_moves_away_from_or_past_the_command():
  for level in (1, 2, 3, 4, 5):
    th = ov.override_thresholds(level)
    # while a command is active, RATE also needs the driver torque pushing the wheel away (>= 1.25 Nm)
    rate, tq = th.rate_dps + 1.0, max(th.rate_torque_nm + 0.1, ov.OVERRIDE_RATE_AWAY_TORQUE_NM + 0.1)
    det = ov.DriverOverrideDetector(level)
    n = ov.OVERRIDE_ACTIVE_RATE_FRAMES
    # command 2 deg ahead (above the follow margin, below the angle error one), wheel moving away from it
    assert run(det, n, angle=0.0, cmd=2.0, rate=-rate, torque=-tq) == [ov.SIGNAL_NONE] * (n - 1) + [ov.SIGNAL_RATE], level
    det.reset()
    # wheel already past the command, still going: the driver, not the request
    assert run(det, n, angle=10.0, cmd=7.0, rate=rate, torque=tq)[-1] == ov.SIGNAL_RATE, level
    det.reset()
    # same push against a command in the other direction
    assert run(det, n, angle=-3.0, cmd=-1.0, rate=-rate, torque=-tq)[-1] == ov.SIGNAL_RATE, level


def test_rate_without_a_command_is_unchanged():
  det = ov.DriverOverrideDetector(ov.SENSITIVITY_BASE_LEVEL)
  sig = run(det, 2, rate=-ov.OVERRIDE_RATE_DPS, torque=ov.OVERRIDE_RATE_TORQUE_NM, cmd=None)
  assert sig == [ov.SIGNAL_NONE, ov.SIGNAL_RATE]


def test_torque_and_hands_still_fire_while_the_wheel_follows_the_command():
  # Logged: 2.38 Nm at 1:36:23.95 PM while the wheel was moving toward the plan.
  det = ov.DriverOverrideDetector()
  assert run(det, 3, angle=-31.4, cmd=-44.1, rate=-34.0, torque=-2.38)[-1] == ov.SIGNAL_TORQUE
  det.reset()
  assert run(det, 1, hands=2, angle=-31.4, cmd=-44.1, rate=-34.0, torque=0.0) == [ov.SIGNAL_HANDS]


def test_following_frames_restart_the_rate_debounce():
  det = ov.DriverOverrideDetector(ov.SENSITIVITY_BASE_LEVEL)
  kw = dict(rate=-40.0, torque=-1.5)
  seq = (run(det, 1, angle=0.0, cmd=2.0, **kw) + run(det, 1, angle=-3.0, cmd=-8.0, **kw)    # away, then following
         + run(det, 1, angle=0.0, cmd=2.0, **kw))
  assert set(seq) == {ov.SIGNAL_NONE}, "a following frame in between breaks the active-command rate count"


@pytest.mark.parametrize("platform", PLATFORMS)
def test_controller_does_not_yield_to_its_own_fast_steering(platform):
  car = Car(platform)
  car.planned = 6.0
  car.settle(300)
  car.angle = 6.0
  car.settle(100)
  car.planned = 30.0
  car.run(3)
  # the wheel moves toward the plan at 44 deg/s with 1.3 Nm on the column, hands flag 0
  car.torque, car.rate = 1.3, 44.0
  sent = []
  for _ in range(60):
    x = car.step()
    if x is not None:
      sent.append(x)
      car.angle = x[1] - 1.5          # the wheel trails the angle the controller sent by 1.5 deg, moving toward it
  assert car.ctl.ap1_yield.active is False and car.ctl.ap1_yield.signal == ov.SIGNAL_NONE
  assert all(t == 1 for t, _a in sent), sent


@pytest.mark.parametrize("platform", PLATFORMS)
def test_controller_still_yields_to_a_hard_push_while_following(platform):
  car = Car(platform)
  car.planned = 6.0
  car.settle(300)
  car.angle = 6.0
  car.settle(100)
  car.planned = 30.0
  car.run(3)
  car.torque, car.rate = 2.5, 44.0
  for _ in range(6):
    x = car.step()
    if x is not None:
      car.angle = x[1] - 1.5
  assert car.ctl.ap1_yield.active and car.ctl.ap1_yield.signal == ov.SIGNAL_TORQUE


def test_angle_error_needs_a_command_and_motion_away_from_it():
  det = ov.DriverOverrideDetector(ov.SENSITIVITY_BASE_LEVEL)   # the module constants (level 3), not the default
  # command ahead by 6 deg, wheel moving away from it, driver torque pushing it that way
  n = ov.OVERRIDE_ERROR_FRAMES
  sig = run(det, n, angle=0.0, cmd=6.0, rate=-ov.OVERRIDE_ERROR_RATE_DPS, torque=-ov.OVERRIDE_ERROR_TORQUE_NM)
  assert sig == [ov.SIGNAL_NONE] * (n - 1) + [ov.SIGNAL_ANGLE_ERROR]
  det.reset()
  assert set(run(det, 20, angle=0.0, cmd=6.0, rate=+40.0)) == {ov.SIGNAL_NONE}, "wheel catching up to the command"
  det.reset()
  assert set(run(det, 20, angle=0.0, cmd=None, rate=-40.0)) == {ov.SIGNAL_NONE}, "no active command, nothing to oppose"
  det.reset()
  assert set(run(det, 20, angle=0.0, cmd=3.0, rate=-40.0)) == {ov.SIGNAL_NONE}, "error below the threshold"


def test_hands_flag_is_reported_first_and_instantly():
  det = ov.DriverOverrideDetector(ov.SENSITIVITY_BASE_LEVEL)   # the module constants (level 3), not the default
  assert run(det, 1, hands=2, torque=5.0) == [ov.SIGNAL_HANDS]
  assert run(det, 1, hands=3) == [ov.SIGNAL_HANDS]


def test_not_engaged_clears_everything():
  det = ov.DriverOverrideDetector(ov.SENSITIVITY_BASE_LEVEL)   # the module constants (level 3), not the default
  run(det, 2, torque=5.0)
  assert det.update(False, 0, 5.0, 0.0, 0.0) == ov.SIGNAL_NONE
  assert run(det, 1, torque=5.0) == [ov.SIGNAL_NONE], "debounce restarts after a gap"


def test_quiet_flag():
  det = ov.DriverOverrideDetector(ov.SENSITIVITY_BASE_LEVEL)   # the module constants (level 3), not the default
  det.update(True, 0, 0.3, 4.0, 0.0)
  assert det.quiet
  det.update(True, 1, 0.3, 4.0, 0.0)
  assert det.quiet, "hands 1 with torque and rate low is quiet (resume at level 1)"
  for kw in (dict(hands=2), dict(hands=3), dict(torque=1.2), dict(rate=45.0), dict(hands=1, torque=1.2), dict(hands=1, rate=45.0)):
    det.update(True, kw.get("hands", 0), kw.get("torque", 0.0), kw.get("rate", 0.0), 0.0)
    assert not det.quiet, kw


def test_active_command_rate_holds_60_ms_and_uncommanded_rate_stays_20_ms():
  det = ov.DriverOverrideDetector(2)
  th = ov.override_thresholds(2)
  rate, tq = th.rate_dps + 4.0, 1.6          # above the away-torque floor, below the TORQUE threshold
  assert tq < th.torque_nm
  n = ov.OVERRIDE_ACTIVE_RATE_FRAMES
  assert n == 6
  sig = run(det, n, angle=0.0, cmd=2.5, rate=-rate, torque=-tq)
  assert sig == [ov.SIGNAL_NONE] * (n - 1) + [ov.SIGNAL_RATE]
  det.reset()
  # one held torsion-bar sample is about 4 control frames: not enough while a command is active
  assert set(run(det, 4, angle=0.0, cmd=2.5, rate=-rate, torque=-tq)) == {ov.SIGNAL_NONE}
  det.reset()
  sig = run(det, 2, rate=-(th.rate_dps), torque=th.rate_torque_nm, cmd=None)
  assert sig == [ov.SIGNAL_NONE, ov.SIGNAL_RATE], "no active command: RATE still fires on the second frame"


def test_command_reversal_across_the_wheel_does_not_fire_rate():
  # The command starts on one side of the wheel, then reverses across it by more than the command-opened distance,
  # while the wheel is still moving the other way and one torsion-bar sample reads about 1.8 Nm. Hands flag 0.
  det = ov.DriverOverrideDetector(2)
  for _ in range(12):
    det.update(True, 0, 0.2, -4.0, 64.0, 57.0)     # command below the wheel
  sig = []
  for cmd in (62.2, 63.2, 63.2, 63.2, 63.2, 63.2, 63.2, 63.2):
    sig.append(det.update(True, 0, -1.77, -50.0, 60.8, cmd))
  assert set(sig) == {ov.SIGNAL_NONE}, sig
  det.reset()
  # mirrored
  for _ in range(12):
    det.update(True, 0, -0.2, 4.0, -64.0, -57.0)
  sig = []
  for cmd in (-62.2, -63.2, -63.2, -63.2, -63.2, -63.2, -63.2, -63.2):
    sig.append(det.update(True, 0, 1.77, 50.0, -60.8, cmd))
  assert set(sig) == {ov.SIGNAL_NONE}, sig


def test_genuine_driver_override_still_releases_promptly():
  det = ov.DriverOverrideDetector(2)
  # a firm push still releases through TORQUE on the third frame, with a command active
  assert run(det, 3, angle=30.0, cmd=28.0, rate=36.0, torque=3.1) == [ov.SIGNAL_NONE, ov.SIGNAL_NONE, ov.SIGNAL_TORQUE]
  det.reset()
  # the hands flag is still instant
  assert run(det, 1, hands=3, angle=30.0, cmd=28.0, rate=10.0, torque=0.4) == [ov.SIGNAL_HANDS]
  det.reset()
  # a sustained moderate push away from an active command still releases through RATE, on the sixth frame
  th = ov.override_thresholds(2)
  sig = run(det, ov.OVERRIDE_ACTIVE_RATE_FRAMES, angle=33.0, cmd=31.0, rate=th.rate_dps + 4.0, torque=1.7)
  assert sig[-1] == ov.SIGNAL_RATE
  assert set(sig[:-1]) == {ov.SIGNAL_NONE}


# ---- yield: first frame, first signal, hold -----------------------------------------------------

def test_yield_takes_the_first_signal_and_waits_for_quiet():
  y = Ap1DriverYield()
  assert y.update(True, 0, ov.SIGNAL_NONE, True) is False
  assert y.update(True, 0, ov.SIGNAL_TORQUE, False) is True and y.signal == ov.SIGNAL_TORQUE
  # the hands flag arrives later: the pause keeps the signal that started it
  assert y.update(True, 3, ov.SIGNAL_HANDS, False) is True and y.signal == ov.SIGNAL_TORQUE
  for _ in range(AP1_RESUME_HOLD_FRAMES + 20):
    y.update(True, 0, ov.SIGNAL_NONE, False)
  assert y.active, "torque still on the wheel: no resume"
  for i in range(AP1_RESUME_HOLD_FRAMES):
    y.update(True, 0, ov.SIGNAL_NONE, True)
  assert not y.active and y.resumed and y.signal == ov.SIGNAL_NONE


def test_yield_without_detector_arguments_is_the_hands_pause():
  y = Ap1DriverYield()
  assert y.update(True, 3) is True and y.signal == ov.SIGNAL_HANDS
  for _ in range(AP1_RESUME_HOLD_FRAMES):
    y.update(True, 0)
  assert not y.active
  y.update(True, 3)
  assert y.update(False, 3) is False and y.signal == ov.SIGNAL_NONE


# ---- controllers: AP1 Model S / Model X / Pre-AP -----------------------------------------------

class Car:
  """One controller plus a scripted EPAS/wheel state, 100 Hz."""

  def __init__(self, platform):
    self.platform = platform
    self.t = 0
    self.angle = 0.0
    self.torque = 0.0
    self.rate = 0.0
    self.hands = 0
    self.status = "EAC_ACTIVE"
    self.error = "EAC_ERROR_IDLE"
    self.planned = 0.0
    self.v_ego = 15.0
    self.enabled = True
    self.lat = True
    if platform == P:
      self.ctl = PreApCarController(DBC[P], SimpleNamespace(carFingerprint=P, openpilotLongitudinalControl=False))
    else:
      self.ctl = make_controller(long=False, fingerprint=platform)

  def cs(self):
    out = SimpleNamespace(steeringAngleDeg=self.angle, steeringTorque=self.torque, steeringRateDeg=self.rate,
                          vEgo=self.v_ego, gasPressed=False, standstill=False)
    if self.platform == P:
      return SimpleNamespace(out=out, hands_on_level=self.hands, di_gas=0.0, preap_pedal_detected=False,
                             preap_pedal_raw=None, preap_cc_cancel_needed=False, steer_warning=self.error,
                             eac_status=self.status, eac_fault=False)
    return SimpleNamespace(out=out, steer_warning=self.error, hands_on_level=self.hands, eac_fault=False,
                           eac_status=self.status, acc_state=4, das_control_counters=deque(), msg_stw_actn_req={},
                           cluster_stock={}, stock_steer_counters=[(self.t // 2) % 16], stock_ap_active=False)

  def step(self):
    """Return the 0x488 control type sent this frame (None when no 0x488 went out) and its angle."""
    CC = structs.CarControl()
    CC.enabled = self.enabled
    CC.latActive = self.lat
    CC.actuators.steeringAngleDeg = self.planned
    _out, can = self.ctl.update(CC.as_reader(), self.cs(), self.t * 10_000_000)
    self.t += 1
    for f in can:
      addr, dat = (f.address, f.dat) if hasattr(f, "address") else (f[0], f[1])
      if addr == 0x488:
        return dat[2] >> 6, -(((dat[0] & 0x7F) << 8 | dat[1]) - 16384) * 0.1
    return None

  def run(self, n):
    return [self.step() for _ in range(n)]

  def settle(self, n=200):
    """Engaged, planner angle 0, wheel at 0: soft-start and ramp finished."""
    return [x for x in self.run(n) if x is not None]


def frames_until_none(sent):
  for i, x in enumerate(sent):
    if x[0] == 0:
      return i
  return None


@pytest.mark.parametrize("platform", PLATFORMS)
def test_quiet_engaged_driving_is_never_released(platform):
  car = Car(platform)
  sent = car.settle(300)
  assert all(t == 1 for t, _a in sent[-50:])
  car.torque, car.rate = 1.2, 20.0
  sent = [x for x in car.run(200) if x is not None]
  assert all(t == 1 for t, _a in sent)
  assert car.ctl.ap1_yield.active is False


@pytest.mark.parametrize("platform", PLATFORMS)
def test_hard_push_with_hands_flag_zero_releases_within_the_debounce(platform):
  car = Car(platform)
  car.settle()
  car.torque, car.rate = -5.0, -80.0     # hands flag still 0: the case the EPAS flag missed
  sent = [x for x in car.run(12) if x is not None]
  n = frames_until_none(sent)
  assert n is not None and n <= 2, sent        # 0x488 goes out every other frame: <= 3 control frames
  assert car.ctl.ap1_yield.active and car.ctl.ap1_yield.signal in (ov.SIGNAL_TORQUE, ov.SIGNAL_RATE)
  # while the push goes on, every frame is NONE at the measured wheel
  car.angle = -12.0
  sent = [x for x in car.run(60) if x is not None]
  assert all(t == 0 and abs(a - car.angle) < 0.2 for t, a in sent)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_commanded_angle_opposing_a_swerve_stops_at_once(platform):
  car = Car(platform)
  car.planned = 6.0
  car.settle(300)
  car.angle = 6.0
  car.settle(100)
  car.rate = -40.0
  car.torque = -2.0                        # driver pulls the wheel away from the 6 deg command
  car.angle = 0.0
  sent = [x for x in car.run(12) if x is not None]
  assert frames_until_none(sent) is not None
  assert car.ctl.ap1_yield.signal in (ov.SIGNAL_RATE, ov.SIGNAL_ANGLE_ERROR, ov.SIGNAL_TORQUE)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_resume_only_after_the_driver_lets_go(platform):
  car = Car(platform)
  car.settle()
  car.torque = 4.0
  car.run(10)
  assert car.ctl.ap1_yield.active
  car.run(100)
  assert car.ctl.ap1_yield.active, "torque still on the wheel"
  car.torque, car.rate = 0.0, 0.0
  sent = [x for x in car.run(AP1_RESUME_HOLD_FRAMES + 10) if x is not None]
  assert not car.ctl.ap1_yield.active
  assert sent[-1][0] == 1, "lateral is back after the hold"


@pytest.mark.parametrize("platform", PLATFORMS)
def test_override_signal_is_published_by_the_controller(platform):
  car = Car(platform)
  car.settle()
  assert car.ctl.ap1_yield.signal == ov.SIGNAL_NONE
  car.torque = -3.0
  car.run(6)
  assert car.ctl.ap1_yield.signal == ov.SIGNAL_TORQUE


def test_car_state_carries_the_signal_field():
  cs = structs.CarState()
  assert cs.bogpilot.ap1OverrideSignal == 0
  cs.bogpilot.ap1OverrideSignal = ov.SIGNAL_RATE
  assert cs.bogpilot.ap1OverrideSignal == 3
