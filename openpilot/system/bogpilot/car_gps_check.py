"""Car GPS cross-check for the map position (Map Curve Speed, map speed limits, Mapbox filler).

Legacy Model S / X: the car's own GPS is on chassis CAN once a second (0x3D8 MCU_locationStatus: position and a
self-reported accuracy; 0x2F8 UI_gpsVehicleSpeed: heading and speed). carstate decodes it (opendbc tesla_ap1/car_gps.py)
and card sends it as bogpilotCarGps, about once a second; it is not logged. The comma 3X modem reports no horizontal accuracy (gps_fix.py), so a comma fix that
jumps tens of metres still says it is good, and a jump can put the map lookup on the wrong road.

The map position feed asks this module about every comma fix:
- No fresh, believable car fix (no frame for CAR_GPS_STALE_S, no or poor accuracy, no fresh speed and heading frame,
  or the position stands still for more than one frame while the car moves): NO_CHECK, and the feed does exactly what
  it did before.
- A single repeated frame while moving (the car GPS updates once a second out of step with the frame, so now and then a
  frame carries the previous position again and the next one catches up; 1.6% of frames on random drives): the
  position is kept with the time of the frame it first came in, so it is moved forward by the whole time since.
- Otherwise the car fix is moved forward to the comma fix's time. It arrives 0.3-1.2 s behind the comma (a per-drive
  constant), so it is moved along its own heading by its own speed times (comma time - car frame time + lag); lag is the
  running median of the measured along-track gap over the last LAG_WINDOW pairs (LAG_PRIOR_S until LAG_MIN_PAIRS).
  Pre-AP sends the same two frames on the same bus at the same rate; its lag is not measured yet (one short drive), so
  it starts from the AP1 value and learns its own the same way.
- DISAGREE when the comma fix is more than MAX_DISAGREE_M from it once the along-track part has been given the lag
  uncertainty (speed x LAG_SLACK_*). The feed then drops the comma fix and, when allowed, uses car_position() instead.

Map lookups only: nothing here reaches steering, the clock, the no-GPS alert or any speed that is not a map lookup.
The one display use: card runs fresh() on the same car fix (bogpilot_card.CarGpsLive) and sends the answer as
bogpilotCarState.carGpsOk, so the onroad no-GPS icon goes away while the map can use the car's position.
Pure (math only).
"""
from __future__ import annotations

import math
from collections import deque

EARTH_RADIUS_M = 6371008.8
CAR_GPS_STALE_S = 2.0          # the frame comes every 1.0 s; no gap over 1.5 s was seen in any analysed drive
MAX_CAR_ACCURACY_M = 25.0      # 0x3D8 accuracy is 7 bits x 0.2 m and tops out at 25.4 m: at the top it is not a number
MAX_DISAGREE_M = 20.0          # healthy comma vs moved car fix: p99 well under this; comma jumps were 20-94 m
LAG_PRIOR_S = 0.6              # pooled median of the measured car-behind-comma lag (AP1; Pre-AP starts from it too)
LAG_MAX_S = 1.5                # largest lag considered (measured 0.28-1.18 s)
LAG_SLACK_UNSETTLED_S = LAG_MAX_S - LAG_PRIOR_S   # before the lag is measured, any lag in 0..LAG_MAX_S is accepted
LAG_SLACK_SETTLED_S = 0.25     # measured lag: drive thirds agreed to about 0.1 s
LAG_WINDOW = 20
LAG_MIN_PAIRS = 3
LAG_MIN_SPEED_MS = 5.0         # slower than this the along-track gap is mostly noise
LAG_MAX_CROSS_M = 8.0          # pairs further apart sideways are not used to measure the lag
LAG_SAMPLE_MARGIN_S = 0.3      # a pair whose along-track gap means a lag outside -0.3..1.8 s is not used either
MIN_HEADING_SPEED_MS = 3.0     # GPS heading is noise below this (gps_feed.MIN_BEARING_SPEED_MS)
FROZEN_M = 0.3                 # the car fix moved less than this between frames while the car moves: a repeat
MAX_REPEATS = 1                # one repeated frame is the car GPS being out of step with the frame; more is not live

# Substitution (a maintainer choice, docs/tesla/DIVERGENCES.md): True = when the comma fix is rejected, or the comma has no usable fix,
# the map lookups use the car's position (moved forward by the measured lag) instead of having no position at all.
# False = reject only: no position until the comma agrees again (Map Curve Speed and map limits pause meanwhile).
SUBSTITUTE_CAR_GPS = True

