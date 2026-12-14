"""Blend of the comma GPS and the car's GPS for the map position (car_gps_blend.py, through gps_feed.PositionSource):
both fresh and agreeing, comma rejected, stale car GPS, no car message, comma without a fix, weights, motion, and what
it may never touch. Positions are made up (near 0.5 / -0.5)."""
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


def test_both_fresh_and_agreeing_gives_a_weighted_mean(src):
  src.car(car_msg(100.0))                                 # car standing at the origin
  p = comma(src, 100.2, east=6.0)                          # comma 6 m east, agrees
  e = east_of(p)
  assert 0.5 < e < 6.0 - 0.5 and not src.from_car          # between the two, not either one
  assert e < 3.0                                           # the car weighs a bit more (CAR_SIGMA_M < COMMA_SIGMA_M)


def test_a_worse_car_accuracy_weighs_less():
  def blended(acc):
    s = F.PositionSource(C.CarGpsCheck())
    s.car(car_msg(100.0, acc=acc))
    return east_of(comma(s, 100.2, east=6.0))
  assert blended(10.0) > blended(1.6) + 1.0


def test_rejected_comma_fix_is_not_used(src):
  src.car(car_msg(100.0))
  comma(src, 100.1)
  p = comma(src, 100.2, north=60.0)                        # more than 20 m off the car: rejected
  # what is left is the car position plus 0.1 s of the comma's claimed 12 m/s: nowhere near the 60 m jump
  assert p is not None and src.from_car and dist(pos(p), at()) < 12.0 * 0.1 + 1.0
  assert src.check.rejected == 1


def test_stale_car_gps_is_exactly_as_before(src):
  src.car(car_msg(100.0))
  p = comma(src, 100.0 + C.CAR_GPS_STALE_S + 0.5, east=6.0)
  assert dist(pos(p), at(6.0, 0.0)) < 1e-6 and not src.blend.active


def test_no_car_message_is_exactly_as_before(src):
  for t, e in ((1.0, 0.0), (2.0, 12.0), (3.0, 500.0)):
    p = comma(src, t, east=e)
    assert dist(pos(p), at(e, 0.0)) < 1e-6
  assert not src.blend.active and F.PositionSource(None).blend is None


def test_comma_without_a_fix_uses_the_car(src):
  p = src.car(car_msg(10.0, heading=90.0, speed=10.0))     # cold start: no comma fix yet
  ref = src.check.car_position(10.0)
  assert p is not None and src.from_car and dist(pos(p), ref[:2]) < 0.01


def test_motion_carries_the_estimate_between_fixes(src):
  v = 15.0
  for k in range(6):                                       # driving north at 15 m/s, both GPS agree
    t = 100.0 + k
    src.car(car_msg(t - 0.5, north=v * (t - 0.5 - 0.6), heading=0.0, speed=v))
    p = comma(src, t, north=v * t, speed=v, bearing=0.0)
    assert dist(pos(p), at(0.0, v * t)) < 4.0


def test_far_car_fix_restarts_from_the_car(src):
  src.car(car_msg(100.0))
  comma(src, 100.2, east=6.0)
  src.car(car_msg(101.0, east=-40.0))                      # car moved 40 m (e.g. after a gap): start over there
  assert dist(src.blend._out(), at(-40.0, 0.0)) < 0.01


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
  assert math.isfinite(CB.ACCEL_SIGMA) and CB.RESET_M == C.MAX_DISAGREE_M


def test_blend_skips_a_repeated_car_frame():
  chk = C.CarGpsCheck()
  bl = CB.GpsBlend(chk)
  step = math.degrees(10.0 / C.EARTH_RADIUS_M)
  chk.update_car(int(1e9), 45.0, 0.0, 1.6, 0.0, 10.0)
  a = bl.car(1.0)
  chk.update_car(int(2e9), 45.0 + step, 0.0, 1.6, 0.0, 10.0)
  b = bl.car(2.0)
  p_before = list(bl.p)
  chk.update_car(int(3e9), 45.0 + step, 0.0, 1.6, 0.0, 10.0)   # repeat
  assert chk.repeat
  c = bl.car(3.0)
  assert a is not None and b is not None and c == b and bl.p == p_before
