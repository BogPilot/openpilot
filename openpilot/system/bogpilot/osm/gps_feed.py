"""Position feed for mapd: 0.9.7 wrote LastGPSPosition from liveLocationKalman; 0.11.2 has no such service, so this
validates a gpsLocation message and writes the same {"latitude","longitude","bearing"} JSON.

Fail-closed: no valid fix, a poor fix, or a stale one removes LastGPSPosition (as 0.9.7 did when gpsOK was false),
so mapd stops producing new output and the reader's freshness check drops the limit. Whether a fix is usable is
system/bogpilot/gps_fix.position_usable, the same test the no-GPS icon uses (a comma 3X fix reports no accuracy).

Car GPS cross-check (legacy Model S / X, bogpilotCarGps; system/bogpilot/car_gps_check.py): a comma fix that disagrees
with the car's own fresh GPS is not used. In its place, and while the comma has no usable fix, the car's position is
used (car_gps_check.SUBSTITUTE_CAR_GPS). While the car GPS is fresh and believable it is the primary position (car_gps_blend.BLEND_CAR_GPS), with the comma GPS as sanity check and fallback.
With no fresh car GPS (other cars, no frame for 2 s) everything is as before.
"""
from __future__ import annotations

import json
import math

from openpilot.system.bogpilot import car_gps_blend as cgb
from openpilot.system.bogpilot import car_gps_check as cgc
from openpilot.system.bogpilot.gps_fix import GPS_STALE_S, MAX_HORIZONTAL_ACCURACY_M, position_usable  # noqa: F401
from openpilot.system.bogpilot.osm.memparams import MemParams

MIN_BEARING_SPEED_MS = 3.0         # GNSS course over ground is noise below this
STALE_S = GPS_STALE_S
COMMA_MISSING_S = 2.0              # no usable comma fix for this long (1 Hz): the car position may stand in


def _finite(x):
  try:
    x = float(x)
  except (TypeError, ValueError):
    return None
  return x if math.isfinite(x) else None


def validate_fix(lat, lon, has_fix, h_acc, speed, bearing_deg, source=None):
  """Returns (lat, lon, bearing|None) when the fix is usable, else None. bearing None = not trustworthy yet.
  source: the message's GpsLocationData.SensorSource (qcomdiag fixes report no horizontal accuracy)."""
  if not position_usable(has_fix, lat, lon, h_acc, source):
    return None
  lat, lon = float(lat), float(lon)
  speed, bearing = _finite(speed), _finite(bearing_deg)
  if speed is not None and bearing is not None and speed >= MIN_BEARING_SPEED_MS and 0.0 <= bearing < 360.0 + 1e-6:
    return lat, lon, bearing % 360.0
  return lat, lon, None


