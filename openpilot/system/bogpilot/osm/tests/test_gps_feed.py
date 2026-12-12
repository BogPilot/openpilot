import json

from openpilot.system.bogpilot.osm.gps_feed import MAX_HORIZONTAL_ACCURACY_M, STALE_S, GpsFeed, validate_fix
from openpilot.system.bogpilot.osm.memparams import MemParams


def feed(tmp_path):
  mem = MemParams(tmp_path / "d")
  return mem, GpsFeed(mem)


def test_validate_fix_rejects_bad():
  ok = dict(lat=0.5, lon=-0.5, has_fix=True, h_acc=5.0, speed=15.0, bearing_deg=90.0)
  assert validate_fix(**ok) == (0.5, -0.5, 90.0)
  for k, v in (("has_fix", False), ("lat", 91.0), ("lon", -181.0), ("h_acc", 0.0), ("h_acc", MAX_HORIZONTAL_ACCURACY_M + 0.1),
               ("lat", float("nan")), ("lon", None), ("h_acc", float("inf"))):
    assert validate_fix(**{**ok, k: v}) is None
  assert validate_fix(**{**ok, "lat": 0.0, "lon": 0.0}) is None


def test_bearing_untrusted_at_low_speed():
  assert validate_fix(0.5, -0.5, True, 5.0, 1.0, 90.0) == (0.5, -0.5, None)
  assert validate_fix(0.5, -0.5, True, 5.0, 10.0, float("nan")) == (0.5, -0.5, None)
  assert validate_fix(0.5, -0.5, True, 5.0, 10.0, 450.0) == (0.5, -0.5, None)


def test_publish_json_matches_mapd_input(tmp_path):
  mem, f = feed(tmp_path)
  assert f.update(0.0, 0.6, -0.7, True, 4.0, 12.0, 271.5)
  d = json.loads(mem.get_text("LastGPSPosition"))
  assert d == {"latitude": 0.6, "longitude": -0.7, "bearing": 271.5}


def test_never_publishes_without_trusted_heading(tmp_path):
  mem, f = feed(tmp_path)
  assert not f.update(0.0, 0.6, -0.7, True, 4.0, 0.5, 10.0)
  assert mem.get("LastGPSPosition") is None


def test_heading_held_when_slow(tmp_path):
  mem, f = feed(tmp_path)
  f.update(0.0, 0.6, -0.7, True, 4.0, 12.0, 100.0)
  assert f.update(1.0, 0.7, -0.7, True, 4.0, 0.2, 5.0)
  assert json.loads(mem.get_text("LastGPSPosition"))["bearing"] == 100.0


def test_bad_fix_removes_position(tmp_path):
  mem, f = feed(tmp_path)
  f.update(0.0, 0.6, -0.7, True, 4.0, 12.0, 100.0)
  assert mem.get("LastGPSPosition")
  assert not f.update(1.0, 0.6, -0.7, False, 4.0, 12.0, 100.0)
  assert mem.get("LastGPSPosition") is None


def test_stale_removes_position(tmp_path):
  mem, f = feed(tmp_path)
  f.update(10.0, 0.6, -0.7, True, 4.0, 12.0, 100.0)
  f.tick(10.0 + STALE_S - 0.1)
  assert mem.get("LastGPSPosition")
  f.tick(10.0 + STALE_S + 0.1)
  assert mem.get("LastGPSPosition") is None
  f.tick(100.0)          # idempotent


def test_qcom_fix_without_accuracy_is_published(tmp_path):
  # comma 3X: qcomgpsd leaves horizontalAccuracy at 0.0 (QCOM_0); the fix flag and position decide
  assert validate_fix(0.5, -0.5, True, 0.0, 15.0, 90.0, "qcomdiag") == (0.5, -0.5, 90.0)
  assert validate_fix(0.5, -0.5, False, 0.0, 15.0, 90.0, "qcomdiag") is None
  assert validate_fix(0.5, -0.5, True, 0.0, 15.0, 90.0, "ublox") is None
  assert validate_fix(0.5, -0.5, True, 0.0, 15.0, 90.0) is None
  mem, f = feed(tmp_path)
  assert f.update(10.0, 0.6, -0.7, True, 0.0, 12.0, 100.0, "qcomdiag")
  assert json.loads(mem.get_text("LastGPSPosition")) == {"latitude": 0.6, "longitude": -0.7, "bearing": 100.0}
  f.tick(10.0 + STALE_S + 0.1)                 # still dropped when the fixes stop
  assert mem.get("LastGPSPosition") is None


# --- car GPS cross-check (car_gps_check.py, bogpilotCarGps)

def _car(t, lat=0.6, lon=-0.7, acc=1.6, heading=0.0, speed=0.0):
  from types import SimpleNamespace
  return SimpleNamespace(frameNanos=int(t * 1e9), latitude=lat, longitude=lon, accuracy=acc, heading=heading, speed=speed)


def test_car_gps_cross_check_replaces_a_jumping_comma_fix(tmp_path, monkeypatch):
  from openpilot.system.bogpilot import car_gps_blend
  from openpilot.system.bogpilot.car_gps_check import CarGpsCheck
  monkeypatch.setattr(car_gps_blend, "BLEND_CAR_GPS", False)      # exact positions: cross-check only
  mem = MemParams(tmp_path / "d")
  f = GpsFeed(mem, CarGpsCheck())
  assert not f.car(0.0, _car(100.0))                                 # no heading yet: nothing published
  assert f.update(0.1, 0.6, -0.7, True, 0.0, 12.0, 100.0, "qcomdiag", 100.1)
  assert json.loads(mem.get_text("LastGPSPosition"))["latitude"] == 0.6
  assert f.update(0.2, 0.6005, -0.7, True, 0.0, 12.0, 100.0, "qcomdiag", 100.2)   # about 55 m north of the car
  d = json.loads(mem.get_text("LastGPSPosition"))
  assert d == {"latitude": 0.6, "longitude": -0.7, "bearing": 100.0}             # the car's position, heading held
  f.tick(0.2 + STALE_S + 0.1)
  assert mem.get("LastGPSPosition") is None                         # staleness unchanged


def test_car_gps_stale_or_absent_feed_is_unchanged(tmp_path):
  from openpilot.system.bogpilot.car_gps_check import CAR_GPS_STALE_S, CarGpsCheck
  mem = MemParams(tmp_path / "d")
  f = GpsFeed(mem, CarGpsCheck())
  f.car(0.0, _car(100.0))
  t = 100.0 + CAR_GPS_STALE_S + 0.5
  assert f.update(0.1, 0.6005, -0.7, True, 0.0, 12.0, 100.0, "qcomdiag", t)       # car GPS stale: the comma is used
  assert json.loads(mem.get_text("LastGPSPosition"))["latitude"] == 0.6005
  assert f.update(0.2, 0.6006, -0.7, True, 0.0, 12.0, 100.0, "qcomdiag")          # no message time: no cross-check
  assert json.loads(mem.get_text("LastGPSPosition"))["latitude"] == 0.6006
