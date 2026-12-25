"""No-GPS indicator: the crossed-out satellite beside the record button (comma 3X) and in the lower right of the
camera view (comma 4), shown onroad while there is no usable GPS fix.

Corner speeds from maps (mapd) need a GPS position, so while this icon is up the map-based corner speeds may be
missing or stale; once it goes away they are back. "Usable" is the test the mapd position feed applies, from one
shared helper (system/bogpilot/gps_fix.position_usable: a fix flag, a sane position and horizontal accuracy within its
limit, where a comma 3X qcomgpsd fix reports no accuracy), on the GPS message the UI already receives (ui_state's one
GPS subscription), so this adds no reads of its own.

Legacy Model S / X: the car's own GPS has a fix within about a second of starting, while the comma 3X GPS can take
minutes, and the map position uses the car's fix meanwhile. So a good car fix counts too: card runs the map feed's
car GPS test and sends the result as bogpilotCarState.carGpsOk, a message the HUD already receives (car_fix_ok).
The blended map position only exists while one of the two is good, so comma-or-car covers it.

0.9.7 showed it after liveLocationKalman.gpsOK had been false for 5 s, with the red slash blinking 1 s on / 1 s off.
liveLocationKalman is gone in 0.11, so the fix comes from the GPS message directly; the debounce and blink are kept.
Pure logic (no pyray): the painters are redesign.paint_no_gps_indicator and c4_paint.paint_no_gps_indicator.
"""
from __future__ import annotations

from openpilot.system.bogpilot.gps_fix import GPS_STALE_S, MAX_HORIZONTAL_ACCURACY_M, position_usable  # noqa: F401

SHOW_AFTER_S = 5.0     # no usable fix for this long before the icon shows (0.9.7 NOGPS_DEBOUNCE_MS)
HIDE_AFTER_S = 2.0     # a usable fix held this long before it hides, so a fix that comes and goes does not flicker
STALE_S = GPS_STALE_S  # matches mapd_v2.GPS_FRESH_S and gps_feed.STALE_S so icon tracks what mapd v2 sees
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


CAR_STATE = "bogpilotCarState"


def car_fix_ok(psm, since: float, now: float) -> bool:
  """True when the latest bogpilotCarState (the UI SubMaster or the HUD's existing bogpilotPlan / bogpilotCarState
  read) is from this drive, fresh and valid, and says card's car GPS test passed (carGpsOk)."""
  try:
    if psm is None or CAR_STATE not in getattr(psm, "data", {}):
      return False
    t = psm.recv_time[CAR_STATE]
    if not psm.valid[CAR_STATE] or t < since or now - t > STALE_S:
      return False
    return bool(psm[CAR_STATE].carGpsOk)
  except (KeyError, AttributeError, TypeError, ValueError):
    return False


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
