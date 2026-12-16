"""Speed Limit Controller is opt-in with automatic speed (common/bogpilot_autospeed.py).

Fresh installs: SpeedLimitController's registered default is "0" (params_keys_bogpilot.h, bogpilot_params.py), so the
default loop writes it off.

Upgrades: before this change the registered default was "1" and manager_init wrote it to every device, so a saved "1"
does not tell whether the driver chose it. The only clean sign of a choice is the Speed Limit Controller panel's adoption
marker (Phase3SpeedLimitEnabled, written only by phase3_speed_control.configure() when the driver changes a Speed Limit
Controller row). So, once per device (marker file SlcOptIn1 in the BogPilot params folder):
- marker present: the saved SpeedLimitController value is kept, on or off;
- no marker and saved on: SpeedLimitController is set off;
- nothing saved, or saved off: nothing is written (the registered default, off, applies).
A driver who switched it on only through another menu (without the panel) gets it off and can switch it on again.
"""
from __future__ import annotations

from pathlib import Path

SLC_KEY = "SpeedLimitController"
SLC_ACK = "Phase3SpeedLimitEnabled"   # same marker as selfdrive/controls/lib/phase3_speed_control.py SLC_ACK
MARKER_NAME = "SlcOptIn1"


def apply_slc_opt_in_once(params, bogpilot_dir: Path, store=None) -> str:
  """Returns "done" (already applied), "unchanged" (not saved on), "kept" (panel marker present) or "off" (set off).
  Raises on write errors."""
  directory = Path(bogpilot_dir)
  marker = directory / MARKER_NAME
  if marker.exists():
    return "done"
  if not _saved_on(params):
    status = "unchanged"
  else:
    status = None
  if status is None and store is None:
    from openpilot.common.bogpilot_store import ParamStore
    store = ParamStore(params)
  if status is None:
    try:
      chosen = bool(store.get_bool(SLC_ACK, False))
    except Exception:
      chosen = False
    if chosen:
      status = "kept"
    else:
      params.put_bool(SLC_KEY, False, block=True)
      status = "off"
  directory.mkdir(parents=True, exist_ok=True)
  marker.write_text("1")
  return status


def _saved_on(params) -> bool:
  """The saved SpeedLimitController value is on (False when nothing is saved or it can't be read)."""
  try:
    raw = params.get(SLC_KEY)
  except Exception:
    return False
  if raw is None:
    return False
  if isinstance(raw, bytes):
    raw = raw.decode(errors="ignore")
  return str(raw).strip().lower() in ("1", "true")
