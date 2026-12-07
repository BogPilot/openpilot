"""BogPilot's rules for Jetlink's comma-side big-model download (the fallback when the attached computer is offline).

Jetlink (jetlink/openpilot/provision.py) downloads the picked big model on the comma only when the computer has no copy and
cannot fetch it itself, then hands it over USB. The transfer resumes from its .part file (jetlink/registry/lfs.py), and the
manager's daemon stops a provisioning run at the onroad transition. BogPilot adds, without changing the vendored package:

- car off only: refused while the car is on, and stopped as soon as it turns on;
- Wi-Fi preferred: held while the connection is metered (cellular), unless JetlinkDownloadCellular is on;
- free space: refused (or stopped) unless at least MIN_FREE_BYTES stays free after the rest of the download;
- cancellable: JetlinkDownloadPaused stops a running download and holds new ones until it is cleared (Resume). The .part
  stays, so Resume carries on where it stopped;
- a visible state: JetlinkDownload (JSON {state, msg, name, size, got, at}) for the status line and the picker page.

install() wraps jetlink.openpilot.models.Models.fetch_shipped_model once per process; jetlink_adapter.adapter() calls it
only in the provisioning run, which the daemon starts only with the link on, so with the link off it costs nothing.
"""
from __future__ import annotations

import json
import os
import time

MIN_FREE_BYTES = 6 * 1024 ** 3
STATE_KEY = "JetlinkDownload"
PAUSED_KEY = "JetlinkDownloadPaused"
CELLULAR_KEY = "JetlinkDownloadCellular"
CHECK_EVERY_S = 1.0

# states, as the UI shows them
DOWNLOADING = "downloading"
DONE = "done"
WAIT_WIFI = "waiting for Wi-Fi"
LOW_SPACE = "not enough free space"
PAUSED = "cancelled"
CAR_ON = "car on"
FAILED = "failed"
HELD = (WAIT_WIFI, LOW_SPACE, PAUSED, CAR_ON)


class DownloadHeld(Exception):
  """A download BogPilot's rules do not allow now. The provisioning run logs it and the daemon tries again later."""


def _truthy(value) -> bool:
  if isinstance(value, (bytes, bytearray)):
    value = value.decode("utf-8", "replace")
  if isinstance(value, str):
    return value.strip() not in ("", "0", "false", "False")
  return bool(value)


def free_bytes(path) -> int:
  st = os.statvfs(path)
  return st.f_bavail * st.f_frsize


def part_bytes(dest) -> int:
  try:
    return os.path.getsize(str(dest) + ".part")
  except OSError:
    return 0


def check(get, size: int, dest, free=free_bytes) -> tuple[str | None, str]:
  """(None, '') when a download may run now, else (state, why). `get(key)` reads a param (None when unset)."""
  offroad = get("IsOffroad")
  if offroad is not None and not _truthy(offroad):
    return CAR_ON, "the car is on; the download waits for the car to be off"
  if _truthy(get(PAUSED_KEY)):
    return PAUSED, "cancelled; tap Resume to carry on"
  if _truthy(get("NetworkMetered")) and not _truthy(get(CELLULAR_KEY)):
    return WAIT_WIFI, "waiting for Wi-Fi (cellular downloads are off)"
  folder = os.path.dirname(str(dest)) or "."
  try:
    os.makedirs(folder, exist_ok=True)
    left = max(int(size or 0) - part_bytes(dest), 0)
    room = free(folder)
  except OSError as e:
    return LOW_SPACE, f"cannot check free space ({e.strerror or e})"
  if room - left < MIN_FREE_BYTES:
    need_gb = (left + MIN_FREE_BYTES - room) / 1024 ** 3
    return LOW_SPACE, f"not enough free space: free {need_gb:.1f} GB more (6 GB must stay free)"
  return None, ""


def write_state(put, state: str, msg: str, name: str = "", size: int = 0, got: int = 0) -> None:
  try:
    put(STATE_KEY, {"state": state, "msg": msg, "name": name, "size": int(size or 0), "got": int(got or 0), "at": time.time()})
  except Exception:
    pass


def parse_state(raw) -> dict | None:
  if isinstance(raw, (bytes, bytearray)):
    raw = raw.decode("utf-8", "replace")
  if isinstance(raw, str):
    try:
      raw = json.loads(raw) if raw.strip() else None
    except ValueError:
      return None
  return raw if isinstance(raw, dict) and isinstance(raw.get("state"), str) else None


def guard(fetch):
  """Wrap Models.fetch_shipped_model with the rules above."""
  def guarded(self, progress=None, should_stop=None, retrying=None):
    model = self.selected_model()
    if model is None or not model.get("oid") or self.has_file(model):
      return fetch(self, progress=progress, should_stop=should_stop, retrying=retrying)
    op = self.op
    dest = self.model_path(model)
    size, name = int(model.get("size") or 0), str(model.get("name") or "")
    state, why = check(op.get, size, dest)
    if state is not None:
      write_state(op.put, state, why, name, size, part_bytes(dest))
      raise DownloadHeld(why)
    seen: list = [-1e9, None]

    def stop():
      if should_stop is not None and should_stop():
        return True
      now = time.monotonic()
      if now - seen[0] >= CHECK_EVERY_S:
        seen[0] = now
        seen[1] = check(op.get, size, dest)[0]
      return seen[1] is not None

    last = [-(1 << 30)]

    def told(frac):
      if progress is not None:
        progress(frac)
      got = int(frac * size)
      if got - last[0] >= 8 << 20 or frac >= 1.0:
        last[0] = got
        write_state(op.put, DOWNLOADING, f"downloading {got >> 20} of {size >> 20} MB", name, size, got)

    have = part_bytes(dest)
    write_state(op.put, DOWNLOADING, f"downloading {have >> 20} of {size >> 20} MB", name, size, have)
    try:
      path = fetch(self, progress=told, should_stop=stop, retrying=retrying)
    except Exception:
      held, why = check(op.get, size, dest)
      if held is not None:
        write_state(op.put, held, why, name, size, part_bytes(dest))
      else:
        write_state(op.put, FAILED, "download failed; it carries on from where it got to next time", name, size, part_bytes(dest))
      raise
    write_state(op.put, DONE, "downloaded; handing it to the computer", name, size, size)
    return path
  guarded.__bogpilot_guard__ = True  # type: ignore[attr-defined]
  return guarded


def install() -> bool:
  """Wrap Jetlink's comma-side download once in this process. False when jetlink is missing."""
  try:
    from jetlink.openpilot.models import Models
  except Exception:
    return False
  fetch = Models.fetch_shipped_model
  if not getattr(fetch, "__bogpilot_guard__", False):
    Models.fetch_shipped_model = guard(fetch)
  return True
