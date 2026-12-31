"""Car GPS cross-check for the map position (car_gps_check.py) and the feed that uses it (gps_feed.PositionSource):
agree, disagree, stale car GPS, no car message, comma with no fix, the lag, and what it may never touch.
Positions are made up (near 0.5 / -0.5)."""
import ast
import math
import pathlib
from types import SimpleNamespace as NS

import pytest

from openpilot.system.bogpilot import car_gps_blend as CB
from openpilot.system.bogpilot import car_gps_check as C
from openpilot.system.bogpilot.osm import gps_feed as F

LAT0, LON0 = 0.5, -0.5
SEC = 1_000_000_000


def at(east=0.0, north=0.0):
  return C.moved(LAT0, LON0, east, north)


def car_msg(t, east=0.0, north=0.0, acc=1.6, heading=0.0, speed=0.0):
  lat, lon = at(east, north)
  return NS(frameNanos=int(t * SEC), latitude=lat, longitude=lon, accuracy=acc, heading=heading, speed=speed)


def feed_car(chk, t, **kw):
  m = car_msg(t, **kw)
  return chk.update_car(m.frameNanos, m.latitude, m.longitude, m.accuracy, m.heading, m.speed)


def dist(a, b):
  return math.hypot(*C.offset_m(a[0], a[1], b[0], b[1]))


# --- the check

def test_agree_when_close():
  chk = C.CarGpsCheck()
  feed_car(chk, 100.0)
  assert chk.check(100.2, *at(8.0, 0.0)) == C.AGREE
  assert chk.rejected == 0


def test_disagree_when_more_than_20_m_off():
  chk = C.CarGpsCheck()
  feed_car(chk, 100.0)
  assert chk.check(100.2, *at(C.MAX_DISAGREE_M + 1.0, 0.0)) == C.DISAGREE
  assert chk.check(100.4, *at(0.0, -94.0)) == C.DISAGREE
  assert chk.rejected == 2
  assert chk.check(100.6, *at(0.0, C.MAX_DISAGREE_M - 1.0)) == C.AGREE


def test_stale_car_gps_means_no_check():
  chk = C.CarGpsCheck()
  feed_car(chk, 100.0)
  assert chk.check(100.0 + C.CAR_GPS_STALE_S + 0.1, *at(0.0, 90.0)) == C.NO_CHECK
  assert chk.car_position(100.0 + C.CAR_GPS_STALE_S + 0.1) is None


def test_no_car_message_means_no_check():
  chk = C.CarGpsCheck()
  assert chk.check(5.0, *at(0.0, 90.0)) == C.NO_CHECK
  assert not chk.update_car(0, *at(), 1.6, 0.0, 0.0)               # frame time 0: the car never sent the frame
  assert chk.check(5.0, *at(0.0, 90.0)) == C.NO_CHECK
  assert chk.car_position(5.0) is None


@pytest.mark.parametrize("acc", [0.0, C.MAX_CAR_ACCURACY_M + 0.2, float("nan")])
def test_car_fix_without_a_usable_accuracy_is_not_used(acc):
  chk = C.CarGpsCheck()
  assert feed_car(chk, 100.0, acc=acc)
  assert chk.check(100.1, *at(0.0, 90.0)) == C.NO_CHECK


def test_car_fix_without_speed_is_not_used():
  chk = C.CarGpsCheck()
  feed_car(chk, 100.0, speed=float("nan"), heading=float("nan"))   # no fresh 0x2F8: cannot be moved to the comma time
  assert chk.check(100.1, *at(0.0, 90.0)) == C.NO_CHECK


def test_bad_positions_are_not_used():
  for lat, lon in ((0.0, 0.0), (91.0, 0.0), (0.0, 181.0), (float("nan"), 1.0)):
    chk = C.CarGpsCheck()
    chk.update_car(SEC, lat, lon, 1.6, 0.0, 0.0)
    assert chk.check(1.1, *at()) == C.NO_CHECK


