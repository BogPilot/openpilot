"""Jetlink's row in the Developer panel, shared by the comma 3X and the comma 4 panels so both show the same rule and words.

The row is a mode picker over the JetlinkLink setting: Off (0), USB computer or Android (1, a Jetson, an Apple silicon Mac, a Linux PC
or an Android phone on the USB-C port) and iPhone (2, which puts a small network link on the cable, the only kind an iPhone app can
use). The Wi-Fi test mode (3) is set over SSH and shows as Wi-Fi; stepping off it is fine, but the row never steps onto it. Any
nonzero value counts as on everywhere else (the status line, the Big model rows, the JETLINK MODEL page). With the car on a change is
saved at once and takes effect after the car restarts (modeld decides once per start whether the big model joins, and Jetlink holds a
switch between the USB and iPhone cable until the car is off), and turning the link on or off is refused while openpilot is engaged,
so a link that is carrying the big model never drops under the driver. Nothing is polled for the row itself: the mode is read when the
panel opens and after each change. While the link is on, the status text asks Jetlink only while the link is on and the row is being
drawn, at most once a second.

The read-only "Big model" row under it (both panels) shows the big model Jetlink will run and its state, from the same
once-a-second status read (one hooks().status() call shared by the status text and the row, never more often).
"""
import re
import time
from typing import NamedTuple

from openpilot import jetlink_adapter

TITLE = "Jetlink"
HELP = ("Runs openpilot's large driving model on a computer or phone plugged into the USB-C port. Pick USB computer or Android for a "
        "Jetson, an Apple silicon Mac, a Linux PC with an NVIDIA GPU or an Android phone, and iPhone for an iPhone or iPad. Experimental. "
        "If the link drops or lags while engaged, the device says TAKE CONTROL and keeps driving on the small model. Power the device "
        "from the car, never from the computer. Set it up with the car off. A change made while the car is on is saved at once and "
        "takes effect after the car restarts. The USB port is used by Jetlink in the USB computer or Android and iPhone modes, so "
        "ADB over USB is unavailable.")
MODE_OFF, MODE_USB, MODE_IPHONE, MODE_WIFI = 0, 1, 2, 3
HOLDS_PORT = (MODE_USB, MODE_IPHONE)   # the modes that take the comma's USB-C port; Off and Wi-Fi leave it alone (jetlink settings.holds_port)
MODE_LABELS = {MODE_OFF: "Off", MODE_USB: "USB computer or Android", MODE_IPHONE: "iPhone", MODE_WIFI: "Wi-Fi"}
PICKABLE = (MODE_OFF, MODE_USB, MODE_IPHONE)   # what a tap can set; Wi-Fi is set over SSH
STATUS_TTL_S = 1.0
MODEL_TITLE = "Big model"
NO_MODEL = "none"
WARP_KEY = "JetlinkEarlyWarp"
WARP_TITLE = "Jetlink early warp"
WARP_HELP = ("Starts preparing each camera frame for the big model before the frame is complete, which shortens the delay on the "
             "link. Only while Jetlink is on and the big model drives; it costs a little CPU and GPU time on the device. On by "
             "default on this test branch. A change applies the next time the car starts, also when it is made while the car is on.")

_status = (-1e9, None, None)
_DATE = re.compile(r"\s*\([A-Z][a-z]+ \d{1,2}, \d{4}\)\s*$")


def short_name(name) -> str:
  """A model's name without the index's trailing build date ("Name (November 18, 2026)" is "Name")."""
  name = str(name or "")
  return _DATE.sub("", name) or name


def mode_of(params) -> int:
  """The JetlinkLink setting as an int: unset or unreadable is 0 (off)."""
  try:
    return int(params.get("JetlinkLink") or 0)
  except Exception:
    return MODE_OFF


def mode_label(mode: int) -> str:
  """The row's words for a mode. A value this build does not know is shown as it is, never as another mode."""
  return MODE_LABELS.get(mode, f"Mode {mode}")


def is_on(params) -> bool:
  return mode_of(params) != MODE_OFF


