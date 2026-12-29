"""No-GPS indicator: the crossed-out satellite beside the record button (comma 3X) and in the lower right of the
camera view (comma 4), shown onroad while there is no usable GPS fix.

Corner speeds from maps (mapd) need a GPS position, so while this icon is up the map-based corner speeds may be
missing or stale; once it goes away they are back. "Usable" is the test the mapd position feed applies, from one
shared helper (system/bogpilot/gps_fix.position_usable: a fix flag, a sane position and horizontal accuracy within its
limit, where a comma 3X qcomgpsd fix reports no accuracy), on the GPS message the UI already receives (ui_state's one
GPS subscription), so this adds no reads of its own.

Legacy Model S / X: the car's own GPS is blended/published onto gpsLocation / gpsLocationExternal by qcomgpsd and
ubloxd. The no-GPS icon intentionally checks ONLY gpsLocation / gpsLocationExternal (never a bogpilotCarState
shortcut), so the icon stays visible whenever mapd v2 is not actually receiving a fresh, valid GPS fix.

0.9.7 showed it after liveLocationKalman.gpsOK had been false for 5 s, with the red slash blinking 1 s on / 1 s off.
liveLocationKalman is gone in 0.11, so the fix comes from the GPS message directly. The show delay is now 1 s, so the
driver learns sooner, before a turn, that mapd v2 has no position; the hide delay and the blink are kept.
The separate CSC map icon (CscMapIndicator, redesign.paint_csc_map_indicator) shows when mapd v2 is not delivering a
live, accepted map path while GPS is fine; it reads bogpilotPlan, which the UI already receives.
Pure logic (no pyray): the painters are redesign.paint_no_gps_indicator and c4_paint.paint_no_gps_indicator.
"""
from __future__ import annotations

import math

from openpilot.system.bogpilot.gps_fix import GPS_STALE_S, MAX_HORIZONTAL_ACCURACY_M, position_usable  # noqa: F401

SHOW_AFTER_S = 1.0     # no usable fix for this long before the icon shows (0.9.7 used 5 s, NOGPS_DEBOUNCE_MS)
HIDE_AFTER_S = 2.0     # a usable fix held this long before it hides, so a fix that comes and goes does not flicker
STALE_S = GPS_STALE_S  # matches mapd_v2.GPS_FRESH_S and gps_feed.STALE_S so icon tracks what mapd v2 sees
PLAN_STALE_S = 2.0     # s, bogpilotPlan older than this while CSC expects map data counts as unhealthy
MAX_CLOCK_SKEW_S = 1.0 # s, tolerate slight negative age when psm updates after now; reject wildly future timestamps
GPS_RECOVERY_GRACE_S = 3.0  # s, hold back the CSC map icon after GPS recovers while mapd v2 catches up
BLINK_S = 1.0          # red slash 1 s on / 1 s off


def fix_usable(sm, service: str, started_frame: int, now: float) -> bool:
  """True when the latest message on `service` (already in the UI SubMaster) is a usable fix for this drive."""
  try:
    if sm.recv_frame[service] < started_frame or not sm.valid[service]:
      return False
    if now - sm.recv_time[service] > STALE_S:
      return False
    g = sm[service]
    return position_usable(g.hasFix, g.latitude, g.longitude, g.horizontalAccuracy, getattr(g, "source", None))
  except (KeyError, AttributeError, TypeError, ValueError):
    return False


def _plan_source(sm, psm):
  for src in (sm, psm):
    if src is None:
      continue
    try:
      if "bogpilotPlan" in src.recv_frame:
        return src
    except (AttributeError, TypeError):
      continue
  return None


def mapd_usable(sm, started_frame: int, now: float, psm=None) -> bool:
  """True when mapd v2 is either not expected by CSC or is actively delivering a live, accepted map path to
  CurveSpeedPlanner (bogpilotPlan.cscMapReady). Straight roads with no curves ahead report cscMapReady=True.
  If no bogpilotPlan has arrived yet in this drive (non-CSC / stock / GPS-only harness), returns True."""
  src = _plan_source(sm, psm)
  if src is None:
    return True
  try:
    if src.recv_frame["bogpilotPlan"] < started_frame:
      return True
    plan = src["bogpilotPlan"]
    if not bool(getattr(plan, "cscMapExpected", False)):
      return True
    # Note: bogpilotPlan.valid reflects planner activity (CSC/SLC/force-stop), not message health; use freshness + dedicated fields.
    age = now - src.recv_time["bogpilotPlan"]
    if not math.isfinite(age) or age < -MAX_CLOCK_SKEW_S or age > PLAN_STALE_S:
      return False
    return bool(getattr(plan, "cscMapReady", False))
  except (KeyError, AttributeError, TypeError, ValueError):
    return False