def test_frozen_car_fix_while_moving_is_not_used():
  chk = C.CarGpsCheck()
  feed_car(chk, 100.0, heading=0.0, speed=15.0)
  feed_car(chk, 101.0, heading=0.0, speed=15.0)                    # same position once: a repeat, still used
  assert chk.repeat and not chk.frozen
  feed_car(chk, 102.0, heading=0.0, speed=15.0)                    # twice, 15 m/s: not live
  assert chk.frozen and chk.check(102.1, *at(0.0, 90.0)) == C.NO_CHECK
  feed_car(chk, 103.0, north=45.0, heading=0.0, speed=15.0)
  assert not chk.frozen


def test_same_frame_twice_is_one_update():
  chk = C.CarGpsCheck()
  assert feed_car(chk, 100.0)
  assert not feed_car(chk, 100.0)


def test_moving_car_fix_is_moved_to_the_comma_time_and_the_lag_is_learned():
  # 30 m/s north; the car's frame is 0.9 s behind the comma every time (the comma is 27 m further on)
  chk = C.CarGpsCheck()
  v, lag = 30.0, 0.9
  for k in range(12):
    t_car = 100.0 + k
    feed_car(chk, t_car, north=v * t_car, heading=0.0, speed=v)
    t_comma = t_car + 0.3
    assert chk.check(t_comma, *at(0.0, v * (t_comma + lag))) == C.AGREE, k
  assert chk.settled and chk.lag() == pytest.approx(lag, abs=0.02)
  # a 25 m sideways jump is caught at speed
  t_car = 112.0
  feed_car(chk, t_car, north=v * t_car, heading=0.0, speed=v)
  assert chk.check(t_car + 0.3, *at(25.0, v * (t_car + 0.3 + lag))) == C.DISAGREE
  # the moved car position is where the comma should have been
  p = chk.car_position(t_car + 0.3)
  assert dist(p, at(0.0, v * (t_car + 0.3 + lag))) < 0.5 and p[2] == pytest.approx(0.0)


def test_unmeasured_lag_does_not_reject_a_healthy_fix_at_highway_speed():
  chk = C.CarGpsCheck()
  v = 35.0
  feed_car(chk, 100.0, north=v * 100.0, heading=0.0, speed=v)
  assert not chk.settled
  # the comma is C.LAG_MAX_S ahead of the car frame (largest lag), 52 m: still agrees until the lag is measured
  assert chk.check(100.0, *at(0.0, v * (100.0 + C.LAG_MAX_S))) == C.AGREE


def test_pure_module():
  tree = ast.parse(pathlib.Path(C.__file__).read_text())
  mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
  mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
  assert mods <= {"__future__", "math", "collections"}


# --- the position source (mapd feed and Mapbox filler)

def comma(src, t, east=0.0, north=0.0, has_fix=True, speed=12.0, bearing=0.0, h_acc=0.0):
  lat, lon = at(east, north)
  return src.comma(lat, lon, has_fix, h_acc, speed, bearing, "qcomdiag", t)


def test_source_uses_the_comma_when_both_agree(monkeypatch):
  monkeypatch.setattr(CB, "BLEND_CAR_GPS", False)        # cross-check only (with the blend: test_car_gps_blend.py)
  src = F.PositionSource(C.CarGpsCheck())
  src.car(car_msg(100.0))
  p = comma(src, 100.2, east=5.0)
  assert p is not None and not src.from_car and dist((p["latitude"], p["longitude"]), at(5.0, 0.0)) < 0.01


def test_source_replaces_a_disagreeing_comma_fix_with_the_car_position(monkeypatch):
  monkeypatch.setattr(CB, "BLEND_CAR_GPS", False)
  src = F.PositionSource(C.CarGpsCheck())
  src.car(car_msg(100.0))
  comma(src, 100.1)                                                  # trusted heading from the comma
  p = comma(src, 100.2, north=60.0)
  assert p is not None and src.from_car and dist((p["latitude"], p["longitude"]), at()) < 0.01
  assert p["bearing"] == 0.0                                         # heading held (the car is standing)
  monkeypatch.setattr(C, "SUBSTITUTE_CAR_GPS", False)
  assert comma(src, 100.3, north=60.0) is None                       # reject only: no position at all


