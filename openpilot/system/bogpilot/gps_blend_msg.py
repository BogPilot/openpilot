"""Tesla-primary + comma GPS helper for gpsLocation / gpsLocationExternal publishers (ubloxd, qcomgpsd).

mapd v2 (a prebuilt Go binary) reads gpsLocationExternal / gpsLocation directly from msgq. When a legacy Model S / X
car GPS fix (bogpilotCarGps) is fresh:
- If the comma receiver has a usable fix that agrees with the car, the lag-corrected car GPS position, heading, speed,
  accuracy and source=car are written (car_gps_blend.GpsBlend) while preserving agreeing comma GNSS time and altitude
  (hasFix, altitude, unixTimestampMillis). Reporting source=car ensures downstream consumers (gps_feed.PositionSource)
  pass it straight through without double-filtering or skewing their lag estimator.
- If the comma receiver has no usable fix (hasFix=False, hAcc > 30 m) or disagrees with the car (>20 m jump), the
  lag-corrected car GPS position substitutes cleanly (hasFix=True, source=car, horizontalAccuracy=car accuracy).
  When the raw comma fix had hasFix=False, unixTimestampMillis is zeroed so timed.py never sets system time from
  Tesla bus GPS (which carries no UTC timestamp).
- If neither source has a usable fix, the raw message is left untouched.
"""
from __future__ import annotations

import math

from openpilot.cereal import log
from openpilot.system.bogpilot import car_gps_check as cgc
from openpilot.system.bogpilot.gps_fix import position_usable
from openpilot.system.bogpilot.osm.gps_feed import COMMA_MISSING_S, MIN_BEARING_SPEED_MS, PositionSource


def _finite(x):
  try:
    x = float(x)
  except (TypeError, ValueError):
    return None
  return x if math.isfinite(x) else None


def _car_heading(fix, last_bearing) -> float:
  if fix is not None and fix.heading is not None and math.isfinite(fix.heading):
    return float(fix.heading) % 360.0
  if last_bearing is not None and math.isfinite(last_bearing):
    return float(last_bearing) % 360.0
  return 0.0


def fill_car_gps_msg(gps, car_pos: dict) -> None:
  """Populate a GpsLocationData builder from a car-substituted position dict (no GNSS UTC timestamp)."""
  gps.latitude = float(car_pos["latitude"])
  gps.longitude = float(car_pos["longitude"])
  gps.bearingDeg = float(car_pos["bearing"])
  gps.speed = float(car_pos["speed"])
  gps.horizontalAccuracy = float(car_pos["accuracy"])
  gps.flags = 1
  gps.hasFix = True
  gps.source = log.GpsLocationData.SensorSource.car
  gps.unixTimestampMillis = 0
  gps.altitude = 0.0


class GpsBlendMsg:
  """Stateful Tesla-bus + comma GPS selector for ubloxd / qcomgpsd."""

  def __init__(self, check: cgc.CarGpsCheck | None = None):
    self.check = check if check is not None else cgc.CarGpsCheck()
    self.src = PositionSource(self.check)

  def _car_dict(self, t: float, pos_dict: dict | None = None) -> dict | None:
    if not cgc.SUBSTITUTE_CAR_GPS or not self.check.fresh(t):
      return None
    f = self.check.fix
    if f is None:
      return None
    if pos_dict is not None:
      lat, lon, bearing = pos_dict["latitude"], pos_dict["longitude"], pos_dict["bearing"]
    else:
      cp = self.check.car_position(t)
      if cp is None:
        return None
      lat, lon, b = cp
      bearing = b if b is not None else _car_heading(f, self.src.last_bearing)
    return {
      "latitude": float(lat),
      "longitude": float(lon),
      "bearing": float(bearing),
      "speed": float(f.speed) if (f.speed is not None and math.isfinite(f.speed)) else 0.0,
      "accuracy": float(f.acc),
    }

  def feed_car(self, msg) -> dict | None:
    """Ingest one bogpilotCarGps message. Returns a car position dict when comma GPS has been missing past
    COMMA_MISSING_S (so ubloxd can still publish gpsLocationExternal if ubloxRaw goes silent), else None."""
    p = self.src.car(msg)
    t = self.check.frame_nanos * 1e-9 if self.check.fix is not None else None
    if t is None:
      return None
    if self.src.last_comma_t is not None and t - self.src.last_comma_t <= COMMA_MISSING_S:
      return None
    return self._car_dict(t, p)

  def apply(self, gps, fix_t: float | None) -> str:
    """Select Tesla-bus primary or comma fallback into a GpsLocationData builder in place.
    Returns one of: 'car_primary', 'comma', 'car', 'none'."""
    raw_has_fix = bool(gps.hasFix)
    raw_source = getattr(gps, "source", None)
    raw_usable = position_usable(raw_has_fix, gps.latitude, gps.longitude, gps.horizontalAccuracy, raw_source)
    p = self.src.comma(gps.latitude, gps.longitude, raw_has_fix, gps.horizontalAccuracy,
                       gps.speed, gps.bearingDeg, raw_source, fix_t)
    if p is not None and not self.src.from_car:
      using_car = fix_t is not None and self.src.blend is not None and self.src.blend.using_car
      gps.latitude = float(p["latitude"])
      gps.longitude = float(p["longitude"])
      if using_car:
        f = self.check.fix
        gps.bearingDeg = float(p["bearing"])
        if f is not None:
          gps.horizontalAccuracy = float(f.acc)
          if f.speed is not None and math.isfinite(f.speed):
            gps.speed = float(f.speed)
        gps.source = log.GpsLocationData.SensorSource.car
        return "car_primary"
      spd = _finite(gps.speed)
      if spd is not None and spd >= MIN_BEARING_SPEED_MS:
        gps.bearingDeg = float(p["bearing"])
      return "comma"

    # Car substitution: either comma had no usable fix, comma disagreed with car (>20 m), or car is parked at startup.
    if fix_t is not None:
      car_pos = self._car_dict(fix_t, p if (p is not None and self.src.from_car) else None)
      if car_pos is not None:
        if not raw_has_fix:
          fill_car_gps_msg(gps, car_pos)
        else:
          # Comma had hasFix=True but disagreed with car (>20 m jump) or had poor hAcc (>30 m):
          # keep GNSS unixTimestampMillis if it was valid, substitute position/speed/heading/accuracy from car.
          gps.latitude = float(car_pos["latitude"])
          gps.longitude = float(car_pos["longitude"])
          gps.bearingDeg = float(car_pos["bearing"])
          gps.speed = float(car_pos["speed"])
          gps.horizontalAccuracy = float(car_pos["accuracy"])
          gps.hasFix = True
          gps.source = log.GpsLocationData.SensorSource.car
        return "car"

    return "comma" if raw_usable else "none"

