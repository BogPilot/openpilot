"""Hands pause resume at EPAS hands-on level 1 (AP1 Model S, AP1 Model X, Pre-AP Model S).

The pause still starts at hands level 2 or more, or on the torque, wheel-rate or angle-error signal (override.py).
Level 1 alone never starts it. What changed is the release: the resume hold now counts frames with the hands flag
at 1 or 0 (override.QUIET_HANDS_MAX_LEVEL), and the torque and wheel-rate checks still have to be quiet for the whole
AP1_RESUME_HOLD_FRAMES (0.3 s). Level 3 still pauses steering and keeps the session on AP1; the Pre-AP level 3
lockout lives in preap/engagement.py and the panda and is covered by test_preap_takeover_resume.py, unchanged.
Every controller case drives the real CarController with synthetic EPAS inputs, 100 Hz.
"""
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.car.tesla.compat097 import CANPacker
from openpilot.selfdrive.car.tesla.compat097 import Bus
from openpilot.selfdrive.car.tesla import override as ov
from openpilot.selfdrive.car.tesla.carstate import CarState
from openpilot.selfdrive.car.tesla.hso import AP1_HANDS_ON_LEVEL, AP1_RESUME_HOLD_FRAMES, Ap1DriverYield
from openpilot.selfdrive.car.tesla.tests.test_ap1_override_detector import PLATFORMS, Car, P, S, X  # noqa: F401
from openpilot.selfdrive.car.tesla.tests.test_preap_carstate_controller import _params_dir  # noqa: F401  (autouse fixture)

AP1 = [S, X]
# Pre-AP sends 0x488 every other frame; allow that much slack on top of the hold and the soft-start entry.
SLACK = 4


def first_angle(sent):
  for i, x in enumerate(sent):
    if x is not None and x[0] == 1:
      return i
  return None


def angles(sent):
  return [x for x in sent if x is not None and x[0] == 1]


def paused_car(platform, how="torque"):
  c = Car(platform)
  assert angles(c.settle()), "steering is on before the takeover"
  if how == "torque":
    c.torque, c.rate = 4.0, 60.0
  else:
    c.hands = how
  sent = c.run(30)
  assert sent[-1] is None or [x for x in sent[-6:] if x is not None][-1][0] == 0, "paused"
  assert c.ctl.ap1_yield.active
  return c


# ---- release test (override.DriverOverrideDetector.quiet) -------------------------------------------

def test_quiet_hands_max_level_is_one_below_the_pause():
  assert ov.QUIET_HANDS_MAX_LEVEL == 1
  assert ov.QUIET_HANDS_MAX_LEVEL == AP1_HANDS_ON_LEVEL - 1 == ov.OVERRIDE_HANDS_LEVEL - 1


@pytest.mark.parametrize("level", ov.SENSITIVITY_LEVELS)
def test_quiet_at_hands_0_and_1_only_with_torque_and_rate_low(level):
  det = ov.DriverOverrideDetector(level)
  th = det.thresholds
  for hands in (0, 1):
    det.update(True, hands, th.quiet_torque_nm - 0.01, th.quiet_rate_dps - 0.1, 0.0)
    assert det.quiet, hands
    det.update(True, hands, th.quiet_torque_nm, 0.0, 0.0)
    assert not det.quiet, ("torque", hands)
    det.update(True, hands, 0.0, th.quiet_rate_dps, 0.0)
    assert not det.quiet, ("rate", hands)
    det.update(True, hands, -th.quiet_torque_nm, -th.quiet_rate_dps, 0.0)
    assert not det.quiet, ("negative", hands)
  for hands in (2, 3):
    det.update(True, hands, 0.0, 0.0, 0.0)
    assert not det.quiet, hands


def test_level_1_never_fires_the_detector():
  det = ov.DriverOverrideDetector()
  for _ in range(500):
    assert det.update(True, 1, 0.0, 0.0, 0.0) == ov.SIGNAL_NONE


# ---- Ap1DriverYield with the detector (the wiring both controllers use) ----------------------------

def _yield_step(y, det, hands, torque=0.0, rate=0.0):
  sig = det.update(True, hands, torque, rate, 0.0)
  return y.update(True, hands, sig, det.quiet)


@pytest.mark.parametrize("start", [3, 2])
def test_yield_resumes_after_the_hold_at_level_1(start):
  y, det = Ap1DriverYield(), ov.DriverOverrideDetector()
  for _ in range(20):
    assert _yield_step(y, det, start)
  for i in range(AP1_RESUME_HOLD_FRAMES - 1):
    assert _yield_step(y, det, 1, 0.3, 4.0), i
    assert not y.resumed
  assert not _yield_step(y, det, 1, 0.3, 4.0) and y.resumed


@pytest.mark.parametrize("bad", [dict(torque=1.2), dict(rate=45.0), dict(torque=-1.2), dict(rate=-45.0)])
def test_yield_at_level_1_stays_paused_while_torque_or_rate_is_not_quiet(bad):
  y, det = Ap1DriverYield(), ov.DriverOverrideDetector()
  for _ in range(20):
    _yield_step(y, det, 3)
  for _ in range(AP1_RESUME_HOLD_FRAMES * 10):
    assert _yield_step(y, det, 1, bad.get("torque", 0.0), bad.get("rate", 0.0))
  assert not y.resumed


