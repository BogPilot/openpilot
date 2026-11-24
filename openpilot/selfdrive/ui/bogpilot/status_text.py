"""Short status lines for the System Settings panels (Device Controls, Utilities, Data).

The Status row shows a plain outcome only. The exception behind a failure goes to the log, never to the screen.
"""
from __future__ import annotations

SAVED = "Saved"
AVAILABLE_WHEN_PARKED = "Available when parked"
NOT_SUPPORTED = "Not supported on this device"
SAVE_FAILED = "Couldn't save, try again"
ACTION_FAILED = "Couldn't finish, try again"
PARTIAL_FAILED = "Couldn't finish, some changes may already be made"
CANCELLED = "Cancelled"
BUSY = "Busy, try again in a moment"
RECORDER_START_FAILED = "Couldn't start recording, try again"


class NotAllowedHere(PermissionError):
  """A panel guard refusal: the device is unsupported, or the row is offroad only and the car is on.

  Kept a PermissionError so existing callers and tests still match it; it carries no OS errno, unlike a
  filesystem EACCES / EPERM, so the Status row can tell the two apart.
  """


def not_allowed(capable) -> str:
  """Why a row cannot change right now: unsupported hardware, else the car is on."""
  try:
    ok = bool(capable())
  except Exception:
    ok = False
  return AVAILABLE_WHEN_PARKED if ok else NOT_SUPPORTED


def failure(exc: BaseException, capable, failed: str = SAVE_FAILED, where: str = "settings") -> str:
  """Status line for an exception: a guard refusal reads as not_allowed(), anything else as `failed`."""
  _log(exc, where)
  if isinstance(exc, NotAllowedHere):
    return not_allowed(capable)
  return failed


def status_value(status: str, translate=lambda s: s) -> str:
  """Status row value: empty until something has changed."""
  return translate(status) if status else ""


def _log(exc: BaseException, where: str) -> None:
  try:
    from openpilot.common.swaglog import cloudlog
    cloudlog.warning(f"{where}: {type(exc).__name__}: {exc}")
  except Exception:
    pass
