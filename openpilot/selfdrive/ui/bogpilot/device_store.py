"""The UI's cached view of the screen settings Device.update() reads every frame (ui_state.py).

Device.update() reads these settings about four times per frame. A 1 s cache turns those ~80 Params file reads a
second into about four a second (one per key). A change made in this UI's own Settings applies on the next frame: the
Settings writers (ParamStore.put / remove, write_blocking, DurableStore; the comma 3X list and the comma 4 cards share
the same 3X rows and writers) call bogpilot_store.notify_changed(key), which drops that key's cached value and reads it
fresh every frame for BP_DEVICE_FRESH_S, so a quick run of changes tracks at once and a queued Params write that lands
a moment later is still seen. Then it is the 1 s cache again. A change from another process shows within 1 s.
Read only: nothing here writes a setting, and nothing polls.
"""
from __future__ import annotations

import time

from openpilot.common.bogpilot_store import ParamStore, add_change_listener

# The settings phase3_device_controls_runtime reads for Device.update(): masters, brightness, timeout, standby.
BP_DEVICE_KEYS = frozenset({"DeviceManagement", "ScreenManagement", "ScreenBrightness", "ScreenBrightnessOnroad",
                            "ScreenTimeout", "ScreenTimeoutOnroad", "StandbyMode"})
BP_DEVICE_CACHE_TTL = 1.0
BP_DEVICE_FRESH_S = 2.0


class DeviceSettingsStore(ParamStore):
  """1 s cached ParamStore that re-reads a screen setting at once after this process changes it."""

  def __init__(self, params=None):
    super().__init__(params, cache_ttl=BP_DEVICE_CACHE_TTL)
    self._fresh_until: dict[str, float] = {}
    add_change_listener(self.note_changed)

  def note_changed(self, key: str | None) -> None:
    if key is not None and key not in BP_DEVICE_KEYS:
      return
    until = time.monotonic() + BP_DEVICE_FRESH_S
    for k in (BP_DEVICE_KEYS if key is None else (key,)):
      self._cache.pop(k, None)
      self._fresh_until[k] = until

  def _raw(self, key: str) -> str | None:
    if self._fresh_until:
      until = self._fresh_until.get(key)
      if until is not None:
        if time.monotonic() < until:
          self._cache.pop(key, None)
        else:
          del self._fresh_until[key]
    return super()._raw(key)


_store: DeviceSettingsStore | None = None


def bp_device_store() -> DeviceSettingsStore:
  global _store
  if _store is None:
    _store = DeviceSettingsStore()
  return _store