def mapd_expected(sm, started_frame: int, psm=None) -> bool:
  """True when this drive's bogpilotPlan says CSC expects map data (CSC + Map Curve Speed on, supported car)."""
  src = _plan_source(sm, psm)
  if src is None:
    return False
  try:
    if src.recv_frame["bogpilotPlan"] < started_frame:
      return False
    return bool(getattr(src["bogpilotPlan"], "cscMapExpected", False))
  except (KeyError, AttributeError, TypeError, ValueError):
    return True    # mapd_usable reports an unreadable plan as unhealthy, after the usual show delay


class NoGpsIndicator:
  """Debounced show / hide. update() returns whether the icon is shown this frame; offroad it is always hidden."""

  def __init__(self, show_after_s: float = SHOW_AFTER_S, hide_after_s: float = HIDE_AFTER_S):
    self.show_after_s = show_after_s
    self.hide_after_s = hide_after_s
    self.reset()

  def reset(self) -> None:
    self.visible = False
    self._since = None      # time the raw state last flipped against the shown state
    self._shown_at = None

  def update(self, now: float, onroad: bool, fix_ok: bool) -> bool:
    if not onroad:
      self.reset()
      return False
    want = not fix_ok
    if want == self.visible:
      self._since = None
    else:
      if self._since is None:
        self._since = now
      if now - self._since >= (self.show_after_s if want else self.hide_after_s):
        self.visible = want
        self._since = None
        self._shown_at = now if want else None
    return self.visible

  def slash_on(self, now: float) -> bool:
    """Red slash phase: on for BLINK_S, off for BLINK_S, starting on when the icon appears."""
    if not self.visible or self._shown_at is None:
      return False
    return int((now - self._shown_at) // BLINK_S) % 2 == 0


class CscMapIndicator(NoGpsIndicator):
  """Separate CSC map icon: GPS is fine, map curves are expected, but mapd v2 data is not reaching CSC.
  Hidden whenever GPS is missing, while the no-GPS icon is still up, and for GPS_RECOVERY_GRACE_S after GPS returns."""

  def reset(self) -> None:
    super().reset()
    self._had_gps_fault = False
    self._gps_recovered_at = None
    self.chime_active = False    # the same map dropout, also while temporarily covered by a GPS loss

  def update(self, now: float, onroad: bool, fix_ok: bool, mapd_ok: bool = True, gps_icon: bool = False,
             expected: bool = True) -> bool:
    if not onroad:
      self.reset()
      return False
    if not fix_ok:
      self._had_gps_fault = True
      self._gps_recovered_at = None
    elif self._had_gps_fault:
      self._had_gps_fault = False
      self._gps_recovered_at = now
    elif mapd_ok:
      # mapd v2 has caught up after GPS recovery; a later mapd fault gets its normal show delay.
      self._gps_recovered_at = None
    in_grace = (self._gps_recovered_at is not None
                and 0.0 <= now - self._gps_recovered_at < GPS_RECOVERY_GRACE_S)
    if not in_grace:
      self._gps_recovered_at = None
    if not expected:
      # CSC or Map Curve Speed turned off, or unsupported car: hide at once.
      self.visible = False
      self._since = None
      self._shown_at = None
      self.chime_active = False
      return False
    if not fix_ok or gps_icon or in_grace:
      self.visible = False
      self._since = None
      self._shown_at = None
      self.chime_active = bool(self.chime_active and not mapd_ok)
      return False
    continued = self.chime_active
    super().update(now, onroad, bool(mapd_ok))
    # Keep the chime latch through the show delay when the same map dropout returns after a GPS loss.
    self.chime_active = self.visible or (continued and not mapd_ok)
    return self.visible