def test_source_uses_the_car_while_the_comma_has_no_fix():
  src = F.PositionSource(C.CarGpsCheck())
  p = src.car(car_msg(10.0, north=0.0, heading=90.0, speed=10.0))    # cold start: no comma fix yet
  assert p is not None and src.from_car and p["bearing"] == 90.0
  assert comma(src, 10.5, has_fix=False) is not None                  # a no-fix comma message keeps the car position
  assert comma(src, 11.0, east=15.0, bearing=90.0) is not None and not src.from_car   # comma fix back and agrees
  assert src.car(car_msg(11.5, east=15.0, heading=90.0, speed=10.0)) is None          # comma fine: the car stays out


def test_source_without_car_gps_is_unchanged():
  for src in (F.PositionSource(None), F.PositionSource(C.CarGpsCheck())):
    assert comma(src, 1.0, speed=0.5) is None                         # never a position without a trusted heading
    assert comma(src, 2.0) is not None and not src.from_car
    assert comma(src, 3.0, north=500.0) is not None                   # no car GPS: no cross-check
    assert comma(src, 4.0, has_fix=False) is None
    assert src.car(NS(frameNanos=0, latitude=0.0, longitude=0.0, accuracy=0.0, heading=0.0, speed=0.0)) is None


def test_source_car_without_trusted_heading_publishes_nothing():
  src = F.PositionSource(C.CarGpsCheck())
  assert src.car(car_msg(10.0, speed=0.0)) is None                    # parked at start: no heading anywhere yet


# --- map position only

ROOT = pathlib.Path(__file__).resolve().parents[4]


def test_only_the_map_position_reads_the_car_gps():
  readers = set()
  for p in (ROOT / "openpilot").rglob("*.py"):
    # Skip unit tests (/tests/) and the standing invariant suite (/test/bogpilot_invariants/).
    if "/tests/" in str(p) or "/test/" in str(p):
      continue
    s = p.read_text(errors="ignore")
    if "car_gps_check" in s or "bogpilotCarGps" in s or "CAR_GPS_SERVICE" in s:
      readers.add(p.relative_to(ROOT).as_posix())
  assert readers == {
    "openpilot/system/bogpilot/car_gps_check.py", "openpilot/system/bogpilot/car_gps_blend.py",
    "openpilot/system/bogpilot/gps_blend_msg.py",
    "openpilot/system/bogpilot/osm/gps_feed.py", "openpilot/system/bogpilot/osm/supervisor.py",
    "openpilot/system/bogpilot/osm/consumer.py",
    "openpilot/system/ubloxd/ubloxd.py", "openpilot/system/qcomgpsd/qcomgpsd.py",      # blended GPS for mapd v2
    "openpilot/selfdrive/car/card.py", "openpilot/selfdrive/car/bogpilot_card.py",      # the sender
    "openpilot/cereal/services.py",
  }, readers


def test_car_gps_is_not_logged():
  from openpilot.cereal.services import SERVICE_LIST
  assert SERVICE_LIST["bogpilotCarGps"].should_log is False


# ---- repeated car frame (rollout) ----

def _mv(chk, n, lat, lon, heading=0.0, speed=10.0, acc=1.6):
  return chk.update_car(n, lat, lon, acc, heading, speed)


