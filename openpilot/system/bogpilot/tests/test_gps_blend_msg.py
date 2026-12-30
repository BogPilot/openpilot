"""Blended Tesla-bus + comma GPS helper (gps_blend_msg.py) used by ubloxd and qcomgpsd for mapd v2."""
from types import SimpleNamespace as NS

import pytest

from openpilot.cereal import log
from openpilot.system.bogpilot.gps_blend_msg import GpsBlendMsg, fill_car_gps_msg
from openpilot.system.bogpilot.osm.gps_feed import PositionSource
from openpilot.system.bogpilot import car_gps_check as cgc

S = 1_000_000_000


def _car_msg(t_s, lat=10.0, lon=20.0, acc=2.0, heading=90.0, speed=15.0):
  return NS(frameNanos=int(t_s * S), latitude=lat, longitude=lon, accuracy=acc, heading=heading, speed=speed)


def _gps_msg(has_fix=True, lat=10.0, lon=20.0, acc=3.0, speed=15.0, bearing=90.0,
             source=log.GpsLocationData.SensorSource.ublox, ts=1_700_000_000_000, alt=123.0):
  return NS(hasFix=has_fix, latitude=lat, longitude=lon, horizontalAccuracy=acc,
            speed=speed, bearingDeg=bearing, source=source, unixTimestampMillis=ts, altitude=alt)


def test_comma_without_car_gps_passes_through_unchanged():
  b = GpsBlendMsg()
  g = _gps_msg(has_fix=True, lat=10.0, lon=20.0, acc=2.5, ts=1_700_000_000_000)
  assert b.apply(g, 10.0) == "comma"
  assert (g.hasFix, g.latitude, g.longitude, g.unixTimestampMillis) == (True, 10.0, 20.0, 1_700_000_000_000)


def test_comma_no_fix_substitutes_tesla_car_gps_and_zeroes_utc_time():
  b = GpsBlendMsg()
  b.feed_car(_car_msg(10.0, lat=10.0, lon=20.0, acc=1.8, heading=90.0, speed=12.0))
  g = _gps_msg(has_fix=False, lat=0.0, lon=0.0, acc=68.4, speed=0.0, bearing=0.0, ts=1_700_000_000_000, alt=50.0)
  assert b.apply(g, 10.2) == "car"
  assert g.hasFix is True
  assert g.source == log.GpsLocationData.SensorSource.car
  assert g.horizontalAccuracy == pytest.approx(1.8)
  assert g.speed == pytest.approx(12.0)
  assert g.bearingDeg == pytest.approx(90.0)
  assert g.latitude == pytest.approx(10.0, abs=1e-3)
  assert g.longitude > 20.0                                 # moved east along heading=90 deg
  assert g.unixTimestampMillis == 0                         # never feed non-GNSS time to timed.py
  assert g.altitude == 0.0


def test_comma_and_car_agree_uses_car_primary_and_keeps_gnss_metadata():
  b = GpsBlendMsg()
  b.feed_car(_car_msg(10.0, lat=10.0, lon=20.0, acc=2.0, heading=90.0, speed=10.0))
  g = _gps_msg(has_fix=True, lat=10.0, lon=20.0 + 5e-5, acc=3.0, speed=10.0, bearing=90.0, ts=1_700_000_000_000, alt=88.0)
  expected = b.check.car_position(10.0)
  assert b.apply(g, 10.0) == "car_primary"
  assert g.latitude == pytest.approx(expected[0], abs=1e-7)
  assert g.longitude == pytest.approx(expected[1], abs=1e-7)
  assert g.hasFix is True
  assert g.source == log.GpsLocationData.SensorSource.ublox
  assert g.unixTimestampMillis == 1_700_000_000_000
  assert g.altitude == 88.0


def test_comma_disagrees_over_20m_substitutes_car_gps():
  b = GpsBlendMsg()
  b.feed_car(_car_msg(10.0, lat=10.0, lon=20.0, acc=2.0, heading=90.0, speed=10.0))
  # Jump 100 m north (~0.0009 deg)
  g = _gps_msg(has_fix=True, lat=10.0 + 9e-4, lon=20.0, acc=3.0, speed=10.0, bearing=90.0, ts=1_700_000_000_000)
  assert b.apply(g, 10.0) == "car"
  assert g.source == log.GpsLocationData.SensorSource.car
  assert abs(g.latitude - 10.0) < 1e-4


def test_silent_ublox_fallback_via_feed_car():
  b = GpsBlendMsg()
  car_pos = b.feed_car(_car_msg(10.0, lat=10.0, lon=20.0, acc=2.2, heading=180.0, speed=15.0))
  assert car_pos is not None
  g = _gps_msg(has_fix=False, ts=12345, alt=99.0)
  fill_car_gps_msg(g, car_pos)
  assert g.hasFix is True and g.source == log.GpsLocationData.SensorSource.car and g.unixTimestampMillis == 0


def test_parked_startup_car_fix_substitutes_even_before_moving():
  b = GpsBlendMsg()
  b.feed_car(_car_msg(10.0, lat=10.0, lon=20.0, acc=1.6, heading=45.0, speed=0.0))
  g = _gps_msg(has_fix=False, lat=0.0, lon=0.0, acc=100.0)
  assert b.apply(g, 10.2) == "car"
  assert g.hasFix is True and g.latitude == pytest.approx(10.0) and g.longitude == pytest.approx(20.0)


def test_gps_feed_passes_car_source_through_without_skewing_lag():
  chk = cgc.CarGpsCheck()
  src = PositionSource(chk)
  src.car(_car_msg(10.0, lat=10.0, lon=20.0, acc=2.0, heading=90.0, speed=15.0))
  p = src.comma(10.0, 20.0001, True, 2.0, 15.0, 90.0, source="car", fix_t=10.0)
  assert p is not None and src.from_car is True and len(chk.lags) == 0
