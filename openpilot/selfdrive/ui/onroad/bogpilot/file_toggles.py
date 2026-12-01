"""Small file-backed onroad contract; no unregistered Params lookups.

These keys belong to /data/params_bogpilot, as on the existing BogPilot UI.
Missing settings preserve shipping defaults; explicit user OFF values survive.
BlindSpotPath is a registered BogPilot setting when the params stream is present.
"""
from pathlib import Path
import time

DEFAULTS = {"RedesignUI": True, "BSMFlameTracks": True, "ShowAccelGraph": False,
            "LowerSpeedLimitsBox": False, "BlindSpotPath": True}


_REGISTERED: dict = {}   # key -> the Params object to read it from, or None when the key is not registered


def registered_value(key):
  # Only BlindSpotPath is a typed setting. Legacy redesign/flame/swap keys are
  # file-backed and must not consult a second, potentially divergent store.
  if key != "BlindSpotPath":
    return None
  # The key registry is fixed for the life of the process: check it once, not with a new Params and a full key list
  # every refresh.
  if key not in _REGISTERED:
    from openpilot.common.params import Params
    params = Params()
    _REGISTERED[key] = params if key.encode() in params.all_keys() else None
  params = _REGISTERED[key]
  return None if params is None else params.get(key)


class FileToggles:
  def __init__(self, path="/data/params_bogpilot", clock=time.monotonic, read_param=registered_value):
    self.path = Path(path)
    self.clock = clock
    self.read_param = read_param
    self._next = -1.0
    self._values = DEFAULTS.copy()

  def get(self, key):
    now = self.clock()
    if now >= self._next:
      self._next = now + 2.0
      for name, default in DEFAULTS.items():
        try:
          raw = (self.path / name).read_text().strip().lower()
        except (OSError, UnicodeError):
          raw = ""
        typed = self.read_param(name)
        if typed is not None:
          raw = str(typed).strip().lower()
        self._values[name] = raw in ("1", "true", "yes", "on") if raw else default
    return self._values[key]


toggles = FileToggles()