def test_single_repeat_keeps_the_previous_time():
  chk = C.CarGpsCheck()
  lat0, lon0 = 45.0, 0.0
  step = math.degrees(10.0 / C.EARTH_RADIUS_M)            # 10 m north per second at 10 m/s
  _mv(chk, int(1e9), lat0, lon0)
  _mv(chk, int(2e9), lat0 + step, lon0)
  assert _mv(chk, int(3e9), lat0 + step, lon0)               # the previous position again
  assert chk.repeat and not chk.frozen and chk.fresh(3.0)
  assert chk.fix.t == 2.0                                    # still the time it first came in
  p = chk.car_position(3.0)
  east, north = C.offset_m(lat0 + step, lon0, p[0], p[1])
  assert abs(north - 10.0 * (1.0 + chk.lag())) < 0.05        # moved by the whole time since that frame


def test_two_repeats_are_not_live_and_catch_up_clears():
  chk = C.CarGpsCheck()
  lat0, lon0 = 45.0, 0.0
  step = math.degrees(10.0 / C.EARTH_RADIUS_M)
  _mv(chk, int(1e9), lat0, lon0)
  _mv(chk, int(2e9), lat0, lon0)
  assert chk.repeat and chk.fresh(2.0)
  _mv(chk, int(3e9), lat0, lon0)
  assert not chk.repeat and chk.frozen and not chk.fresh(3.0)
  _mv(chk, int(4e9), lat0 + 3 * step, lon0)                  # catches up
  assert not chk.frozen and not chk.repeat and chk.fresh(4.0) and chk.fix.t == 4.0


def test_repeat_while_parked_is_not_a_repeat():
  chk = C.CarGpsCheck()
  for k in range(1, 5):
    _mv(chk, int(k * 1e9), 45.0, 0.0, heading=None, speed=0.0)
  assert not chk.repeat and not chk.frozen and chk.fresh(4.0) and chk.fix.t == 4.0


def test_delayed_catchup_after_repeat_tracks_true_epoch():
  chk = C.CarGpsCheck()
  lat0, lon0 = 45.0, 0.0
  step = math.degrees(10.0 / C.EARTH_RADIUS_M)
  _mv(chk, int(1e9), lat0, lon0)
  _mv(chk, int(2e9), lat0 + step, lon0)
  # Repeat at t=3: position stays at lat0 + step, epoch stays 2.0
  _mv(chk, int(3e9), lat0 + step, lon0)
  assert chk.repeat and chk.epoch_behind and chk.fix.t == 2.0
  # 1x step at t=4: position advances by 10 m, so epoch is 3.0 (still 1 s behind t=4)
  _mv(chk, int(4e9), lat0 + 2 * step, lon0)
  assert not chk.repeat and not chk.frozen and chk.epoch_behind and chk.fix.t == 3.0
  assert chk.fresh(4.5)
  p4 = chk.car_position(4.0)
  assert abs(C.offset_m(lat0, lon0, p4[0], p4[1])[1] - 10.0 * (3.0 + chk.lag())) < 0.1
  # Another 1x step at t=5: epoch is 4.0
  _mv(chk, int(5e9), lat0 + 3 * step, lon0)
  assert chk.epoch_behind and chk.fix.t == 4.0
  # 2x catch-up step at t=6: position jumps by 20 m to lat0 + 5*step, epoch catches up to 6.0
  _mv(chk, int(6e9), lat0 + 5 * step, lon0)
  assert not chk.epoch_behind and chk.fix.t == 6.0
  p6 = chk.car_position(6.0)
  assert abs(C.offset_m(lat0, lon0, p6[0], p6[1])[1] - 10.0 * (5.0 + chk.lag())) < 0.1


def test_repeat_counter_resets_after_single_repeat_with_jittered_frame_gap():
  chk = C.CarGpsCheck()
  lat0, lon0 = 45.0, 0.0
  step = math.degrees(10.0 / C.EARTH_RADIUS_M)
  _mv(chk, int(1.000e9), lat0, lon0)
  _mv(chk, int(2.000e9), lat0 + step, lon0)
  _mv(chk, int(3.000e9), lat0 + step, lon0)          # single repeat: fix.t=2.0
  assert chk.repeats == 1 and not chk.frozen
  _mv(chk, int(4.005e9), lat0 + 3 * step, lon0)      # t - prev.t = 2.005 > 2.0, but dt_frame = 1.005
  assert chk.repeats == 0 and not chk.frozen
  # A later single repeat must NOT trip frozen
  _mv(chk, int(5.005e9), lat0 + 4 * step, lon0)
  _mv(chk, int(6.005e9), lat0 + 4 * step, lon0)
  assert chk.repeat and not chk.frozen and chk.fresh(6.2)