def next_mode(mode: int, delta: int) -> int:
  """One step along Off, USB computer or Android, iPhone. A step off Wi-Fi (or any unknown value) goes to iPhone going down, and nowhere
  going up; the ends do not wrap."""
  if mode in PICKABLE:
    return PICKABLE[max(0, min(len(PICKABLE) - 1, PICKABLE.index(mode) + delta))]
  return PICKABLE[-1] if delta < 0 else mode


def cycle_mode(mode: int) -> int:
  """One tap on the comma 4's single button: Off, USB computer or Android, iPhone, then Off again. From Wi-Fi or any other value, Off."""
  return PICKABLE[(PICKABLE.index(mode) + 1) % len(PICKABLE)] if mode in PICKABLE else MODE_OFF


ENGAGED_REFUSAL = "Disengage first"
ONROAD_SHORT = "After restart"
ONROAD_DETAIL = ("The car is on. A change here is saved at once and takes effect after the car restarts: the big model joins the "
                 "driving model when the car starts, and a switch between USB computer or Android and iPhone is made when the car is "
                 "turned off. Turning Jetlink off stops the link at once and the small model keeps driving; the big model is back "
                 "after the next start.")
ENGAGED_DETAIL = ("Turning Jetlink on or off is refused while openpilot is engaged, so a link that carries the big model never drops "
                  "under you. Disengage first. Switching between USB computer or Android and iPhone is allowed: it waits until the "
                  "car is turned off.")


class Note(NamedTuple):
  short: str    # right-hand text of the note row
  detail: str   # the explanation under it


class ModeRow:
  """The row's state for one panel: the mode as last read, and the only writer of JetlinkLink.

  `offroad` is the edit gate (the panels pass onroad_policy.editor for the JetlinkLink row: always open, with the car on too). It is
  checked again at every write, so a tap that arrives when the gate has closed does nothing (a doubt counts as closed).
  `engaged` says whether openpilot is engaged (a doubt counts as engaged): a write that turns the link on or off, that is changes
  whether the USB-C port is held, is refused then, with `refused` saying why. `on_change(old, new)` runs after a write (the reboot
  prompt while the car is on)."""

  def __init__(self, params, offroad, engaged=None, on_change=None, defer_write: bool = False):
    self._params = params
    self._offroad = offroad
    self._engaged = engaged
    self._on_change = on_change
    self._defer_write = bool(defer_write)
    self.mode = mode_of(params)
    self._committed = self.mode
    self.refused = ""   # why the last tap changed nothing, '' after a tap that did or one that had nowhere to go

  @property
  def on(self) -> bool:
    return self.mode != MODE_OFF

  @property
  def dirty(self) -> bool:
    return self._defer_write and self.mode != self._committed

  @property
  def label(self) -> str:
    return mode_label(self.mode)

  def refresh(self) -> int:
    self.mode = mode_of(self._params)
    self._committed = self.mode
    self.refused = ""
    return self.mode

  def is_engaged(self) -> bool:
    if self._engaged is None:
      return False
    try:
      return bool(self._engaged())
    except Exception:
      return True

  def set(self, mode: int) -> bool:
    """Write `mode` if the edit gate is open and it is a mode a tap may set. Returns whether it wrote."""
    self.refused = ""
    try:
      allowed = bool(self._offroad())
    except Exception:
      allowed = False
    if not allowed or mode not in PICKABLE:
      return False
    old = self.mode
    if (old in HOLDS_PORT) != (mode in HOLDS_PORT) and self.is_engaged():
      self.refused = ENGAGED_REFUSAL
      return False
    self._params.put("JetlinkLink", mode, block=True)
    self.mode = mode
    self._committed = mode
    if self._on_change is not None:
      try:
        self._on_change(old, mode)
      except Exception:
        pass
    return True

  def step(self, delta: int) -> bool:
    self.refresh()
    target = next_mode(self.mode, delta)
    return target != self.mode and self.set(target)

  def cycle(self) -> bool:
    if self._defer_write:
      self.refused = ""
      try:
        allowed = bool(self._offroad())
      except Exception:
        allowed = False
      if not allowed:
        return False
      self.mode = cycle_mode(self.mode)
      return True
    self.refresh()
    return self.set(cycle_mode(self.mode))

  def commit(self) -> bool:
    """When defer_write is enabled, write the buffered mode to JetlinkLink if it differs from the committed value."""
    if not self._defer_write:
      return False
    target = self.mode
    if target == self._committed:
      return False
    self.mode = self._committed
    return self.set(target)


