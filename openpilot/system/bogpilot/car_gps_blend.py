"""Tesla-primary map position selector with comma GPS sanity check and fallback.

Legacy Model S / X (bogpilotCarGps, 0x3D8 + 0x2F8) is consistently more accurate and steadier than the comma GNSS
receiver, both while driving and when parked. Rather than Kalman-blending the two (which oscillated with the arrival
phase between Tesla and comma fixes), this module selects the lag-corrected Tesla position (car_gps_check.car_position)
whenever the car fix is fresh and believable, and uses the comma GPS only as a sanity check and fallback:

- Fresh car fix (car_gps_check.fresh): output car_gps_check.car_position(t). Comma fixes still pass through
  car_gps_check.check() so the Tesla-to-comma lag continues to be learned.
- Transient comma jump (>20 m, DISAGREE): ignored; the healthy car fix stays primary.
- Persistent substantial disagreement (>= PERSISTENT_DISAGREE_M for >= PERSISTENT_DISAGREE_COUNT consecutive usable,
  self-consistent comma fixes): car GPS is marked suspect and output falls back to comma until car agrees again for
  RECOVER_COUNT consecutive fixes. This needs a comma fix with a valid, tight reported accuracy
  (0 < h_acc <= SUSPECT_MAX_COMMA_H_ACC_M) and the car moving (car GPS speed >= SUSPECT_MIN_CAR_SPEED_MS), and the
  consistency streak only counts such fixes. A comma fix with no reported accuracy (the comma 3X modem reports 0.0),
  or a cold-start comma fix while stopped, never marks a fresh car fix suspect.
- Missing, stale, frozen, or implausible car GPS (NO_CHECK): falls back to comma GPS. Cars without Tesla GPS behave
  exactly as before.
- Handoff stability: recovering from comma back to car requires RECOVER_COUNT consecutive fresh, agreeing fixes, and
  source switches within HANDOFF_MAX_M fade linearly over HANDOFF_S seconds to avoid sudden steps.

Map lookups only: nothing here reaches steering, the clock, the no-GPS alert, logs, or any speed that is not a map
lookup. Pure (math only).
"""
from __future__ import annotations

import math

from openpilot.system.bogpilot import car_gps_check as cgc

PERSISTENT_DISAGREE_M = 50.0        # m: substantial disagreement required before comma overrides a fresh car fix
PERSISTENT_DISAGREE_COUNT = 5       # consecutive usable, self-consistent comma fixes to mark car GPS suspect
COMMA_STEP_TOL_M = 15.0             # m: max |actual - speed * dt| for comma fixes to count as self-consistent
COMMA_STEP_MIN_DT_S = 0.5           # s: minimum interval for comma step consistency
COMMA_STEP_MAX_DT_S = 2.5           # s: maximum interval for comma step consistency
SUSPECT_MAX_COMMA_H_ACC_M = 10.0    # m: comma fix must report a valid, tight accuracy (0 < h_acc <= this) to suspect car GPS
SUSPECT_MIN_CAR_SPEED_MS = 3.0      # m/s: car GPS speed must show the car moving before comma may suspect car GPS
RECOVER_COUNT = 2                   # consecutive fresh, agreeing car checks before switching back from comma to car
HANDOFF_S = 2.0                     # s: smooth linear fade duration on source handoff
HANDOFF_MAX_M = cgc.MAX_DISAGREE_M  # m: fade only when the two sources are within this distance; snap otherwise

# Maintainer switch: True = Tesla car GPS is primary while fresh; False = comma-only cross-check mode (car_gps_check).
BLEND_CAR_GPS = True


def _finite(x):
  try:
    x = float(x)
  except (TypeError, ValueError):
    return None
  return x if math.isfinite(x) else None


