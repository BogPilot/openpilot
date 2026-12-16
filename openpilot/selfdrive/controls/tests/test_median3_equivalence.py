"""The min/max 3-point median in the curve-speed code is bit-identical to the np.median version it replaced."""
import itertools
import unittest

import numpy as np

from openpilot.selfdrive.controls.lib import bogpilot_csc, curve_speed_planner


def _reference(a):
  p = np.concatenate([a[:1], a, a[-1:]])
  return np.median(np.stack([p[:-2], p[1:-1], p[2:]]), axis=0)


def _same_bits(a, b):
  a, b = np.asarray(a), np.asarray(b)
  return a.dtype == b.dtype and a.shape == b.shape and a.tobytes() == b.tobytes()


class TestMedian3Equivalence(unittest.TestCase):
  FUNCS = (("bogpilot_csc", bogpilot_csc._median3), ("curve_speed_planner", curve_speed_planner._median3))
  SPECIAL = [0.0, -0.0, 1.0, -1.0, 2.5, np.inf, -np.inf, np.nan, 1e308, -1e308, 5e-324, -5e-324]

  def check(self, arr):
    ref = _reference(arr)
    for name, fn in self.FUNCS:
      out = fn(arr)
      self.assertTrue(_same_bits(out, ref), f"{name}: {arr.tolist()} -> {out.tolist()} != {ref.tolist()}")

  def test_every_triple_and_signed_zero(self):
    # all length-3 arrays over the special values, so every ordering, tie, NaN and -0.0 case is hit
    for t in itertools.product(self.SPECIAL, repeat=3):
      self.check(np.array(t, dtype=np.float64))

  def test_special_values_in_longer_paths(self):
    rng = np.random.default_rng(6)
    for n in (4, 5, 7, 33):
      for _ in range(300):
        self.check(rng.choice(self.SPECIAL, size=n).astype(np.float64))

  def test_random_floats(self):
    rng = np.random.default_rng(66)
    for n in (3, 4, 33, 2000):
      for _ in range(50):
        self.check(rng.normal(0.0, 3.0, n))
        self.check(np.round(rng.normal(0.0, 3.0, n), 1))  # many ties

  def test_float32_and_short_inputs(self):
    rng = np.random.default_rng(7)
    self.check(rng.normal(0.0, 3.0, 33).astype(np.float32))
    ref = _reference(np.array([1.5, -0.0, 2.0]))
    self.assertTrue(_same_bits(bogpilot_csc._median3(np.array([1.5, -0.0, 2.0])), ref))
    # the planner's guard hands back inputs shorter than 3 unchanged
    short = np.array([4.0, -0.0])
    self.assertIs(curve_speed_planner._median3(short), short)

  def test_negative_zero_comes_out_positive(self):
    for _, fn in self.FUNCS:
      out = fn(np.array([-0.0, -0.0, -0.0]))
      self.assertFalse(np.signbit(out).any())


if __name__ == "__main__":
  unittest.main()