AGREE = "agree"
DISAGREE = "disagree"
NO_CHECK = "no_check"


def _finite(x):
  try:
    x = float(x)
  except (TypeError, ValueError):
    return None
  return x if math.isfinite(x) else None


def offset_m(lat0, lon0, lat1, lon1):
  """(east, north) metres from point 0 to point 1 (flat earth, fine over a few hundred metres)."""
  north = math.radians(lat1 - lat0) * EARTH_RADIUS_M
  east = math.radians(lon1 - lon0) * EARTH_RADIUS_M * math.cos(math.radians(lat0))
  return east, north


def moved(lat, lon, east, north):
  return (lat + math.degrees(north / EARTH_RADIUS_M),
          lon + math.degrees(east / (EARTH_RADIUS_M * max(math.cos(math.radians(lat)), 1e-6))))


def car_fix_usable(lat, lon, acc) -> bool:
  lat, lon, acc = _finite(lat), _finite(lon), _finite(acc)
  if lat is None or lon is None or acc is None:
    return False
  if abs(lat) > 90.0 or abs(lon) > 180.0 or (lat == 0.0 and lon == 0.0):
    return False
  return 0.0 < acc <= MAX_CAR_ACCURACY_M


class CarFix:
  __slots__ = ("t", "lat", "lon", "acc", "heading", "speed")

  def __init__(self, t, lat, lon, acc, heading, speed):
    self.t, self.lat, self.lon, self.acc, self.heading, self.speed = t, lat, lon, acc, heading, speed

  @property
  def moving(self) -> bool:
    return self.heading is not None and self.speed is not None and self.speed >= MIN_HEADING_SPEED_MS


