"""BogPilot: Disable Uploads gate for the manager (BogPilot 0.9.7 toggles NoUploads and DisableOnroadUploads).

NoUploads sits under DeviceManagement, each honoured only at its tuning level, read straight from params with the same
rules as nologging.no_logging. DisableOnroadUploads narrows NoUploads to the time the car is on (onroad).
Both default OFF, so the uploader runs as in stock 0.11.2. Like nologging, this does not import bogpilot_settings.
"""
from openpilot.system.manager.nologging import _get_bool


def no_uploads(params, onroad: bool) -> bool:
  """True = the uploader must not run now (process_config.uploads_allowed)."""
  if not (_get_bool(params, "DeviceManagement") and _get_bool(params, "NoUploads")):
    return False
  return bool(onroad) or not _get_bool(params, "DisableOnroadUploads")
