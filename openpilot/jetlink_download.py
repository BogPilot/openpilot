"""BogPilot's Cancel / Resume and download status for Jetlink's comma-side big-model download (the fallback when the attached
computer is offline).

Jetlink (jetlink/openpilot/provision.py and, since 0.11.0, jetlink/openpilot/fetch.py) downloads the picked big model on the
comma when the computer has no copy and cannot fetch it itself, then hands it over USB. Jetlink's own rules apply unchanged:
parked or driving, Wi-Fi or cellular, pieces over several connections that resume after a drop, and its own free-space check.
BogPilot adds, without changing the vendored package:

- cancellable: JetlinkDownloadPaused stops a running download and holds new ones until it is cleared (Resume). The partial
  download stays, so Resume carries on where it stopped. In the fetch run the held run waits for Resume itself;
- a visible state: JetlinkDownload (JSON {state, msg, name, size, got, at}) for the status line and the picker page.

install() wraps jetlink.openpilot.models.Models.fetch_shipped_model once per process; jetlink_adapter.adapter() calls it
only in the provisioning run and the fetch run, which the daemon starts only with the link on, so with the link off it
costs nothing.
"""
from __future__ import annotations

import json
import os
import time

STATE_KEY = "JetlinkDownload"
PAUSED_KEY = "JetlinkDownloadPaused"
CHECK_EVERY_S = 1.0

# states, as the UI shows them
DOWNLOADING = "downloading"
DONE = "done"
PAUSED = "cancelled"
FAILED = "failed"
HELD = (PAUSED,)


class DownloadHeld(Exception):
  """A download the user cancelled (until Resume). The provisioning run logs it and the daemon tries again later."""


_FETCH_RUN = False  # install(fetch_run=True): this process is Jetlink's fetch run


def _truthy(value) -> bool:
  if isinstance(value, (bytes, bytearray)):
    value = value.decode("utf-8", "replace")
  if isinstance(value, str):
    return value.strip() not in ("", "0", "false", "False")
  return bool(value)


def part_bytes(dest) -> int:
  try:
    return os.path.getsize(str(dest) + ".part")
  except OSError:
    return 0


def check(get) -> tuple[str | None, str]:
  """(None, '') when a download may run now, else (state, why). 'get(key)' reads a param (None when unset)."""
  if _truthy(get(PAUSED_KEY)):
    return PAUSED, "cancelled; tap Resume to carry on"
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
  """Wrap Models.fetch_shipped_model with Cancel / Resume and the download state."""
  def guarded(self, progress=None, should_stop=None, retrying=None, **kw):
    # kw: Jetlink 0.11.0's transfer=, block= and delays=, passed through as they came
    model = self.selected_model()
    if model is None or not model.get("oid") or self.has_file(model):
      return fetch(self, progress=progress, should_stop=should_stop, retrying=retrying, **kw)
    op = self.op
    dest = self.model_path(model)
    size, name = int(model.get("size") or 0), str(model.get("name") or "")
    block = kw.get("block")
    seen: list = [-1e9, None]

    def paused() -> bool:
      now = time.monotonic()
      if now - seen[0] >= CHECK_EVERY_S:
        seen[0] = now
        seen[1] = check(op.get)[0] is not None
      return bool(seen[1])

    state, why = check(op.get)
    if state is not None:
      write_state(op.put, state, why, name, size, part_bytes(dest))
      if not _FETCH_RUN:
        raise DownloadHeld(why)
      # the fetch run waits here for Resume, so Resume needs no restart; Jetlink's own stop or network block ends the wait
      from jetlink.openpilot.fetch import stop_error
      while check(op.get)[0] is not None:
        reason = block() if block is not None else None
        if reason is not None:
          raise stop_error(reason)
        time.sleep(CHECK_EVERY_S)

    if _FETCH_RUN:
      # a cancel mid-download is a stop; the daemon starts the run again, which waits above until Resume
      kw = {**kw, "block": (lambda: "stopped" if paused() else (block() if block is not None else None))}
      stopper = should_stop
    else:
      def stopper():
        return (should_stop is not None and should_stop()) or paused()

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
      path = fetch(self, progress=told, should_stop=stopper, retrying=retrying, **kw)
    except Exception:
      held, why = check(op.get)
      if held is not None:
        write_state(op.put, held, why, name, size, part_bytes(dest))
      else:
        write_state(op.put, FAILED, "download failed; it carries on from where it got to next time", name, size, part_bytes(dest))
      raise
    write_state(op.put, DONE, "downloaded; handing it to the computer", name, size, size)
    return path
  guarded.__bogpilot_guard__ = True  # type: ignore[attr-defined]
  return guarded


def install(fetch_run: bool = False) -> bool:
  """Wrap Jetlink's comma-side download once in this process. False when jetlink is missing. fetch_run: this process is
  Jetlink's fetch run (a cancel waits for Resume inside the run)."""
  global _FETCH_RUN
  _FETCH_RUN = bool(fetch_run)
  try:
    from jetlink.openpilot.models import Models
  except Exception:
    return False
  fetch = Models.fetch_shipped_model
  if not getattr(fetch, "__bogpilot_guard__", False):
    Models.fetch_shipped_model = guard(fetch)
  return True

