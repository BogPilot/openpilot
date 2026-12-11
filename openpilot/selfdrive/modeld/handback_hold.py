"""Jetlink big -> small hand-back: hold the last good big-model output while the small model warms up.

On a hand-back Jetlink restarts the small driving model from a zeroed recurrent history (jetlink is vendored and stays
unmodified). The small model's first few frames from that history are not usable: at 78 mph they read about 28 mph and a
slow car 43-49 ft ahead, which radard can tie to a stationary radar return and the planner then brakes hard for. From its
fifth frame the small model is fine.

So modeld keeps running the small model every frame (its history must warm up), but publishes the last big-model output
instead of the small model's until the small output's speed agrees with the car's (within AGREE_MS), at least MIN_FRAMES
and at most MAX_FRAMES. modelV2.big stays False on those frames, so the Jetlink alert, chime, icon and swap settling are
unchanged. No hold: at modeld start (no big output yet), on a small -> big swap, when the last big output is older than
MAX_AGE_S or not finite, when the hand-back was for a bad (not finite) big output, or after the big model failed in modeld.
"""
import math

import numpy as np

MIN_FRAMES = 4         # the zero-history frames were exactly 4 at every hand-back and at modeld start
MAX_FRAMES = 10        # 0.5 s at 20 Hz
AGREE_MS = 4.5         # m/s (about 10 mph): small model speed vs carState.vEgo
MAX_AGE_S = 0.5        # only hold a big output this recent
BAD_OUTPUT_HINTS = ("not finite",)   # jetlink's BAD_OUTPUT reason text ("jetlink output not finite")


def output_finite(out) -> bool:
  if not isinstance(out, dict) or not out:
    return False
  try:
    return all(bool(np.all(np.isfinite(np.asarray(v, dtype=np.float64)))) for v in out.values())
  except (TypeError, ValueError):
    return False


def output_speed(out) -> float:
  """velocity.x[0] of a parsed model output (plan[0, 0, Plan.VELOCITY][0]); nan when missing."""
  try:
    from openpilot.selfdrive.modeld.constants import Plan
    return float(np.asarray(out['plan'])[0, 0, Plan.VELOCITY][0])
  except Exception:
    return math.nan


def bad_output_handback(model) -> bool:
  """True when the joining model's last retired big model left for a bad (not finite) output. Read only."""
  objs = [model] + [v for v in getattr(model, '__dict__', {}).values() if hasattr(v, '__dict__')]
  for o in objs:
    retired = getattr(o, '_retired', None)
    if isinstance(retired, tuple) and len(retired) == 2 and isinstance(retired[1], str):
      if any(h in retired[1] for h in BAD_OUTPUT_HINTS):
        return True
  return False


class HandbackHold:
  def __init__(self, min_frames=MIN_FRAMES, max_frames=MAX_FRAMES, agree_ms=AGREE_MS, max_age_s=MAX_AGE_S):
    self.min_frames, self.max_frames, self.agree_ms, self.max_age_s = min_frames, max_frames, agree_ms, max_age_s
    self.reset()

  def reset(self):
    """No hold and no big output kept (modeld start, or the big model failed in modeld)."""
    self.last_big = None
    self.last_big_t = -math.inf
    self.prev_big = False
    self.left = 0
    self.held = 0
    self.holding = False

  def update(self, out, big: bool, now: float, v_ego: float, bad_output: bool = False):
    """-> the output to publish this frame (out, or the last big output while holding). big: this frame ran on the big
    model. bad_output: the hand-back (if any) was for a not-finite big output."""
    big = bool(big)
    self.holding = False
    if out is None:
      self.prev_big = big
      return out
    if big:
      self.left = 0
      if output_finite(out):
        self.last_big, self.last_big_t = out, float(now)
      self.prev_big = True
      return out
    if self.prev_big:
      # a true big -> small hand-back in this modeld run
      ok = (self.last_big is not None and not bad_output and (float(now) - self.last_big_t) <= self.max_age_s and
            output_finite(self.last_big))
      self.left, self.held = (self.max_frames, 0) if ok else (0, 0)
    self.prev_big = False
    if self.left <= 0:
      return out
    if self.held >= self.min_frames:
      v = output_speed(out)
      if output_finite(out) and math.isfinite(v) and math.isfinite(v_ego) and abs(v - float(v_ego)) <= self.agree_ms:
        self.left = 0
        return out
    self.left -= 1
    self.held += 1
    self.holding = True
    return self.last_big
