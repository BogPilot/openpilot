"""Tesla-primary map position selector (car_gps_blend.py, through gps_feed.PositionSource):
car primary when fresh, phase-independence, transient comma jump ignored, persistent substantial disagreement fallback,
stale/frozen/missing car GPS fallback, recovery hysteresis and smooth handoff, repeated car frames, and module purity.
Positions are synthetic (near 0.5 / -0.5)."""
import ast
import math
import pathlib

import pytest

from openpilot.system.bogpilot import car_gps_blend as CB
from openpilot.system.bogpilot import car_gps_check as C
from openpilot.system.bogpilot.osm import gps_feed as F
from openpilot.system.bogpilot.tests.test_car_gps_check import at, car_msg, comma, dist


def pos(p):
  return p["latitude"], p["longitude"]


def east_of(p):
  return C.offset_m(*at(), *pos(p))[0]


@pytest.fixture
def src():
  return F.PositionSource(C.CarGpsCheck())


def test_blend_is_on_by_default(src):
  assert CB.BLEND_CAR_GPS and src.blend is not None


def test_fresh_car_is_primary_and_phase_independent(src):
  src.car(car_msg(100.0))                                  # car standing at origin
  p1 = comma(src, 100.01, east=6.0)                        # comma arrives right after car
  p2 = comma(src, 100.91, east=6.0)                        # comma arrives just before next car
  assert abs(east_of(p1)) < 1e-6 and not src.from_car      # exact car position, zero comma pull
  assert abs(east_of(p2)) < 1e-6 and not src.from_car      # zero phase-dependent wobble
  assert src.blend.using_car


def test_lag_still_learned_while_car_is_primary(src):
  v = 15.0
  true_lag = 0.8
  for k in range(C.LAG_MIN_PAIRS + 2):
    t = 100.0 + k
    src.car(car_msg(t - 0.3, north=v * (t - 0.3 - true_lag), heading=0.0, speed=v))
    p = comma(src, t, north=v * t, speed=v, bearing=0.0)
    assert src.blend.using_car
    assert dist(pos(p), src.check.car_position(t)[:2]) < 1e-6
  assert src.check.settled
  assert abs(src.check.lag() - true_lag) < 0.05


def test_transient_comma_jump_does_not_override_car(src):
  src.car(car_msg(100.0))
  comma(src, 100.1)
  p = comma(src, 100.2, north=60.0)                        # >20 m jump: rejected, car stays primary
  assert p is not None and src.from_car and dist(pos(p), at()) < 1e-6
  assert src.check.rejected == 1
  assert not src.blend.car_suspect


def test_persistent_substantial_disagreement_falls_back_to_comma_and_recovers(src):
  v = 10.0
  # Car stuck 80 m east while comma drives smoothly north at 10 m/s
  for k in range(CB.PERSISTENT_DISAGREE_COUNT):
    t = 100.0 + k
    src.car(car_msg(t - 0.1, east=80.0, north=v * (t - 0.1 - C.LAG_PRIOR_S), heading=0.0, speed=v))
    p = comma(src, t, east=0.0, north=v * t, speed=v, bearing=0.0, h_acc=3.0)   # tight reported accuracy, car moving
    if k < CB.PERSISTENT_DISAGREE_COUNT - 1:
      assert src.blend.using_car and src.from_car
      assert abs(east_of(p) - 80.0) < 1.0
    else:
      assert src.blend.car_suspect and not src.blend.using_car and not src.from_car
      assert abs(east_of(p)) < 1e-6                        # fell back to comma cleanly

  # Recovery requires RECOVER_COUNT consecutive agreeing fixes
  for k in range(CB.RECOVER_COUNT):
    t = 100.0 + CB.PERSISTENT_DISAGREE_COUNT + k
    src.car(car_msg(t - 0.1, east=0.0, north=v * (t - 0.1 - C.LAG_PRIOR_S), heading=0.0, speed=v))
    p = comma(src, t, east=0.0, north=v * t, speed=v, bearing=0.0, h_acc=3.0)
    if k < CB.RECOVER_COUNT - 1:
      assert src.blend.car_suspect and not src.blend.using_car
    else:
      assert not src.blend.car_suspect and src.blend.using_car


def test_wild_jumping_comma_never_marks_car_suspect(src):
  # Seed a trusted heading, then comma alternates +80 m / -80 m while stationary: not self-consistent, car stays primary
  src.car(car_msg(99.0))
  comma(src, 99.1)
  for k in range(CB.PERSISTENT_DISAGREE_COUNT + 3):
    t = 100.0 + k
    src.car(car_msg(t - 0.1))
    jump = 80.0 if k % 2 == 0 else -80.0
    p = comma(src, t, east=jump, speed=0.0, bearing=0.0)
    assert src.blend.using_car and not src.blend.car_suspect
    assert abs(east_of(p)) < 1e-6


