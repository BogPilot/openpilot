"""Blend of the comma GPS and the car's own GPS for the map position (Map Curve Speed, map speed limits, Mapbox filler).

Measured on the bench drives (docs/tesla/DIVERGENCES.md): both give a new position once a second. Once moved forward by
its lag (car_gps_check), the car's fix is about as accurate as the comma's in normal driving, has far smaller worst
cases and stands still when parked; the comma jumped up to 94 m. (A repeated car frame is handled in car_gps_check.) Neither reports a useful accuracy (the
comma reports none; the car says 1.4-1.8 m nearly always, two to five times better than its measured error, and the
number does not follow the error). So both are used with fixed weights measured from the drives.

A small Kalman filter on the east/north position, run only when a fix arrives (about twice a second, no timer):
- predict: constant velocity from the newest speed and heading (the comma's, else the car's). Its noise is deliberately
  large (ACCEL_SIGMA): the GPS errors last for seconds and the GPS headings lag turns, so a tight filter would follow its
  own prediction off the road in a turn. With it loose the result stays close to a weighted mean of the two fixes;
- comma fix: noise COMMA_SIGMA_M (or its own reported accuracy, when it reports one). A comma fix that car_gps_check
  rejects (more than 20 m off the car) is not used at all;
- car fix: car_gps_check.car_position() (moved forward by the learned lag), noise CAR_SIGMA_M across the road and more
  along it (speed x the lag uncertainty); a car fix that reports a worse accuracy weighs less;
- no fresh car fix (car_gps_check.fresh): the filter is dropped and the comma fix is used exactly as before. A car fix
  more than 20 m from the estimate, or a gap over MAX_PREDICT_S, restarts it.

Map lookups only: nothing here reaches steering, the clock, the no-GPS alert, logs or any speed that is not a map lookup.
Pure (math only).
"""
from __future__ import annotations

import math

from openpilot.system.bogpilot import car_gps_check as cgc

COMMA_SIGMA_M = 3.0            # comma fix error, 1 sigma per axis, when it reports no accuracy (measured 2.5-3)
CAR_SIGMA_M = 2.5              # lag-corrected car fix, 1 sigma per axis (measured 2-2.5)
ACCEL_SIGMA = 15.0             # m/s^2 equivalent; replays: 10-20 all fine, below 8 the turns go wrong
RESET_M = cgc.MAX_DISAGREE_M   # a car fix this far from the estimate restarts the filter from the car fix
MAX_PREDICT_S = 2.5            # no prediction across longer gaps (then the filter restarts)

# Blend (a maintainer choice, docs/tesla/DIVERGENCES.md): True = while the car GPS is fresh, the map position is the
# blend of both. False = the comma fix as it is, the car only when the comma is rejected or missing (car_gps_check).
BLEND_CAR_GPS = True


