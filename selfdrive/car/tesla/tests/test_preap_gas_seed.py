"""Pre-AP pedal engage gas seed (preap/gas_seed.py): the driver's last press seeds the zero-torque learner and, when fresh,
continues the driver's accel on the pedal ACQUIRE frame. AP1 has its own seed (long_smooth.py) and is not touched."""
import math
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.car.tesla.preap import gas_seed as gs
from openpilot.selfdrive.car.tesla.preap import long_controller as lc
from openpilot.selfdrive.car.tesla.preap import pedal_controller as pc
from openpilot.selfdrive.car.tesla.preap.engagement import Mode
from openpilot.selfdrive.car.tesla.preap.pedal_can import PedalCommandCounter

K = gs.GAS_SEED_TORQUE_PER_DI
V = 7.5   # m/s, the logged first engage
SET = 12.0   # m/s, a set well above V


@pytest.fixture(autouse=True)
def _fresh_learner(monkeypatch):
  pc.get_zero_torque().__init__()
  monkeypatch.setattr(lc, "di_to_pedal", lambda di: 2.44 + di / 0.983)   # no Params read for the pedal transform
  yield
  pc.get_zero_torque().__init__()


def _press(seed, frames=50, pedal=22.0, torque=58.0, accel=1.3, v=V):
  for _ in range(frames):
    seed.observe(True, v, accel, pedal, torque)
  seed.observe(False, v, accel, -2.0, torque)   # release frame freezes the press


# ---- PreAPGasSeed ----

def test_press_gives_the_zero_torque_estimate():
  s = gs.PreAPGasSeed()
  _press(s)
  assert s.zero_torque_est == pytest.approx(22.0 - 58.0 / K)
  assert s.accel_peak == pytest.approx(1.3)


def test_no_press_or_short_press_gives_nothing():
  s = gs.PreAPGasSeed()
  assert s.engage_seed(0.5, V, 1.1, set_speed=SET) == (0.0, None)
  _press(s, frames=gs.GAS_SEED_MIN_SAMPLES - 1)
  assert s.zero_torque_est is None
  assert s.engage_seed(0.5, V, 1.1, set_speed=SET) == (0.0, None)


def test_only_positive_torque_samples_count():
  s = gs.PreAPGasSeed()
  _press(s, torque=-20.0)                       # regen while "pressed": not on the linear part of the pedal map
  assert s.zero_torque_est is None
  _press(s, torque=gs.GAS_SEED_TORQUE_MAX + 1)  # out of range
  assert s.zero_torque_est is None
  _press(s, torque=float("nan"))
  assert s.zero_torque_est is None


def test_slow_or_nonfinite_samples_are_ignored():
  s = gs.PreAPGasSeed()
  _press(s, v=gs.GAS_SEED_MIN_SPEED - 0.1)
  assert s.zero_torque_est is None
  _press(s, pedal=float("nan"))
  assert s.zero_torque_est is None


def test_lift_samples_read_low_not_high():
  s = gs.PreAPGasSeed()
  for _ in range(40):
    s.observe(True, V, 1.3, 22.0, 58.0)
  for _ in range(10):                           # pedal already falling, torque still up: low per-sample estimates
    s.observe(True, V, 1.3, 8.0, 40.0)
  s.observe(False, V, 1.2, -2.0, 13.0)
  assert s.zero_torque_est <= 22.0 - 58.0 / K + 1e-9


def test_estimate_is_capped():
  s = gs.PreAPGasSeed()
  _press(s, pedal=60.0, torque=10.0)
  _, zt = s.engage_seed(0.5, V, 1.1, set_speed=SET)
  assert zt == gs.GAS_SEED_ZERO_TORQUE_MAX


def test_accel_seed_is_never_above_the_request_or_the_envelope():
  for request, a_max, want in ((0.3, 1.1, 0.3), (2.0, 1.1, 1.1), (2.0, 3.0, 1.3)):
    s = gs.PreAPGasSeed()
    _press(s, accel=1.3)
    seed, _ = s.engage_seed(request, V, a_max, set_speed=SET)
    assert seed == pytest.approx(want)


def test_braking_request_gets_no_accel_seed_but_keeps_the_zero_torque():
  s = gs.PreAPGasSeed()
  _press(s)
  seed, zt = s.engage_seed(-0.2, V, 1.1, set_speed=SET)
  assert seed == 0.0 and zt == pytest.approx(22.0 - 58.0 / K)