def test_stale_car_gps_falls_back_to_comma_and_recovers_with_hysteresis_and_fade(src):
  src.car(car_msg(100.0))
  p0 = comma(src, 100.2, east=6.0)
  assert abs(east_of(p0)) < 1e-6 and src.blend.using_car

  # Car goes stale (> CAR_GPS_STALE_S): smoothly fades to comma (6 m east)
  t_stale = 100.0 + C.CAR_GPS_STALE_S + 0.5
  p_stale = comma(src, t_stale, east=6.0)
  assert not src.blend.using_car
  assert 0.5 < east_of(p_stale) < 5.5                      # smooth handoff on car->comma
  p_stale2 = comma(src, t_stale + CB.HANDOFF_S + 0.1, east=6.0)
  assert abs(east_of(p_stale2) - 6.0) < 1e-6               # settled on comma

  # Car returns: 1st fresh fix stays on comma (hysteresis), 2nd switches back with smooth fade
  t_rec = t_stale + CB.HANDOFF_S + 1.0
  src.car(car_msg(t_rec))
  p_r1 = comma(src, t_rec + 0.1, east=6.0)
  assert not src.blend.using_car and abs(east_of(p_r1) - 6.0) < 1e-6
  src.car(car_msg(t_rec + 1.0))
  p_r2 = comma(src, t_rec + 1.1, east=6.0)
  assert src.blend.using_car and 0.5 < east_of(p_r2) < 5.5
  src.car(car_msg(t_rec + 1.0 + CB.HANDOFF_S + 0.5))
  p_r3 = comma(src, t_rec + 1.1 + CB.HANDOFF_S + 0.5, east=6.0)
  assert src.blend.using_car and abs(east_of(p_r3)) < 1e-6


def test_no_car_message_is_exactly_as_before(src):
  for t, e in ((1.0, 0.0), (2.0, 12.0), (3.0, 500.0)):
    p = comma(src, t, east=e)
    assert dist(pos(p), at(e, 0.0)) < 1e-6
  assert not src.blend.active and F.PositionSource(None).blend is None


def test_comma_without_a_fix_uses_the_car(src):
  p = src.car(car_msg(10.0, heading=90.0, speed=10.0))     # cold start: no comma fix yet
  ref = src.check.car_position(10.0)
  assert p is not None and src.from_car and dist(pos(p), ref[:2]) < 0.01


def test_blend_off_is_the_cross_check(monkeypatch):
  monkeypatch.setattr(CB, "BLEND_CAR_GPS", False)
  s = F.PositionSource(C.CarGpsCheck())
  s.car(car_msg(100.0))
  assert dist(pos(comma(s, 100.2, east=6.0)), at(6.0, 0.0)) < 1e-6
  monkeypatch.setattr(C, "SUBSTITUTE_CAR_GPS", False)
  assert F.PositionSource(C.CarGpsCheck()).blend is None   # reject-only means no car position at all


def test_pure_module():
  tree = ast.parse(pathlib.Path(CB.__file__).read_text())
  mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
  mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
  assert mods <= {"__future__", "math", "openpilot.system.bogpilot"}
  assert CB.HANDOFF_MAX_M == C.MAX_DISAGREE_M


def test_repeated_car_frame_advances_smoothly():
  chk = C.CarGpsCheck()
  bl = CB.GpsBlend(chk)
  step = math.degrees(10.0 / C.EARTH_RADIUS_M)
  chk.update_car(int(1e9), 45.0, 0.0, 1.6, 0.0, 10.0)
  a = bl.car(1.0)
  chk.update_car(int(2e9), 45.0 + step, 0.0, 1.6, 0.0, 10.0)
  b = bl.car(2.0)
  chk.update_car(int(3e9), 45.0 + step, 0.0, 1.6, 0.0, 10.0)   # repeat: keeps t=2.0, advances to t=3.0
  assert chk.repeat
  c = bl.car(3.0)
  assert a is not None and b is not None and c is not None
  assert abs(C.offset_m(*b, *c)[1] - 10.0) < 0.2


def test_car_suspect_still_publishes_car_when_comma_silent_or_loses_fix(src):
  # Establish a trusted heading first, then build persistent >50 m disagreement so car_suspect becomes True
  src.last_bearing = 0.0
  for k in range(6):
    t = 100.0 + k
    src.car(car_msg(t, east=0.0, north=0.0, speed=0.0, heading=0.0))
    comma(src, t + 0.1, east=80.0, north=0.0, speed=0.0)
  # A stopped car with comma fixes that report no accuracy (h_acc 0.0) never marks the fresh car fix suspect.
  assert not src.blend.car_suspect and src.blend.using_car
  src.blend.car_suspect = True   # suspect state reached earlier (moving, tight comma accuracy): check the silent paths
  # 1) Comma loses fix (has_fix=False): must still publish fresh car fix
  p_nofix = src.comma(0.0, 0.0, False, 1.0, 0.0, 0.0, fix_t=105.5)
  assert p_nofix is not None and dist(pos(p_nofix), at(0.0, 0.0)) < 1.0
  # 2) Comma goes silent past COMMA_MISSING_S: PositionSource.car() must still publish fresh car fix
  p_silent = src.car(car_msg(108.5, east=0.0, north=0.0, speed=0.0, heading=0.0))
  assert p_silent is not None and dist(pos(p_silent), at(0.0, 0.0)) < 1.0


