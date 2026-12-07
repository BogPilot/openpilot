"""Jetlink's row in the Developer panel, shared by the comma 3X and the comma 4 panels so both show the same rule and words.

The row switches the JetlinkLink setting between off (0) and a computer on the USB-C port (1). The iPhone cable mode (2) and the
Wi-Fi test mode (3) are set over SSH and read as on here. Nothing is polled while the link is off: the status text asks Jetlink
only while the link is on and the row is being drawn, at most once a second.

The read-only "Big model" row under it (both panels) shows the big model Jetlink will run and its state, from the same
once-a-second status read (one hooks().status() call shared by the status text and the row, never more often).
"""
import re
import time

from openpilot import jetlink_adapter

TITLE = "Jetlink"
HELP = ("Runs openpilot's large driving model on a computer plugged into the USB-C port: a Jetson, an Apple silicon Mac, a Linux PC with an "
        "NVIDIA GPU, or a phone. Experimental. If the link drops or lags while engaged, the device says TAKE CONTROL and keeps driving on "
        "the small model. Power the device from the car, never from the computer. Set up and turn on with the car off. The USB port is "
        "used by Jetlink while this is on, so ADB over USB is unavailable.")
STATUS_TTL_S = 1.0
MODEL_TITLE = "Big model"
NO_MODEL = "none"
WARP_KEY = "JetlinkEarlyWarp"
WARP_TITLE = "Jetlink early warp"
WARP_HELP = ("Starts preparing each camera frame for the big model before the frame is complete, which shortens the delay on the "
             "link. Only while Jetlink is on and the big model drives; it costs a little CPU and GPU time on the device. On by "
             "default on this test branch. A change applies the next time Jetlink connects; set it with the car off.")

_status = (-1e9, None, None)
_DATE = re.compile(r"\s*\([A-Z][a-z]+ \d{1,2}, \d{4}\)\s*$")


def short_name(name) -> str:
  """A model's name without the index's trailing build date ("Name (November 18, 2026)" is "Name")."""
  name = str(name or "")
  return _DATE.sub("", name) or name


def is_on(params) -> bool:
  try:
    return int(params.get("JetlinkLink") or 0) != 0
  except Exception:
    return False


def warp_on(params) -> bool:
  """The early warp switch: on unless turned off (unset counts as on, the key's default; manager writes it at start)."""
  try:
    return params.get(WARP_KEY) is not False
  except Exception:
    return True


def set_on(params, on: bool) -> None:
  params.put("JetlinkLink", 1 if on else 0)


def phase(params) -> str:
  """One short word for the comma 4 row: off, or what Jetlink says it is doing."""
  if not is_on(params):
    return "off"
  line = status_line(params)
  return line.split(":", 1)[0] if line else "on"


def status_line(params) -> str:
  """Jetlink's own words for what it is doing, '' with the link off, at most one lookup a second. A comma-side download
  that BogPilot's rules hold (car on, no Wi-Fi, low space, cancelled) shows as 'download: <why>'."""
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
    msg = (st.progress or {}).get("msg") or ""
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
  """'<name>, <state>' for the read-only Big model row. Callers draw it only while the Jetlink switch shows on, so with the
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


def description(params) -> str:
  line = status_line(params)
  return f"{HELP}\n\nStatus: {line}" if line else HELP
