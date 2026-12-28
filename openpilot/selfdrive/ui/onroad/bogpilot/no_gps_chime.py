"""No-GPS chime: one pre_alert.wav when the no-GPS icon appears more than 60 s after the drive started.

The trigger (NoGpsChime) is pure logic. It sees the icon state each frame on the comma 3X (BogPilotHudRenderer) and the
comma 4 (BogPilotMiciHudRenderer), and fires only on a hidden -> shown transition that happens more than
CHIME_AFTER_DRIVE_S after the drive started (bogpilot_hud._bp_drive_start). An icon that appeared during the first
minute stays silent even if it is still up later, and a dropout sounds once, not while the icon stays up.

The UI cannot ask soundd for a sound through cereal without touching selfdrive alerts, so a fired chime bumps a counter
in the BogPilot file store (NoGpsChime, next to the Alert Volume rows). soundd polls that counter and plays
pre_alert.wav only while no driving alert is playing; a request that arrives during an alert waits until the alert has
finished, and a driving alert that starts during the chime cuts the chime, never the other way round.
"""
from __future__ import annotations

import os
from pathlib import Path

CHIME_AFTER_DRIVE_S = 60.0     # the icon must appear more than this long after the drive started
REQUEST_FILE = "NoGpsChime"     # counter in the BogPilot file store, bumped once per chime


class NoGpsChime:
  """Hidden -> shown edges of the no-GPS icon, one chime per dropout, silent in the first minute of the drive."""

  def __init__(self, after_s: float = CHIME_AFTER_DRIVE_S):
    self.after_s = after_s
    self.reset()

  def reset(self) -> None:
    self._shown = False
    self._drive_start = None

  def update(self, shown: bool, onroad: bool, now: float, drive_start: float) -> bool:
    """Call once per frame with the icon state. Returns True exactly once per dropout that should chime."""
    if not onroad:
      self.reset()
      return False
    if self._drive_start != drive_start:   # new drive: the icon starts hidden
      self._drive_start = drive_start
      self._shown = False
    shown = bool(shown)
    rising = shown and not self._shown
    self._shown = shown
    return bool(rising and (now - drive_start) > self.after_s)


def request_path() -> Path:
  return Path(os.getenv("BOGPILOT_PARAMS_DIR", "/data/params_bogpilot")) / REQUEST_FILE


def read_request() -> int:
  """Current chime counter, 0 when missing or unreadable."""
  try:
    return int(request_path().read_text(encoding="utf-8").strip() or 0)
  except (OSError, ValueError):
    return 0


def request_chime() -> None:
  """Ask soundd for one chime. Never raises: a failed write only loses the chime."""
  try:
    from openpilot.common.bogpilot_store import write_text
    write_text(REQUEST_FILE, str(read_request() + 1))
  except Exception:
    try:
      path = request_path()
      path.parent.mkdir(parents=True, exist_ok=True)
      tmp = path.with_name(path.name + ".tmp")
      tmp.write_text(str(read_request() + 1), encoding="utf-8")
      os.replace(tmp, path)
    except OSError:
      pass
