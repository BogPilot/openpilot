"""GPS primary/fallback and no-GPS HUD indicator/chime invariants (bp-alpha-csc)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from openpilot.cereal import log
from openpilot.selfdrive.ui.onroad.bogpilot.no_gps_chime import CHIME_AFTER_DRIVE_S, NoGpsChime
from openpilot.selfdrive.ui.onroad.bogpilot.no_gps_indicator import SHOW_AFTER_S, NoGpsIndicator, fix_usable
from openpilot.system.bogpilot import car_gps_check as cgc
from openpilot.system.bogpilot.car_gps_blend import GpsBlend
from openpilot.system.bogpilot.gps_blend_msg import GpsBlendMsg


def _car_gps_msg(t_ns: int, lat: float, lon: float, heading: float = 90.0, speed: float = 20.0,
                 accuracy: float = 3.0, valid: bool = True):
  return SimpleNamespace(
    valid=valid,
    latitude=lat,
    longitude=lon,
    heading=heading,
    speed=speed,
    accuracy=accuracy,
    frameNanos=t_ns,
  )


def _gps_builder(lat: float, lon: float, *, has_fix: bool = True, h_acc: float = 3.0,
                 speed: float = 20.0, bearing: float = 90.0,
                 source=log.GpsLocationData.SensorSource.qcomdiag):
  m = log.GpsLocationData.new_message()
  m.latitude = lat
  m.longitude = lon
  m.hasFix = has_fix
  m.horizontalAccuracy = h_acc
  m.speed = speed
  m.bearingDeg = bearing
  m.source = source
  return m


def test_gps_tesla_primary_comma_fallback_only():
  """Tesla GPS is primary whenever fresh & believable; comma GPS is a sanity check
  and fallback only, never blended, and transient comma jumps (>20 m) are ignored."""
  chk = cgc.CarGpsCheck()
  blend = GpsBlend(chk)

  # Prime healthy Tesla car GPS moving east from anonymous synthetic origin (10.0, 20.0)
  for i in range(6):
    t = 10.0 + i * 1.0
    lat = 10.0
    lon = 20.0 + i * 0.00018  # ~20 m/s east
    chk.update_car(int(t * 1e9), lat, lon, 3.0, 90.0, 20.0)

  assert chk.fresh(15.2)

  # Comma agrees within 2 m -> output MUST select Tesla position, NOT comma and NOT blended
  car_pos = chk.car_position(15.2)
  assert car_pos is not None
  car_lat, car_lon, _ = car_pos
  comma_lat = car_lat + 0.000015  # ~1.7 m north
  comma_lon = car_lon
  verdict = chk.check(15.2, comma_lat, comma_lon)
  out_lat, out_lon = blend.comma(15.2, comma_lat, comma_lon, 3.0, verdict, speed=20.0, bearing=90.0)
  assert blend.using_car is True
  assert out_lat == pytest.approx(car_lat, abs=1e-7), "Must select Tesla position, not blend with comma"
  assert out_lon == pytest.approx(car_lon, abs=1e-7)

  # Transient comma jump (>50 m) -> ignored; Tesla stays primary
  jump_lat = car_lat + 0.001  # ~111 m north
  verdict_j = chk.check(15.5, jump_lat, car_lon)
  out_lat_j, out_lon_j = blend.comma(15.5, jump_lat, car_lon, 3.0, verdict_j, speed=20.0, bearing=90.0)
  assert blend.using_car is True
  assert abs(out_lat_j - jump_lat) > 0.0005, "Transient comma jump must be ignored while Tesla GPS is healthy"

  # Car GPS goes stale (NO_CHECK) -> falls back cleanly to comma GPS
  stale_t = 30.0
  assert not chk.fresh(stale_t)
  fb_lat, fb_lon = 10.002, 20.005
  out_lat_fb, out_lon_fb = blend.comma(stale_t, fb_lat, fb_lon, 3.0, cgc.NO_CHECK, speed=20.0, bearing=90.0)
  assert blend.using_car is False
  assert out_lat_fb == pytest.approx(fb_lat, abs=1e-6)
  assert out_lon_fb == pytest.approx(fb_lon, abs=1e-6)


@pytest.mark.xfail(
  strict=True,
  reason="Bug #6: gps_blend_msg.GpsBlendMsg.apply() leaves gps.source=qcomdiag when car_primary is selected instead of marking source=car",
)
def test_gps_qcomgpsd_reports_car_source_when_car_primary():
  """When Tesla car GPS is fresh and primary, gpsLocation.source must report
  SensorSource.car rather than switching to qcomdiag."""
  bm = GpsBlendMsg()
  for i in range(6):
    t = 10.0 + i * 1.0
    bm.feed_car(_car_gps_msg(int(t * 1e9), 10.0, 20.0 + i * 0.00018, heading=90.0, speed=20.0))

  gps = _gps_builder(10.0, 20.0 + 5 * 0.00018 + 0.00001, has_fix=True, h_acc=0.0,
                     source=log.GpsLocationData.SensorSource.qcomdiag)
  mode = bm.apply(gps, 15.1)
  assert mode == "car_primary"
  assert gps.source == log.GpsLocationData.SensorSource.car, (
    f"gpsLocation.source switched to {gps.source} even though Tesla car GPS is primary"
  )


def test_gps_no_gps_icon_tracks_mapd_v2_fix_not_car_gps_ok():
  """No-GPS icon must strictly reflect whether gpsLocation / gpsLocationExternal
  (what mapd v2 reads) has a usable fix, NEVER carGpsOk."""
  # Scenario A: carGpsOk=True on bogpilotCarState, but gpsLocation has hasFix=False -> icon MUST show
  gps_bad = _gps_builder(0.0, 0.0, has_fix=False, h_acc=99.0)
  bp_cs_ok = SimpleNamespace(carGpsOk=True)

  class _SM(dict):
    def __init__(self, d, t):
      super().__init__(d)
      self.recv_frame = {k: 5 for k in d}
      self.recv_time = {k: t for k in d}
      self.alive = {k: True for k in d}
      self.valid = {k: True for k in d}

  sm_bad = _SM({"gpsLocation": gps_bad, "bogpilotCarState": bp_cs_ok}, 10.0)
  assert fix_usable(sm_bad, "gpsLocation", started_frame=0, now=10.5) is False

  # Scenario B: carGpsOk=False, but gpsLocation has a valid fallback fix -> icon MUST NOT show
  gps_good = _gps_builder(10.0, 20.0, has_fix=True, h_acc=0.0,
                          source=log.GpsLocationData.SensorSource.qcomdiag)
  bp_cs_bad = SimpleNamespace(carGpsOk=False)
  sm_good = _SM({"gpsLocation": gps_good, "bogpilotCarState": bp_cs_bad}, 10.0)
  assert fix_usable(sm_good, "gpsLocation", started_frame=0, now=10.5) is True


def test_gps_no_gps_icon_shows_after_1s():
  """No-GPS icon must stay hidden before 1.0 s of dropout and show at >= 1.0 s."""
  assert SHOW_AFTER_S == pytest.approx(1.0, abs=1e-6)
  ind = NoGpsIndicator()
  assert ind.update(now=10.0, onroad=True, fix_ok=True) is False
  assert ind.update(now=10.5, onroad=True, fix_ok=False) is False
  assert ind.update(now=11.4, onroad=True, fix_ok=False) is False
  assert ind.update(now=11.55, onroad=True, fix_ok=False) is True


def test_gps_no_gps_chime_after_60s_once_per_dropout():
  """No-GPS chime fires only after 60 s of driving and at most once per dropout."""
  assert CHIME_AFTER_DRIVE_S == pytest.approx(60.0, abs=1e-6)
  chime = NoGpsChime()
  drive_start = 100.0

  # Dropout before 60 s -> must NOT chime
  assert chime.update(shown=True, onroad=True, now=130.0, drive_start=drive_start) is False
  assert chime.update(shown=True, onroad=True, now=159.9, drive_start=drive_start) is False
  # Even if still shown past 60 s from that same pre-60 s dropout, recover first
  assert chime.update(shown=False, onroad=True, now=161.0, drive_start=drive_start) is False

  # New dropout after 60 s -> chimes EXACTLY ONCE
  assert chime.update(shown=True, onroad=True, now=165.0, drive_start=drive_start) is True
  assert chime.update(shown=True, onroad=True, now=166.0, drive_start=drive_start) is False
  assert chime.update(shown=True, onroad=True, now=180.0, drive_start=drive_start) is False

  # Recovers, then drops out a second time -> chimes once for the new dropout
  assert chime.update(shown=False, onroad=True, now=185.0, drive_start=drive_start) is False
  assert chime.update(shown=True, onroad=True, now=190.0, drive_start=drive_start) is True
  assert chime.update(shown=True, onroad=True, now=191.0, drive_start=drive_start) is False
