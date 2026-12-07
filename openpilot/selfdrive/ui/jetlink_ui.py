"""Jetlink's row in the Developer panel, shared by the comma 3X and the comma 4 panels so both show the same rule and words.

The row switches the JetlinkLink setting between off (0) and a computer on the USB-C port (1). The iPhone cable mode (2) and the
Wi-Fi test mode (3) are set over SSH and read as on here. Nothing is polled while the link is off: the status text asks Jetlink
only while the link is on and the row is being drawn, at most once a second.
"""
import time

from openpilot import jetlink_adapter

TITLE = "Jetlink"
HELP = ("Runs openpilot's large driving model on a computer plugged into the USB-C port: a Jetson, an Apple silicon Mac, a Linux PC with an "
        "NVIDIA GPU, or a phone. Experimental. If the link drops or lags while engaged, the device says TAKE CONTROL and keeps driving on "
        "the small model. Power the device from the car, never from the computer. Set up and turn on with the car off. The USB port is "
        "used by Jetlink while this is on, so ADB over USB is unavailable.")
STATUS_TTL_S = 1.0

_status = (-1e9, "")


def is_on(params) -> bool:
  try:
    return int(params.get("JetlinkLink") or 0) != 0
  except Exception:
    return False


def set_on(params, on: bool) -> None:
  params.put("JetlinkLink", 1 if on else 0)


def phase(params) -> str:
  """One short word for the comma 4 row: off, or what Jetlink says it is doing."""
  if not is_on(params):
    return "off"
  line = status_line(params)
  return line.split(":", 1)[0] if line else "on"


def status_line(params) -> str:
  """Jetlink's own words for what it is doing, '' with the link off, at most one lookup a second."""
  global _status
  if not is_on(params):
    return ""
  now = time.monotonic()
  if now - _status[0] < STATUS_TTL_S:
    return _status[1]
  text = ""
  try:
    st = jetlink_adapter.hooks().status()
    if st is not None and st.shown:
      msg = (st.progress or {}).get("msg") or ""
      text = f"{st.phase}: {msg}" if msg else str(st.phase)
  except Exception:
    text = ""
  _status = (now, text)
  return text


def description(params) -> str:
  line = status_line(params)
  return f"{HELP}\n\nStatus: {line}" if line else HELP