class CarGpsCheck:
  def __init__(self):
    self.fix: CarFix | None = None
    self.frozen = False
    self.repeat = False            # the last frame repeated the previous position (kept with the previous time)
    self.repeats = 0
    self.frame_nanos = 0
    self.last_frame_t: float | None = None
    self.epoch_behind = False
    self.lags: deque = deque(maxlen=LAG_WINDOW)
    self.rejected = 0
    self.last_distance = None      # metres the last checked comma fix was from the moved car fix (logs and tests)

  def update_car(self, frame_nanos, lat, lon, acc, heading, speed) -> bool:
    """Feed every bogpilotCarState (cheap). frame_nanos = parser time of the 0x3D8 frame the values came from, 0 = none
    (a car or device without the message). True when it carried a new frame. Times are monotonic, like logMonoTime."""
    try:
      frame_nanos = int(frame_nanos or 0)
    except (TypeError, ValueError):
      frame_nanos = 0
    if frame_nanos <= 0 or frame_nanos == self.frame_nanos:
      return False
    self.frame_nanos = frame_nanos
    t = frame_nanos * 1e-9
    prev_frame_t = self.last_frame_t
    self.last_frame_t = t
    self.repeat = False
    if not car_fix_usable(lat, lon, acc):
      self.fix = None
      self.repeats = 0
      self.epoch_behind = False
      return True
    heading, speed = _finite(heading), _finite(speed)
    if heading is not None and not 0.0 <= heading <= 360.0:
      heading = None
    if speed is not None and speed < 0.0:
      speed = None
    fix = CarFix(t, float(lat), float(lon), float(acc), heading, speed)
    prev = self.fix
    dt_frame = (t - prev_frame_t) if prev_frame_t is not None else None
    slow_behind = (self.epoch_behind and not fix.moving and fix.speed is not None and fix.heading is not None)
    if (fix.moving or slow_behind) and prev is not None and dt_frame is not None and 0.0 < dt_frame <= CAR_GPS_STALE_S:
      step = math.hypot(*offset_m(prev.lat, prev.lon, fix.lat, fix.lon))
      if step < FROZEN_M and fix.moving:
        self.repeats += 1
        if self.repeats <= MAX_REPEATS:
          # the previous position again: it still belongs to the previous epoch (catch-up 2x step may arrive 1+ frames later)
          self.fix = CarFix(prev.t, prev.lat, prev.lon, fix.acc, fix.heading, fix.speed)
          self.repeat = True
          self.frozen = False
          self.epoch_behind = True
          return True
        self.frozen = True
        self.epoch_behind = False
      elif step < FROZEN_M:
        # slowed below the heading speed while behind, position unchanged: stopped or repeated, still the old epoch
        self.repeats = 0
        self.frozen = False
        self.fix = CarFix(prev.t, fix.lat, fix.lon, fix.acc, fix.heading, fix.speed)
        return True
      else:
        self.repeats = 0
        self.frozen = False
        if self.epoch_behind:
          v_avg = 0.5 * ((prev.speed if prev.speed is not None else fix.speed) + fix.speed)
          if slow_behind or (fix.speed is not None and fix.speed < MIN_HEADING_SPEED_MS) or\
              (prev.speed is not None and prev.speed < MIN_HEADING_SPEED_MS):
            # a stop or crawl in between makes the average too small: judge the step against the faster speed
            v_avg = max(prev.speed if prev.speed is not None else 0.0, fix.speed if fix.speed is not None else 0.0)
          if step < 1.5 * v_avg * dt_frame:
            # 1x step after a repeat: the underlying GPS epoch only advanced by one frame interval and is still behind.
            # Slowing below the heading speed does not end this: the epoch stays behind until a catch-up step.
            epoch_t = max(min(prev.t + dt_frame, t), t - CAR_GPS_STALE_S)
            fix = CarFix(epoch_t, fix.lat, fix.lon, fix.acc, fix.heading, fix.speed)
          else:
            # 2x catch-up step: underlying GPS epoch caught back up to frame time
            self.epoch_behind = False
    else:
      self.repeats = 0
      self.frozen = False
      self.epoch_behind = False
    self.fix = fix
    return True

  def fresh(self, t) -> bool:
    """A believable car fix for time t: recent, live, and with a known speed (0x2F8), so it can be moved to t."""
    f = self.fix
    if f is None or self.frozen or f.speed is None or (f.heading is None and f.moving):
      return False
    ref_t = self.last_frame_t if self.last_frame_t is not None else f.t
    return -CAR_GPS_STALE_S <= t - ref_t <= CAR_GPS_STALE_S

  @property
  def settled(self) -> bool:
    return len(self.lags) >= LAG_MIN_PAIRS

  def lag(self) -> float:
    if not self.settled:
      return LAG_PRIOR_S
    s = sorted(self.lags)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])

  def _advanced(self, f: CarFix, dt: float):
    if f.heading is None or f.speed is None or f.speed < 0.5:
      return f.lat, f.lon
    d = f.speed * dt
    h = math.radians(f.heading)
    return moved(f.lat, f.lon, d * math.sin(h), d * math.cos(h))

  def car_position(self, t):
    """(lat, lon, bearing or None) of the car fix moved to time t, or None when the car fix is not fresh."""
    if not self.fresh(t):
      return None
    f = self.fix
    dt = min(max(t - f.t + self.lag(), 0.0), CAR_GPS_STALE_S + LAG_MAX_S)
    lat, lon = self._advanced(f, dt)
    return lat, lon, (f.heading % 360.0 if f.moving else None)

  def check(self, t, lat, lon) -> str:
    """Verdict on a usable comma fix at time t: AGREE, DISAGREE or NO_CHECK."""
    lat, lon = _finite(lat), _finite(lon)
    if lat is None or lon is None or not self.fresh(t):
      return NO_CHECK
    f = self.fix
    if not f.moving:
      dist = math.hypot(*offset_m(f.lat, f.lon, lat, lon))
      self.last_distance = dist
      verdict = DISAGREE if dist > MAX_DISAGREE_M else AGREE
    else:
      clat, clon = self._advanced(f, t - f.t)            # car fix moved to the comma time, no lag yet
      east, north = offset_m(clat, clon, lat, lon)       # comma minus car
      h = math.radians(f.heading)
      ux, uy = math.sin(h), math.cos(h)
      along = east * ux + north * uy                      # positive: the comma is ahead (the car fix lags)
      cross = -east * uy + north * ux
      lag = self.lag()
      slack = f.speed * (LAG_SLACK_SETTLED_S if self.settled else LAG_SLACK_UNSETTLED_S)
      along_r = max(abs(along - f.speed * lag) - slack, 0.0)
      self.last_distance = math.hypot(along_r, cross)
      verdict = DISAGREE if self.last_distance > MAX_DISAGREE_M else AGREE
      sample = along / f.speed
      if (verdict == AGREE and f.speed >= LAG_MIN_SPEED_MS and abs(cross) <= LAG_MAX_CROSS_M
          and -LAG_SAMPLE_MARGIN_S <= sample <= LAG_MAX_S + LAG_SAMPLE_MARGIN_S):
        self.lags.append(min(max(sample, 0.0), LAG_MAX_S))
    if verdict == DISAGREE:
      self.rejected += 1
    return verdict
