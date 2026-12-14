"""BogPilot 88 mph flame tire tracks — trigger logic (no UI deps).

Port of bogpilot/ui/qt/onroad/bsm_flame_tracks.h FlameTrigger / constants.
Paint lives in flame_tracks.py. Kept separate so host-side unit tests do not need pyray.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

MPH_TO_MS = 0.44704
TRIGGER_SPEED_MS = 88.0 * MPH_TO_MS  # 39.3392 m/s; 88 mph or faster fires, as in the film
# A radar speed that is 88 mph but reads a hair under after float32 conversion (for example 87.99 mph) still counts.
TRIGGER_TOLERANCE_MS = 0.02 * MPH_TO_MS  # 0.02 mph
DURATION_MS = 3000
# After the red fill turns off, a lead may reach 88 mph up to this long later. The window depends on the car speed read at
# that moment (flame_window_ms): a car at or just over 88 mph closes slowly on a car near 88 mph, so it takes longer to
# travel from where the blind spot sensor lets go to where the front radar first sees it.
BSM_FLAME_WINDOW_MS = 2222  # shortest window; also used when the car speed is unknown
BSM_FLAME_WINDOW_MAX_MS = 5000  # longest window
BSM_FLAME_UNSEEN_FT = 65.0  # distance a passing car covers between the fill turning off and the radar first seeing it
# (43 to 60 ft in the five logged passes), plus margin
FT_TO_M = 0.3048
# Flame tongue height. 1.0 = original tall; 0.55 = classic low tongues (fc276dd43 / 047561a56).
FLAME_HEIGHT_SCALE = 0.55
TOGGLE_KEY = "BSMFlameTracks"
TOGGLE_DEFAULT = True  # missing/unknown file = on; must match file_toggles + offroad toggle


def flame_window_ms(ego_v: float | None) -> float:
  """Arm window after the red fill turns off, in ms: BSM_FLAME_UNSEEN_FT divided by the slowest closing speed a car
  at 88 mph can have on this car (88 mph or more own speed: the longest window), limited to BSM_FLAME_WINDOW_MS .. BSM_FLAME_WINDOW_MAX_MS.
  ego_v: own speed in m/s at the moment the fill turns off. Unknown or not finite -> the shortest window."""
  if ego_v is None or not math.isfinite(ego_v):
    return float(BSM_FLAME_WINDOW_MS)
  closing = TRIGGER_SPEED_MS - max(0.0, ego_v)
  if closing <= 0.0:
    return float(BSM_FLAME_WINDOW_MAX_MS)
  window = BSM_FLAME_UNSEEN_FT * FT_TO_M / closing * 1000.0
  return float(min(BSM_FLAME_WINDOW_MAX_MS, max(BSM_FLAME_WINDOW_MS, window)))


@dataclass
class FlameSideInput:
  red_fill_shown: bool = False
  lead_status: bool = False
  lead_v: float = 0.0


@dataclass
class _Side:
  red_was: bool = False
  arm_until_ms: float = -1
  start_ms: float = -1


@dataclass
class FlameTrigger:
  """Edge-triggered: one burn per red-fill off edge. Index 0 = left, 1 = right."""

  side: list = field(default_factory=lambda: [_Side(), _Side()])

  def update(self, now_ms: float, enabled: bool, inputs: list[FlameSideInput], ego_v: float | None = None) -> None:
    """ego_v: own speed in m/s this frame; it sets the arm window on a red fill off edge (None = shortest window)."""
    for i in range(2):
      s, inp = self.side[i], inputs[i]
      if not enabled:
        self.side[i] = _Side()
        continue
      if s.red_was and not inp.red_fill_shown:
        s.arm_until_ms = now_ms + flame_window_ms(ego_v)
      if inp.red_fill_shown:
        s.arm_until_ms = -1
      s.red_was = inp.red_fill_shown
      fast = inp.lead_status and inp.lead_v >= TRIGGER_SPEED_MS - TRIGGER_TOLERANCE_MS
      if s.arm_until_ms >= 0 and now_ms <= s.arm_until_ms and fast:
        s.start_ms = now_ms
        s.arm_until_ms = -1
      elif s.arm_until_ms >= 0 and now_ms > s.arm_until_ms:
        s.arm_until_ms = -1
      if s.start_ms >= 0 and now_ms - s.start_ms >= DURATION_MS:
        s.start_ms = -1

  def active(self, i: int) -> bool:
    return self.side[i].start_ms >= 0

  def any_active(self) -> bool:
    return self.active(0) or self.active(1)

  def progress(self, i: int, now_ms: float) -> float:
    if not self.active(i):
      return -1.0
    return min(1.0, max(0.0, (now_ms - self.side[i].start_ms) / DURATION_MS))