class GpsBlend:
  """Tesla-primary position selector with comma sanity check, recovery hysteresis, and smooth handoff."""

  def __init__(self, check: cgc.CarGpsCheck):
    self.check = check
    self.reset()

  def reset(self):
    self.source: str | None = None
    self.last_pos: tuple[float, float] | None = None
    self.last_t: float | None = None
    self.handoff_t: float | None = None
    self.handoff_offset: tuple[float, float] = (0.0, 0.0)
    self.disagree_streak: int = 0
    self.comma_consistent_streak: int = 0
    self.prev_comma: tuple[float, float, float, float | None] | None = None
    self.car_suspect: bool = False
    self.recover_streak: int = 0

  @property
  def active(self) -> bool:
    return self.source == "car"

  @property
  def using_car(self) -> bool:
    return self.source == "car"

  def _car_moving(self) -> bool:
    """The car's own GPS speed says the car is moving (vEgo is not available here; the comma speed is not trusted)."""
    f = self.check.fix
    spd = _finite(f.speed) if (f is not None and f.speed is not None) else None
    return spd is not None and spd >= SUSPECT_MIN_CAR_SPEED_MS

  def _comma_accuracy_tight(self, h_acc) -> bool:
    acc = _finite(h_acc)
    return acc is not None and 0.0 < acc <= SUSPECT_MAX_COMMA_H_ACC_M

  def _record_comma(self, t: float, lat: float, lon: float, speed, trusted: bool = True) -> None:
    spd = _finite(speed)
    if spd is not None and spd < 0.0:
      spd = 0.0
    if not trusted:
      # a comma fix without tight accuracy, or one taken while the car is stopped, never builds consistency
      self.comma_consistent_streak = 0
      self.prev_comma = (t, lat, lon, spd)
      return
    if self.prev_comma is not None:
      pt, plat, plon, pspd = self.prev_comma
      dt = t - pt
      if COMMA_STEP_MIN_DT_S <= dt <= COMMA_STEP_MAX_DT_S:
        step = math.hypot(*cgc.offset_m(plat, plon, lat, lon))
        if spd is not None and pspd is not None:
          expected = 0.5 * (spd + pspd) * dt
        elif spd is not None:
          expected = spd * dt
        elif pspd is not None:
          expected = pspd * dt
        else:
          expected = 0.0
        if abs(step - expected) <= COMMA_STEP_TOL_M:
          self.comma_consistent_streak += 1
        else:
          self.comma_consistent_streak = 0
      elif dt > COMMA_STEP_MAX_DT_S or dt < 0.0:
        self.comma_consistent_streak = 0
    self.prev_comma = (t, lat, lon, spd)

  def _predicted_car_at(self, t: float) -> tuple[float, float] | None:
    """Best-effort car position at t for smooth car->comma handoff even right after staleness."""
    f = self.check.fix
    if f is None or self.check.frozen or f.speed is None or (f.moving and f.heading is None):
      return None
    dt_raw = t - f.t
    if not (0.0 <= dt_raw <= cgc.CAR_GPS_STALE_S + 2.0):
      return None
    dt = min(max(dt_raw + self.check.lag(), 0.0), cgc.CAR_GPS_STALE_S + 2.0 + cgc.LAG_MAX_S)
    return self.check._advanced(f, dt)

  def _emit(self, t: float, lat: float, lon: float, new_source: str,
            old_pos_at_t: tuple[float, float] | None = None) -> tuple[float, float]:
    if self.source is not None and self.source != new_source and old_pos_at_t is not None:
      de, dn = cgc.offset_m(lat, lon, old_pos_at_t[0], old_pos_at_t[1])
      if math.hypot(de, dn) <= HANDOFF_MAX_M:
        self.handoff_t = t
        self.handoff_offset = (de, dn)
      else:
        self.handoff_t = None
        self.handoff_offset = (0.0, 0.0)
    elif self.source != new_source:
      self.handoff_t = None
      self.handoff_offset = (0.0, 0.0)

    self.source = new_source
    out_lat, out_lon = lat, lon
    if self.handoff_t is not None:
      elapsed = t - self.handoff_t
      if 0.0 <= elapsed < HANDOFF_S:
        # Step partway on the handoff tick itself (1/(HANDOFF_S+1) toward new), reaching 100% by elapsed == HANDOFF_S
        w = max(0.0, 1.0 - (elapsed + 1.0) / (HANDOFF_S + 1.0))
        if w > 0.0:
          out_lat, out_lon = cgc.moved(lat, lon, w * self.handoff_offset[0], w * self.handoff_offset[1])
      else:
        self.handoff_t = None
        self.handoff_offset = (0.0, 0.0)

    self.last_pos = (out_lat, out_lon)
    self.last_t = t
    return out_lat, out_lon

  def car(self, t: float):
    """A new car frame arrived at time t (check.update_car already ran). Returns (lat, lon) when car is usable, else None."""
    if self.car_suspect:
      return None
    p = self.check.car_position(t)
    if p is None:
      return None
    if self.source is None:
      return self._emit(t, p[0], p[1], "car")
    if self.source == "car":
      return self._emit(t, p[0], p[1], "car")
    return None

  def comma(self, t: float, lat: float, lon: float, h_acc, verdict: str, speed=None, bearing=None):
    """A usable comma fix at time t with car_gps_check's verdict on it. Returns the (lat, lon) to use, or None."""
    comma_trusted = self._comma_accuracy_tight(h_acc) and self._car_moving()
    self._record_comma(t, lat, lon, speed, trusted=comma_trusted)

    if verdict == cgc.NO_CHECK:
      self.disagree_streak = 0
      self.recover_streak = 0
      if self.check.fix is None and self.source is None:
        return lat, lon
      old_pos = self._predicted_car_at(t) if self.source == "car" else None
      return self._emit(t, lat, lon, "comma", old_pos_at_t=old_pos)

    if verdict == cgc.AGREE:
      self.disagree_streak = 0
      cp = self.check.car_position(t)
      if cp is None:
        old_pos = self._predicted_car_at(t) if self.source == "car" else None
        return self._emit(t, lat, lon, "comma", old_pos_at_t=old_pos)
      if self.car_suspect or self.source == "comma":
        self.recover_streak += 1
        if self.recover_streak < RECOVER_COUNT:
          return self._emit(t, lat, lon, "comma")
        self.car_suspect = False
        self.recover_streak = 0
        return self._emit(t, cp[0], cp[1], "car", old_pos_at_t=(lat, lon))
      self.recover_streak = 0
      return self._emit(t, cp[0], cp[1], "car")

    # verdict == cgc.DISAGREE
    self.recover_streak = 0
    dist = self.check.last_distance
    if dist is not None and dist >= PERSISTENT_DISAGREE_M:
      self.disagree_streak += 1
    else:
      self.disagree_streak = 0

    if (comma_trusted
        and self.disagree_streak >= PERSISTENT_DISAGREE_COUNT
        and self.comma_consistent_streak >= PERSISTENT_DISAGREE_COUNT - 1):
      self.car_suspect = True

    if self.car_suspect:
      return self._emit(t, lat, lon, "comma")

    cp = self.check.car_position(t)
    if cp is None:
      return None
    return self._emit(t, cp[0], cp[1], "car")
