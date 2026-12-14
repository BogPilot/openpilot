"""Manual "Clear saved comma account" for the Device page (comma 3X and comma 4).

A used device keeps what the comma servers last told it about its account: the pairing email and sign-in provider, the
prime (subscription) type, cached comma connect data and the session token. BogPilot builds without the cloud processes
never refresh or use them, so a stranger's details can sit on the Device page. This lets the driver remove them.

Nothing here runs by itself. The Device page asks has_saved_account() when it is shown, and clear_saved_account() runs
only after the driver confirms the dialog. It is a no-op on a build that has the cloud daemon or the uploader.

Never touched: DongleId, HardwareSerial, the other device ids, the device keys under /persist, GithubSshKeys, and every
setting. Values are never logged or returned, only key names and exception types.
"""
from __future__ import annotations

import importlib.util

# Shown on the Device page when any of these is set. A stored PrimeType of -1 means "not paired" and does not count.
ACCOUNT_TEXT_KEYS: tuple[str, ...] = ("PairingEmail", "PairingProvider")
PRIME_KEY = "PrimeType"

# Removed on confirm (the normal params way: Params.remove, one key at a time).
ACCOUNT_KEYS: tuple[str, ...] = (
  "PairingEmail",              # account email
  "PairingProvider",           # sign-in provider
  "PrimeType",                 # subscription type
  "ApiCache_Device",           # cached device record from the comma API
  "ApiCache_FirehoseStats",    # cached comma connect stats
  "ApiCache_DriveStats",       # cached comma connect drive stats
  "ApiCache_NavDestinations",  # cached comma connect navigation destinations
  "AccessToken",               # account session token
)
NEVER_CLEARED = frozenset({"DongleId", "HardwareSerial", "KonikDongleId", "StockDongleId", "BogPilotDongleId",
                           "GithubSshKeys", "GithubUsername"})

# Module names only; nothing here imports them.
_CLOUD_MODULES = ("openpilot.system.athena.athenad", "openpilot.system.loggerd.uploader")


def is_cloud_free() -> bool:
  """True when this build has neither the cloud daemon nor the uploader."""
  for name in _CLOUD_MODULES:
    try:
      if importlib.util.find_spec(name) is not None:
        return False
    except (ImportError, ValueError):
      continue
  return True


def _get(params, key: str):
  try:
    return params.get(key)
  except Exception:
    return None


def _is_set(value) -> bool:
  if value is None:
    return False
  if isinstance(value, (bytes, bytearray, str)):
    return len(value) > 0
  return True


def has_saved_account(params) -> bool:
  """True when PairingEmail, PairingProvider or PrimeType is set. Reads three params; call it when the page is shown."""
  if any(_is_set(_get(params, key)) for key in ACCOUNT_TEXT_KEYS):
    return True
  prime = _get(params, PRIME_KEY)
  if isinstance(prime, (bytes, bytearray)):
    prime = prime.decode("utf-8", "replace").strip()
  if prime is None or prime == "":
    return False
  try:
    return int(prime) > -1
  except (TypeError, ValueError):
    return True   # set to something unreadable: show the row so it can be cleared


def row_visible(params, cloud_free: bool | None = None) -> bool:
  """The Device page row: only on a cloud-free build, only when account info exists."""
  return (is_cloud_free() if cloud_free is None else cloud_free) and has_saved_account(params)


def clear_saved_account(params, cloud_free: bool | None = None) -> dict:
  """Remove ACCOUNT_KEYS. Returns {"status": "cleared" | "cloud-build" | "error", "cleared": [...], "errors": [...]}.

  Never raises. A key the params library does not know is skipped.
  """
  result: dict = {"status": "cleared", "cleared": [], "errors": []}
  if not (is_cloud_free() if cloud_free is None else cloud_free):
    result["status"] = "cloud-build"
    return result
  for key in ACCOUNT_KEYS:
    try:
      params.check_key(key)
    except Exception:
      continue
    try:
      if _get(params, key) is not None:
        params.remove(key)
        result["cleared"].append(key)
    except Exception as exc:
      result["errors"].append(f"{key}: {type(exc).__name__}")
  if result["errors"]:
    result["status"] = "error"
  return result