class PositionSource:
  """comma fix (+ car GPS cross-check) -> {"latitude","longitude","bearing"} or None. Shared by GpsFeed (mapd) and
  consumer.OwnGps (Mapbox filler) so the two cannot drift apart. check None = no cross-check (the old behaviour).
  Times (fix_t, the car frame time) are message times in seconds on the logMonoTime clock."""

  def __init__(self, check: cgc.CarGpsCheck | None = None):
    self.check = check
    self.last_bearing = None
    self.last_comma_t = None
    self.from_car = False          # the last position came from the car's GPS
    self.blend = cgb.GpsBlend(check) if (check is not None and cgc.SUBSTITUTE_CAR_GPS and cgb.BLEND_CAR_GPS) else None

  def _out(self, lat, lon, bearing, from_car):
    if bearing is not None:
      self.last_bearing = bearing
    if self.last_bearing is None:
      return None                  # never a position without any trusted heading
    self.from_car = from_car
    return {"latitude": lat, "longitude": lon, "bearing": self.last_bearing}

  def _car(self, t):
    if self.check is None or not cgc.SUBSTITUTE_CAR_GPS:
      return None
    p = self.check.car_position(t)
    return None if p is None else self._out(p[0], p[1], p[2], True)

  def comma(self, lat, lon, has_fix, h_acc, speed, bearing_deg, source=None, fix_t=None):
    v = validate_fix(lat, lon, has_fix, h_acc, speed, bearing_deg, source)
    if v is None:
      return self._car(fix_t) if fix_t is not None else None
    if str(source) == "car":
      # Already substituted from the car GPS upstream (ubloxd / qcomgpsd): pass through without skewing the lag filter.
      return self._out(v[0], v[1], v[2], True)
    verdict = self.check.check(fix_t, v[0], v[1]) if (self.check is not None and fix_t is not None) else None
    if self.blend is not None and verdict is not None:
      p = self.blend.comma(fix_t, v[0], v[1], _finite(h_acc), verdict, _finite(speed), v[2])
      if verdict == cgc.DISAGREE:
        if not self.blend.using_car and p is not None:
          self.last_comma_t = fix_t
          return self._out(p[0], p[1], v[2], False)
        return self._car(fix_t) if p is None else self._out(p[0], p[1], self._car_bearing(fix_t), True)
      self.last_comma_t = fix_t
      if p is None:
        return None
      bearing = self._car_bearing(fix_t) if self.blend.using_car else None
      return self._out(p[0], p[1], bearing if bearing is not None else v[2], False)
    if verdict == cgc.DISAGREE:
      return self._car(fix_t)      # comma fix off the car's position: not used for the map
    if fix_t is not None:
      self.last_comma_t = fix_t
    return self._out(v[0], v[1], v[2], False)

  def _car_bearing(self, t):
    p = self.check.car_position(t)
    return None if p is None else p[2]

  def car(self, msg):
    """One bogpilotCarGps message. A position only on a new frame while the comma has had no usable fix for
    COMMA_MISSING_S; None = nothing new (keep what was there)."""
    if self.check is None:
      return None
    if not self.check.update_car(msg.frameNanos, msg.latitude, msg.longitude, msg.accuracy, msg.heading, msg.speed):
      return None
    t = self.check.frame_nanos * 1e-9 if self.check.fix is not None else None    # this frame's time (a repeat keeps
    # the previous frame's time in check.fix.t)
    if t is None or (self.last_comma_t is not None and t - self.last_comma_t <= COMMA_MISSING_S):
      return None
    p = self.blend.car(t) if self.blend is not None else None
    if p is not None:
      return self._out(p[0], p[1], self._car_bearing(t), True)
    return self._car(t)


class GpsFeed:
  def __init__(self, mem: MemParams, check: cgc.CarGpsCheck | None = None):
    self.mem = mem
    self.src = PositionSource(check)
    self.last_fix_t = None
    self.published = False

  @property
  def last_bearing(self):
    return self.src.last_bearing

  def update(self, now: float, lat, lon, has_fix, h_acc, speed, bearing_deg, source=None, fix_t=None) -> bool:
    """Feed one gpsLocation sample (now = monotonic seconds, fix_t = its logMonoTime in seconds for the car GPS
    cross-check). True when a position was published."""
    p = self.src.comma(lat, lon, has_fix, h_acc, speed, bearing_deg, source, fix_t)
    return self._drop() if p is None else self._put(now, p)

  def car(self, now: float, msg) -> bool:
    """Feed one bogpilotCarGps message. True when it published the car's position (no usable comma fix)."""
    p = self.src.car(msg)
    return False if p is None else self._put(now, p)

  def _put(self, now, p) -> bool:
    self.last_fix_t = now
    ok = self.mem.put("LastGPSPosition", json.dumps(p))
    self.published = ok
    return ok

  def tick(self, now: float) -> None:
    """Call every loop: remove the position when no valid sample arrived for STALE_S."""
    if self.published and (self.last_fix_t is None or now - self.last_fix_t > STALE_S):
      self._drop()

  def _drop(self) -> bool:
    if self.published:
      self.mem.remove("LastGPSPosition")
    self.published = False
    return False