def warp_on(params) -> bool:
  """The early warp switch: on unless turned off (unset counts as on, the key's default; manager writes it at start)."""
  try:
    return params.get(WARP_KEY) is not False
  except Exception:
    return True


def status_line(params) -> str:
  """Jetlink's own words for what it is doing, '' with the link off, at most one lookup a second. A comma-side download
  that was cancelled shows as 'download: <why>'."""
  if not is_on(params):
    return ""
  st = snapshot()
  held = download_held()
  if held:
    return f"download: {held}"
  if st is None:
    return ""
  try:
    if not st.shown:
      return ""
    progress = st.progress or {}
    if progress.get("code") == "index_missing":
      return "Connect to Wi-Fi once to fetch model list"
    msg = progress.get("msg") or ""
    return f"{st.phase}: {msg}" if msg else str(st.phase)
  except Exception:
    return ""


def _read_download():
  from openpilot.common.params import Params
  from openpilot.jetlink_download import parse_state
  try:
    return parse_state(Params().get("JetlinkDownload"))
  except Exception:
    return None


def snapshot():
  """Jetlink's status, asked at most once a second and shared by every reader in this process; None if it cannot say.
  The comma-side download's state (JetlinkDownload) is read in the same tick, never more often."""
  global _status
  now = time.monotonic()
  if now - _status[0] < STATUS_TTL_S:
    return _status[1]
  try:
    st = jetlink_adapter.hooks().status()
  except Exception:
    st = None
  _status = (now, st, _read_download())
  return st


def download() -> dict | None:
  """The comma-side download's last state from the shared once-a-second read, or None."""
  snapshot()
  return _status[2]


def download_held() -> str:
  """Why a comma-side download is held or cancelled ('' when none is)."""
  from openpilot.jetlink_download import HELD
  dl = download()
  if dl and dl.get("state") in HELD:
    return str(dl.get("msg") or dl.get("state"))
  return ""


def model_value(st=None) -> str:
  """'<name>, <state>' for the read-only Big model row. Callers draw it only while the Jetlink row is not Off, so with the
  link off nothing is asked. The name is the big model that drives (or will): the pick once built, else the one standing in
  for it, else the pick, else Jetlink's default. A held or running comma-side download shows as the state."""
  st = snapshot() if st is None else st
  dl = download()
  if st is None:
    return f"{NO_MODEL}, unavailable"
  try:
    name = short_name(st.active_model or st.model or st.default_model or NO_MODEL)
    state = str(st.phase)
  except Exception:
    return f"{NO_MODEL}, unavailable"
  if dl and dl.get("state") == "downloading":
    state = str(dl.get("msg") or "downloading")
  elif dl and dl.get("state") in _held():
    state = str(dl.get("state"))
  return f"{name}, {state}"


def _held():
  from openpilot.jetlink_download import HELD
  return HELD


def model_line(st=None) -> str:
  """The whole line, 'Big model: <name>, <state>'."""
  return f"{MODEL_TITLE}: {model_value(st)}"


def onroad_note(started: bool, row: ModeRow | None = None) -> Note | None:
  """The note under the Jetlink row while the car is on, None with the car off. A refused tap adds why (row.refused)."""
  if not started:
    return None
  if row is not None and row.refused:
    return Note(row.refused, f"{ENGAGED_DETAIL}\n\n{ONROAD_DETAIL}")
  return Note(ONROAD_SHORT, ONROAD_DETAIL)


def description(params) -> str:
  line = status_line(params)
  return f"{HELP}\n\nStatus: {line}" if line else HELP
