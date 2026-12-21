"""AP1 option reads and volume defaults; experimental AOL is not in this release."""
from pathlib import Path

AP1 = "TESLA_AP1_MODELS"
AP1_X = "TESLA_AP1_MODELX"
AP2 = "TESLA_AP2_MODELS"
AP2_X = "TESLA_AP2_MODELX"
# The AP1 alert-volume defaults apply to the AP1 Model S and the AP1 Model X, and to the AP2 / AP2.5 Model S and Model X
# (alerts only, no driving effect).
AP1_VOLUME_PLATFORMS = frozenset({AP1, AP1_X, AP2, AP2_X})


def read_option(params, key, default=""):
  try:
    value = params.get(key)
  except Exception:
    value = None
  if value is None:
    try:
      value = (Path("/data/params_bogpilot") / key).read_text().strip()
    except OSError:
      return default
  if isinstance(value, bytes):
    value = value.decode("utf-8", "replace")
  return str(value).strip().lower()


def apply_ap1_volume_defaults(CP, params, store=None, profile=None):
  """Use the audible AP1 alert-volume profile, only for settings never stored.

  Existing user choices belong to the settings/migration code (shipping defaults).
  No legacy mute profile is copied into vehicle/runtime code.
  """
  if str(CP.carFingerprint) not in AP1_VOLUME_PLATFORMS:
    return []
  if profile is None:
    from openpilot.common.bogpilot_alert_volumes import AP1_VOLUME_PROFILE
    profile = AP1_VOLUME_PROFILE
  if store is None:
    from openpilot.common.bogpilot_store import ParamStore
    store = ParamStore(params)
  changed = []
  for key, value in profile.items():
    if store.raw(key) is None:
      store.put(key, value)
      changed.append(key)
  return changed
