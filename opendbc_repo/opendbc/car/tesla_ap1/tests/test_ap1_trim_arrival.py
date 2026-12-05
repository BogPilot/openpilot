"""The trim detector reads each input only when a new frame for it has arrived.

AP1: the 4WD flag (0x398 GTW_carConfig, about 1 Hz) is decoded when a new frame arrives, not on every 20 Hz detector tick.
The detector logic and thresholds are unchanged.
"""
from types import SimpleNamespace

import pytest

from opendbc.can.packer import CANPacker
from opendbc.car.tesla_ap1 import trims as T
from opendbc.car.tesla_ap1.carstate import CarState, DRIVE_DETECT_EVERY
from opendbc.car.tesla_ap1.values import CAR

DBC = "tesla_ap1_can"
STEP_NS = 10_000_000


def _owner(parsers, msg):
  return next(p for p in parsers.values() if msg in p.vl)


def _feed(parsers, t_ns, frames):
  """One 100 Hz step: each (message, values) goes to the parser that owns it, then every parser updates (empty or not)."""
  packer = CANPacker(DBC)
  per = {id(p): [] for p in parsers.values()}
  for msg, values in frames:
    p = _owner(parsers, msg)
    addr, dat, _ = packer.make_can_msg(msg, p.bus, values)
    per[id(p)].append((addr, dat, p.bus))
  for p in parsers.values():
    p.update([(t_ns, per[id(p)])])


def _spy_detector(state):
  calls = []
  real = state.drive_detect.update

  def update(*a, **k):
    calls.append((a, k))
    return real(*a, **k)

  state.drive_detect.update = update
  return calls


def _ap1():
  cp = SimpleNamespace(carFingerprint=CAR.TESLA_AP1_MODELS)
  return CarState(cp), CarState.get_can_parsers(cp)


def test_ap1_four_wheel_drive_decoded_once_per_frame_not_per_tick():
  state, parsers = _ap1()
  cp = _owner(parsers, "GTW_carConfig")
  calls = _spy_detector(state)
  frame_steps = {37, 137, 237, 337}   # ~1 Hz frames at 100 Hz steps
  for i in range(400):
    _feed(parsers, (i + 1) * STEP_NS, [("GTW_carConfig", {"GTW_fourWheelDrive": 1})] if i in frame_steps else [])
    state.update(parsers)
    if i == 40:
      # Overwrite the decoded value without a new frame (receive time unchanged): a re-read per tick would pick this up.
      assert state.four_wheel_drive == 1
      cp.vl["GTW_carConfig"]["GTW_fourWheelDrive"] = 0
  assert len(calls) == 400 // DRIVE_DETECT_EVERY
  assert {a[4] for a, _ in calls[9:]} == {1}   # held at the last frame's value on every tick between frames
  assert state.drive_detect.layout == T.LAYOUT_DUAL


def test_ap1_detector_sees_the_same_four_wheel_drive_value_as_a_fresh_read():
  state, parsers = _ap1()
  calls = _spy_detector(state)
  for i in range(300):
    frames = []
    if i == 50:
      frames = [("GTW_carConfig", {"GTW_fourWheelDrive": 0})]
    if i == 150:
      frames = [("GTW_carConfig", {"GTW_fourWheelDrive": 1})]
    _feed(parsers, (i + 1) * STEP_NS, frames)
    state.update(parsers)
  seen = [a[4] for a, _ in calls]
  assert seen[0] is None                       # nothing received yet
  assert seen[11] == 0 and seen[29] == 0 and seen[30] == 1   # ticks are every 5th step: tick 11 is step 55, tick 30 step 150
  assert seen[-1] == 1 and set(seen) == {None, 0, 1}
  assert seen == sorted(seen, key=lambda x: (-1 if x is None else x))   # None, then 0s, then 1s: no flapping between frames


def test_ap1_detector_ignores_a_cached_flag_before_any_frame():
  state, parsers = _ap1()
  calls = _spy_detector(state)
  for i in range(20):
    _feed(parsers, (i + 1) * STEP_NS, [])
    state.update(parsers)
  assert [a[4] for a, _ in calls] == [None] * 4 and state.four_wheel_drive_ts == 0


def test_detector_min_samples_is_three_seconds_at_each_feed_rate():
  for dt, rate in ((0.01, 100), (0.02, 50), (0.05, 20)):
    d = T.DriveDetector(CAR.TESLA_AP1_MODELS, dt)
    for _ in range(3 * rate - 1):
      d.update(20.0, 5000.0)
    assert not d.measured
    d.update(20.0, 5000.0)
    assert d.measured
