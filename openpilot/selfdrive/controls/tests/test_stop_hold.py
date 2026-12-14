"""Stop hold (stop_hold.py): the release of a stop waits for 0.45 s of continuous launch request; it only delays."""
import numpy as np

from openpilot.selfdrive.controls.lib.drive_helpers import should_stop
from openpilot.selfdrive.controls.lib.stop_hold import STOP_HOLD_S, StopHold

DT = 0.05
N = round(STOP_HOLD_S / DT)                 # 9 frames


def feed(h, stops, v=0.0):
  return [h.update(v, s) for s in stops]


def test_hold_is_0_45_s():
  assert STOP_HOLD_S == 0.45 and StopHold(DT).frames == N == 9


def test_release_waits_for_the_hold_time():
  h = StopHold(DT)
  out = feed(h, [True] * 20 + [False] * 30)
  first_free = out.index(False)
  assert first_free == 20 + round(STOP_HOLD_S / DT) and not any(out[first_free:])


def test_a_dip_back_to_stop_restarts_the_clock():
  h = StopHold(DT)
  out = feed(h, [True] * 5 + [False] * (N - 1) + [True] + [False] * (N - 1) + [True] + [False] * 40)
  p = 5 + (N - 1) + 1 + (N - 1) + 1
  assert all(out[:p + N]) and out.index(False) == p + N


def test_false_release_runs_shorter_than_the_hold_never_get_through():
  h = StopHold(DT)
  rng = np.random.default_rng(1)
  seq = []
  for _ in range(40):
    seq += [True] * int(rng.integers(1, 6)) + [False] * int(rng.integers(1, N))
  seq += [True]
  assert all(feed(h, seq))


def test_never_holds_a_stop_that_was_not_in_force_or_a_moving_car():
  h = StopHold(DT)
  assert feed(h, [False] * 5) == [False] * 5                    # no stop to hold: stock
  h = StopHold(DT)
  assert h.update(0.0, True) and not h.update(0.5, False)       # moving again: released at once
  assert not h.update(0.0, False)                               # and no hold is left over
  h = StopHold(DT)
  assert all(feed(h, [True] * 3)) and feed(h, [False] * N) == [True] * N and not h.update(0.0, False)


def test_only_adds_stop_never_removes_it():
  rng = np.random.default_rng(7)
  h = StopHold(DT)
  for _ in range(5000):
    v = float(rng.choice([0.0, 0.1, 0.5, 5.0]))
    stock = bool(rng.random() < 0.5)
    assert h.update(v, stock) or not stock                      # stock True is always True


def test_zero_hold_is_stock():
  h = StopHold(DT, 0.0)
  rng = np.random.default_rng(3)
  for _ in range(2000):
    v, a = float(rng.choice([0.0, 0.2, 1.0])), float(rng.uniform(-1, 1))
    assert h.update(v, should_stop(v, a)) == should_stop(v, a)