def test_epoch_behind_survives_slowing_below_heading_speed():
  # Synthetic: heading north. Epochs: the position is 1 s behind the frame from the repeat at t=3 onward.
  chk = C.CarGpsCheck()
  m = lambda n: math.degrees(n / C.EARTH_RADIUS_M)
  seq = [
    (1, 0.0, 10.0),    # epoch 1
    (2, 10.0, 10.0),   # epoch 2
    (3, 10.0, 10.0),   # repeat -> behind
    (4, 20.0, 6.0),    # 1x, still behind (epoch 3)
    (5, 24.0, 2.0),    # 1x, still behind (epoch 4), 0x2F8 speed below 3 m/s
    (6, 26.0, 4.0),    # 1x, still behind (epoch 5)
    (7, 36.0, 8.0),    # 2x catch-up (epoch 7)
  ]
  for t, north, spd in seq:
    chk.update_car(int(t * 1e9), 0.5 + m(north), -0.5, 1.6, 0.0, spd)
    if t == 5:
      assert chk.epoch_behind and abs(chk.fix.t - 4.0) < 1e-6
    if t == 6:
      assert chk.epoch_behind and abs(chk.fix.t - 5.0) < 1e-6
      p = chk.car_position(6.0)
      # epoch 5 position (26 m) moved forward by 1 s + lag
      north_p = C.offset_m(0.5, -0.5, p[0], p[1])[1]
      assert abs(north_p - (26.0 + 4.0 * (1.0 + chk.lag()))) < 0.3
  assert not chk.epoch_behind and abs(chk.fix.t - 7.0) < 1e-6


def test_catch_up_while_slow_clears_epoch_behind_and_stop_holds_it():
  chk = C.CarGpsCheck()
  m = lambda n: math.degrees(n / C.EARTH_RADIUS_M)
  seq = [
    (1, 0.0, 10.0),
    (2, 10.0, 10.0),
    (3, 10.0, 10.0),   # repeat -> behind
    (4, 20.0, 4.0),    # 1x, still behind (epoch 3)
    (5, 27.0, 2.0),    # 2x catch-up while below 3 m/s: epoch 5
    (6, 27.0, 1.0),
  ]
  for t, north, spd in seq:
    chk.update_car(int(t * 1e9), 0.5 + m(north), -0.5, 1.6, 0.0, spd)
    if t == 4:
      assert chk.epoch_behind
    if t == 5:
      assert not chk.epoch_behind and abs(chk.fix.t - 5.0) < 1e-6
  # stopped while behind: the unchanged position keeps the old epoch, and moving off again stays consistent
  chk = C.CarGpsCheck()
  seq = [
    (1, 0.0, 6.0),
    (2, 6.0, 6.0),
    (3, 6.0, 6.0),     # repeat -> behind
    (4, 6.0, 0.0),     # stopped, still the old position
    (5, 9.0, 3.5),     # 1x, still behind (epoch 3)
    (6, 15.0, 4.0),    # 2x catch-up
  ]
  for t, north, spd in seq:
    chk.update_car(int(t * 1e9), 0.5 + m(north), -0.5, 1.6, 0.0, spd)
    if t == 4:
      assert chk.epoch_behind and abs(chk.fix.t - 2.0) < 1e-6 and not chk.frozen
    if t == 5:
      assert chk.epoch_behind and abs(chk.fix.t - 3.0) < 1e-6
  assert not chk.epoch_behind and abs(chk.fix.t - 6.0) < 1e-6