def test_accel_seed_is_used_once_and_only_while_fresh():
  s = gs.PreAPGasSeed()
  _press(s)
  assert s.engage_seed(0.5, V, 1.1, set_speed=SET)[0] > 0.0
  assert s.engage_seed(0.5, V, 1.1, set_speed=SET)[0] == 0.0, "second ACQUIRE (retry) does not continue the old press"
  s = gs.PreAPGasSeed()
  _press(s)
  for _ in range(int(gs.GAS_SEED_HOLD_S / s.dt) + 2):
    s.observe(False, V, -0.2, -2.0, -20.0)
  seed, zt = s.engage_seed(0.5, V, 1.1, set_speed=SET)
  assert seed == 0.0 and zt is not None, "engage from a coast: zero torque only"


def test_estimate_ages_out():
  s = gs.PreAPGasSeed()
  _press(s)
  for _ in range(int(gs.GAS_SEED_TRIM_HOLD_S / s.dt) + 2):
    s.observe(False, V, -0.2, -2.0, -20.0)
  assert s.engage_seed(0.5, V, 1.1, set_speed=SET) == (0.0, None)


def test_below_min_speed_at_engage_gives_nothing():
  s = gs.PreAPGasSeed()
  _press(s)
  assert s.engage_seed(0.5, gs.GAS_SEED_MIN_SPEED - 0.1, 1.1, set_speed=SET) == (0.0, None)


# ---- PedalZeroTorque.seed ----

def test_learner_seed_never_lowers_a_learned_value():
  zt = pc.PedalZeroTorque()
  zt.seed(12.0)
  assert zt.value == 12.0 and zt._target == 12.0
  zt.seed(9.0)
  assert zt.value == 12.0
  zt.seed(float("nan"))
  assert zt.value == 12.0


def test_seeded_learner_does_not_drift_back_to_zero():
  """The learner moves its value toward _target once settled; the seed sets both so it holds where it was put."""
  zt = pc.PedalZeroTorque()
  zt.seed(12.0)
  for _ in range(200):
    zt.update(5.0, 12.5, 13.0, control_active=True, accel_command=0.0)   # positive torque: not an observation
  assert zt.value == pytest.approx(12.0)


# ---- PreAPLongController ----

def _cs():
  fb = SimpleNamespace(available=True, interceptor_state=0, idx=0, torque_level=0.0, interceptor_value=0.0)
  return SimpleNamespace(out=SimpleNamespace(vEgo=V, aEgo=0.0, gasPressed=False), preap_fsm_mode=int(Mode.FULL),
                         real_brake_pressed=False, preap_panda_gas_pressed=False, preap_gas_clear_updates=10,
                         preap_standstill_hold=False, pedal=fb, pedal_interceptor_value=0.0, pedal_bus=2,
                         preap_pedal_bus_ok=True, cruise_buttons=0, prev_cruise_buttons=0, pedal_unavailable=False)


def _cc(on, accel, set_speed=SET):
  return SimpleNamespace(enabled=on, longActive=on, actuators=SimpleNamespace(accel=accel), orientationNED=[],
                         hudControl=SimpleNamespace(setSpeed=set_speed))


def _drive(press, request=0.5, engage_frames=4, a_ego=1.3, set_speed=SET):
  ctl = lc.PreAPLongController(PedalCommandCounter(), lambda: 2)
  ctl._personality_cache, ctl._personality_read_mono = 1, 1e18
  cs, frame = _cs(), 0
  if press:
    for _ in range(60):
      cs.out.gasPressed, cs.out.aEgo = True, a_ego
      cs.pedal_interceptor_value = cs.pedal.interceptor_value = 22.0
      cs.pedal.torque_level = 58.0
      cs.pedal.idx = (cs.pedal.idx + 1) % 16
      ctl.update(_cc(False, 0.0), cs, frame, long_ok=True)
      frame += 1
  cs.out.gasPressed = False
  cs.pedal_interceptor_value = cs.pedal.interceptor_value = 0.0
  cs.pedal.torque_level = 0.0
  for _ in range(5):                             # released, not engaged yet
    cs.pedal.idx = (cs.pedal.idx + 1) % 16
    ctl.update(_cc(False, 0.0), cs, frame, long_ok=True)
    frame += 1
  firsts = []
  for _ in range(engage_frames):
    cs.pedal.idx = (cs.pedal.idx + 1) % 16
    ctl.update(_cc(True, request, set_speed), cs, frame, long_ok=True)
    if ctl.pedal_authority.state == lc.PedalAuthorityState.ACTIVE:   # from the ACQUIRE frame on
      firsts.append((ctl.prev_pedal_di, ctl.vdas.jerk_limiter.a_limited, ctl.engage_seed_accel))
    frame += 1
  return ctl, firsts


