"""Elapsed modelV2 frame clock for longitudinal timing."""
from __future__ import annotations

import numpy as np

DT_MIN, DT_MAX = 0.01, 0.2


class ModelClock:
  """Elapsed seconds between consecutive modelV2 frames (monotonic), bounded; fallback when the time is unknown."""

  def __init__(self, fallback: float):
    self.fallback = fallback
    self.last = None

  def step(self, sm) -> float:
    try:
      mono = int(sm.logMonoTime["modelV2"])
    except (AttributeError, KeyError, TypeError, ValueError):
      return self.fallback
    dt = self.fallback if self.last is None or mono <= self.last else (mono - self.last) * 1e-9
    self.last = mono
    return float(np.clip(dt, DT_MIN, DT_MAX))