def test_one_noisy_frame_at_level_1_restarts_the_hold():
  y, det = Ap1DriverYield(), ov.DriverOverrideDetector()
  for _ in range(20):
    _yield_step(y, det, 3)
  for _ in range(AP1_RESUME_HOLD_FRAMES - 1):
    _yield_step(y, det, 1)
  assert _yield_step(y, det, 1, torque=1.5), "torque frame restarts the count"
  for _ in range(AP1_RESUME_HOLD_FRAMES - 1):
    assert _yield_step(y, det, 1)
  assert not _yield_step(y, det, 1) and y.resumed


@pytest.mark.parametrize("hands", [2, 3])
def test_level_2_or_3_during_the_hold_restarts_it(hands):
  y, det = Ap1DriverYield(), ov.DriverOverrideDetector()
  for _ in range(20):
    _yield_step(y, det, 3)
  for _ in range(AP1_RESUME_HOLD_FRAMES - 1):
    _yield_step(y, det, 1)
  assert _yield_step(y, det, hands)
  for _ in range(AP1_RESUME_HOLD_FRAMES - 1):
    assert _yield_step(y, det, 1)
  assert not _yield_step(y, det, 1) and y.resumed


def test_level_1_does_not_start_a_pause():
  y, det = Ap1DriverYield(), ov.DriverOverrideDetector()
  for _ in range(300):
    assert not _yield_step(y, det, 1)


def test_fallback_without_a_detector_counts_level_1_too():
  y = Ap1DriverYield()
  y.update(True, 3)
  for _ in range(AP1_RESUME_HOLD_FRAMES - 1):
    assert y.update(True, 1)
  assert not y.update(True, 1) and y.resumed


# ---- real controllers -----------------------------------------------------------------------------

@pytest.mark.parametrize("platform", PLATFORMS)
def test_level_1_alone_keeps_steering(platform):
  c = Car(platform)
  c.settle()
  c.hands = 1
  sent = [x for x in c.run(300) if x is not None]
  assert all(x[0] == 1 for x in sent), "level 1 does not pause"
  assert not c.ctl.ap1_yield.active


@pytest.mark.parametrize("platform", PLATFORMS)
def test_level_2_starts_the_pause(platform):
  c = Car(platform)
  c.settle()
  c.hands = 2
  sent = [x for x in c.run(100) if x is not None]
  assert sent and all(x[0] == 0 for x in sent[1:]), "NONE from the first frame after level 2"
  assert c.ctl.ap1_yield.active and c.ctl.ap1_yield.signal == ov.SIGNAL_HANDS


@pytest.mark.parametrize("platform", PLATFORMS)
def test_torque_takeover_resumes_at_level_1_after_the_hold(platform):
  c = paused_car(platform, "torque")
  c.torque, c.rate, c.hands = 0.3, 4.0, 1
  sent = c.run(AP1_RESUME_HOLD_FRAMES * 3)
  i = first_angle(sent)
  assert i is not None, "resumes with the hands flag still at 1"
  assert AP1_RESUME_HOLD_FRAMES - 1 <= i <= AP1_RESUME_HOLD_FRAMES + SLACK, i
  assert not c.ctl.ap1_yield.active


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize("bad", [dict(torque=1.2), dict(rate=45.0)])
def test_level_1_with_torque_or_rate_never_resumes(platform, bad):
  c = paused_car(platform, "torque")
  c.hands = 1
  c.torque, c.rate = bad.get("torque", 0.0), bad.get("rate", 0.0)
  sent = c.run(AP1_RESUME_HOLD_FRAMES * 10)
  assert angles(sent) == [], "driver still on the wheel: stays paused"
  assert c.ctl.ap1_yield.active


@pytest.mark.parametrize("platform", AP1)
def test_ap1_level_3_pauses_keeps_the_session_and_resumes_at_level_1(platform):
  c = paused_car(platform, 3)
  assert c.ctl.ap1_yield.signal == ov.SIGNAL_HANDS
  c.angle = 12.0                                  # the driver left the wheel somewhere else
  c.hands = 1
  sent = c.run(AP1_RESUME_HOLD_FRAMES * 3)
  i = first_angle(sent)
  assert i is not None and AP1_RESUME_HOLD_FRAMES - 1 <= i <= AP1_RESUME_HOLD_FRAMES + SLACK, i
  assert abs(sent[i][1] - 12.0) < 1.0, "the first ANGLE after the resume starts from the measured wheel"


@pytest.mark.parametrize("platform", AP1)
def test_ap1_level_3_held_never_resumes(platform):
  c = paused_car(platform, 3)
  assert angles(c.run(500)) == []
  assert c.ctl.ap1_yield.active


@pytest.mark.parametrize("platform", AP1)
@pytest.mark.parametrize("hands", [0, 1, 2, 3])
def test_ap1_carstate_never_sets_steering_disengage_from_the_hands_level(platform, hands):
  cp = SimpleNamespace(carFingerprint=platform)
  cs = CarState(cp)
  parsers = CarState.get_can_parsers(cp)
  chassis = parsers[Bus.chassis]
  addr, dat, _ = CANPacker("tesla_ap1_can").make_can_msg("EPAS_sysStatus", chassis.bus, {"EPAS_handsOnLevel": hands})
  chassis.update([(0, [(addr, dat, chassis.bus)])])
  ret = cs.update(parsers)
  assert int(cs.hands_on_level) == hands
  assert not ret.steeringDisengage, "AP1 level 3 is a pause, not a disengage"