def test_no_press_is_the_old_start():
  ctl, firsts = _drive(press=False)
  assert pc.get_zero_torque().value == 0.0
  assert ctl.engage_seed_accel == 0.0
  assert firsts[0][0] <= 0.9 + 1e-9, "starts at max(pedal reading, zero torque) = 0 and climbs at the grace pedal ramp"


def test_press_seeds_the_learner_and_the_pedal_start():
  ctl, firsts = _drive(press=True)
  est = 22.0 - 58.0 / K
  assert pc.get_zero_torque().value == pytest.approx(est)
  assert firsts[0][0] >= est - 1e-6, "the pedal starts at or above the measured zero torque, not near 0 DI"
  assert 0.0 < ctl.engage_seed_accel <= 0.5


def test_seeded_command_never_exceeds_the_request():
  for request in (0.0, 0.2, 0.5):
    _, firsts = _drive(press=True, request=request, engage_frames=60)
    assert all(a <= request + 1e-9 for _, a, _ in firsts), request


def test_braking_request_starts_from_zero_accel():
  ctl, firsts = _drive(press=True, request=-0.5, engage_frames=10)
  assert ctl.engage_seed_accel == 0.0
  assert all(a <= 1e-9 for _, a, _ in firsts)


# ---- no accel carry-over at or above the set speed ----

def test_below_set_speed_margin_and_no_set():
  m = gs.GAS_SEED_AT_SET_MARGIN
  assert m == pytest.approx(0.5 * 0.44704)
  assert gs.below_set_speed(V, V + m + 0.01)
  assert not gs.below_set_speed(V, V + m - 0.01), "within 0.5 mph of the set counts as at the set"
  assert not gs.below_set_speed(V, V)
  assert not gs.below_set_speed(V, V - 1.0)
  for no_set in (0.0, -1.0, 255.0 / 3.6, float("nan"), float("inf")):
    assert not gs.below_set_speed(V, no_set), no_set


@pytest.mark.parametrize("set_speed", [V - 1.0, V, V + 0.2, 0.0, 255.0 / 3.6])
def test_no_accel_seed_at_or_above_set_but_the_zero_torque_seed_stays(set_speed):
  s = gs.PreAPGasSeed()
  _press(s)
  seed, zt = s.engage_seed(0.5, V, 1.1, set_speed=set_speed)
  assert seed == 0.0
  assert zt == pytest.approx(22.0 - 58.0 / K)


def test_accel_seed_still_applies_below_set():
  s = gs.PreAPGasSeed()
  _press(s)
  seed, zt = s.engage_seed(0.5, V, 1.1, set_speed=V + gs.GAS_SEED_AT_SET_MARGIN + 0.05)
  assert seed == pytest.approx(0.5) and zt is not None


@pytest.mark.parametrize("set_speed", [V - 1.0, V, V + 0.2, 0.0])
def test_controller_at_or_above_set_seeds_the_learner_only(set_speed):
  ctl, firsts = _drive(press=True, set_speed=set_speed, engage_frames=20)
  est = 22.0 - 58.0 / K
  assert ctl.engage_seed_accel == 0.0
  assert all(a <= 1e-9 for _, a, _ in firsts[:1]), "starts from 0 commanded accel, as before"
  assert pc.get_zero_torque().value == pytest.approx(est), "learner seed applies at or above the set too"
  assert firsts[0][0] >= est - 1e-6, "the pedal still starts at the measured zero torque"


def test_controller_below_set_continues_the_press():
  ctl, _ = _drive(press=True, set_speed=V + 1.0)
  assert 0.0 < ctl.engage_seed_accel <= 0.5
  assert pc.get_zero_torque().value == pytest.approx(22.0 - 58.0 / K)


def test_controller_capnp_carcontrol_without_a_set_gets_no_accel_seed():
  """A CarControl with hudControl.setSpeed left at 0 (as in the other Pre-AP tests) reads as no set."""
  from openpilot.selfdrive.car.tesla.compat097 import structs
  cc = structs.CarControl.new_message(enabled=True, longActive=True).as_reader()
  assert float(cc.hudControl.setSpeed) == 0.0
  assert not gs.below_set_speed(V, float(cc.hudControl.setSpeed))


def test_preap_does_not_import_the_ap1_seed():
  import ast
  tree = ast.parse(open(lc.__file__).read())
  names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
  names += [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
  assert not any("long_smooth" in n for n in names)