class GpsBlend:
  def __init__(self, check: cgc.CarGpsCheck):
    self.check = check
    self.reset()

  def reset(self):
    self.lat0 = self.lon0 = None
    self.x = None                # [east, north] metres from (lat0, lon0)
    self.p = None                # 2x2 covariance as [pee, pen, pnn]
    self.t = None
    self.vel = None              # (t, speed m/s, heading deg or None) of the newest motion

  @property
  def active(self) -> bool:
    return self.x is not None

  def _start(self, t, lat, lon, sig):
    self.lat0, self.lon0 = lat, lon
    self.x = [0.0, 0.0]
    self.p = [sig * sig, 0.0, sig * sig]
    self.t = t

  def _motion(self, t, speed, heading_deg):
    if speed is None or not math.isfinite(speed):
      return
    if heading_deg is None or not math.isfinite(heading_deg) or speed < cgc.MIN_HEADING_SPEED_MS:
      heading_deg = None
    self.vel = (t, max(float(speed), 0.0), heading_deg)

  def _predict(self, t) -> bool:
    dt = t - self.t
    if dt <= 0.0:
      return True
    if dt > MAX_PREDICT_S:
      return False
    if self.vel is not None and self.vel[2] is not None:
      d, h = self.vel[1] * dt, math.radians(self.vel[2])
      self.x[0] += d * math.sin(h)
      self.x[1] += d * math.cos(h)
    q = (0.5 * ACCEL_SIGMA * dt * dt) ** 2
    self.p[0] += q
    self.p[2] += q
    self.t = t
    return True

  def _update(self, ze, zn, ree, ren, rnn):
    pe, pc, pn = self.p
    see, sen, snn = pe + ree, pc + ren, pn + rnn
    det = see * snn - sen * sen
    if det <= 1e-9:
      return
    ie, ic, i_n = snn / det, -sen / det, see / det
    k00, k01 = pe * ie + pc * ic, pe * ic + pc * i_n          # K = P S^-1
    k10, k11 = pc * ie + pn * ic, pc * ic + pn * i_n
    ye, yn = ze - self.x[0], zn - self.x[1]
    self.x[0] += k00 * ye + k01 * yn
    self.x[1] += k10 * ye + k11 * yn
    self.p = [(1 - k00) * pe - k01 * pc, (1 - k00) * pc - k01 * pn, -k10 * pc + (1 - k11) * pn]   # (I - K) P

  def _out(self):
    return cgc.moved(self.lat0, self.lon0, self.x[0], self.x[1])

  def car(self, t):
    """A new car frame arrived at time t (check.update_car already ran). Returns the blended (lat, lon) or None."""
    if self.check.repeat:                                    # the previous position again: nothing new to add
      return self._out() if self.active and self.check.fresh(t) else None
    p = self.check.car_position(t)
    if p is None:
      self.reset()
      return None
    f = self.check.fix
    if self.vel is None or t - self.vel[0] > 1.5:            # no newer comma motion: the car's speed and heading
      self._motion(t, f.speed, f.heading if f.moving else None)
    cross = max(CAR_SIGMA_M, f.acc)
    lag_sigma = 0.5 * (cgc.LAG_SLACK_SETTLED_S if self.check.settled else cgc.LAG_SLACK_UNSETTLED_S)
    along = math.hypot(cross, lag_sigma * (f.speed or 0.0))
    if not self.active or not self._predict(t):
      self._start(t, p[0], p[1], along)
      return self._out()
    ze, zn = cgc.offset_m(self.lat0, self.lon0, p[0], p[1])
    if math.hypot(ze - self.x[0], zn - self.x[1]) > RESET_M:
      self._start(t, p[0], p[1], along)
      return self._out()
    if f.moving:
      h = math.radians(f.heading)
      ux, uy = math.sin(h), math.cos(h)
      a2, c2 = along * along, cross * cross
      self._update(ze, zn, a2 * ux * ux + c2 * uy * uy, (a2 - c2) * ux * uy, a2 * uy * uy + c2 * ux * ux)
    else:
      self._update(ze, zn, cross * cross, 0.0, cross * cross)
    return self._out()

  def comma(self, t, lat, lon, h_acc, verdict, speed=None, bearing=None):
    """A usable comma fix at time t with car_gps_check's verdict on it. Returns the (lat, lon) to use, or None."""
    self._motion(t, speed, bearing)
    if verdict == cgc.NO_CHECK:
      self.reset()                                            # no fresh car GPS: the comma fix as before
      return lat, lon
    if not self.active or not self._predict(t):
      p = self.check.car_position(t)
      if p is None:
        self.reset()
        return (lat, lon) if verdict == cgc.AGREE else None
      self._start(t, p[0], p[1], CAR_SIGMA_M)
    if verdict == cgc.AGREE:
      sig = h_acc if (h_acc is not None and math.isfinite(h_acc) and h_acc > 0.0) else COMMA_SIGMA_M
      ze, zn = cgc.offset_m(self.lat0, self.lon0, lat, lon)
      self._update(ze, zn, sig * sig, 0.0, sig * sig)
    return self._out()