def test_car_frames_during_comma_handoff_do_not_disturb_handoff_state(src):
  # Start on car, then force fallback to comma via stale car, then recover with 2 agreeing fixes to trigger handoff
  src.car(car_msg(100.0, east=0.0, north=0.0, speed=0.0, heading=0.0))
  comma(src, 100.2, east=0.0, north=0.0, speed=0.0)
  # Car goes stale -> comma
  comma(src, 104.0, east=10.0, north=0.0, speed=0.0)
  assert src.blend.source == "comma"
  # Car returns and agrees for RECOVER_COUNT=2 fixes -> starts comma->car handoff at t=106.2
  src.car(car_msg(105.0, east=0.0, north=0.0, speed=0.0, heading=0.0))
  comma(src, 105.2, east=10.0, north=0.0, speed=0.0)
  src.car(car_msg(106.0, east=0.0, north=0.0, speed=0.0, heading=0.0))
  comma(src, 106.2, east=10.0, north=0.0, speed=0.0)
  assert src.blend.source == "car"
  assert src.blend.handoff_t == 106.2
  saved_offset = src.blend.handoff_offset
  # Intervening car frames while comma is still fresh must NOT disturb handoff_t/handoff_offset
  assert src.car(car_msg(107.0, east=0.0, north=0.0, speed=0.0, heading=0.0)) is None
  assert src.blend.handoff_t == 106.2
  assert src.blend.handoff_offset == saved_offset


def test_stationary_cold_start_comma_fix_without_accuracy_never_overrides_car(src):
  # Stopped car, fresh 2 m Tesla fix; comma cold-start fix ~200 m off reporting h_acc 0.0, steady for many seconds.
  src.last_bearing = 0.0
  for k in range(20):
    t = 100.0 + k
    src.car(car_msg(t - 0.1, acc=2.0, speed=0.0, heading=0.0))
    p = comma(src, t, east=200.0, north=0.0, speed=0.0, h_acc=0.0)
    assert not src.blend.car_suspect
    assert src.blend.using_car
    assert p is not None and abs(east_of(p)) < 1e-6


def test_stationary_comma_fix_with_tight_accuracy_never_overrides_car(src):
  src.last_bearing = 0.0
  for k in range(12):
    t = 100.0 + k
    src.car(car_msg(t - 0.1, acc=2.0, speed=0.0, heading=0.0))
    p = comma(src, t, east=200.0, north=0.0, speed=0.0, h_acc=4.0)
    assert not src.blend.car_suspect and src.blend.using_car
    assert abs(east_of(p)) < 1e-6


def test_moving_comma_fix_without_accuracy_never_overrides_car(src):
  v = 10.0
  for k in range(12):
    t = 100.0 + k
    src.car(car_msg(t - 0.1, east=80.0, north=v * (t - 0.1 - C.LAG_PRIOR_S), heading=0.0, speed=v))
    comma(src, t, east=0.0, north=v * t, speed=v, bearing=0.0, h_acc=0.0)
    assert not src.blend.car_suspect and src.blend.using_car


def test_moving_comma_fix_with_loose_accuracy_never_overrides_car(src):
  v = 10.0
  for k in range(12):
    t = 100.0 + k
    src.car(car_msg(t - 0.1, east=80.0, north=v * (t - 0.1 - C.LAG_PRIOR_S), heading=0.0, speed=v))
    comma(src, t, east=0.0, north=v * t, speed=v, bearing=0.0, h_acc=CB.SUSPECT_MAX_COMMA_H_ACC_M + 5.0)
    assert not src.blend.car_suspect and src.blend.using_car


def test_stale_car_gps_still_falls_back_to_comma_without_accuracy(src):
  src.car(car_msg(100.0, acc=2.0))
  comma(src, 100.2, east=6.0, speed=0.0)
  assert src.blend.using_car
  t_stale = 100.0 + C.CAR_GPS_STALE_S + 0.5
  comma(src, t_stale, east=6.0, speed=0.0, h_acc=0.0)
  assert not src.blend.using_car and src.blend.source == "comma"


def test_frozen_car_gps_while_moving_falls_back_to_comma(src):
  v = 10.0
  # car GPS repeats one position while the car drives north at 10 m/s
  t = 100.0
  src.car(car_msg(t, north=0.0, heading=0.0, speed=v))
  for k in range(1, C.MAX_REPEATS + 3):
    t = 100.0 + k
    src.car(car_msg(t, north=0.0, heading=0.0, speed=v))
  assert src.check.frozen
  p = comma(src, t + 0.2, north=v * (t + 0.2), speed=v, bearing=0.0, h_acc=0.0)
  assert p is not None and not src.blend.using_car and src.blend.source == "comma"
  assert not src.from_car
