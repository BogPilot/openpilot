"""Jetlink big -> small hand-back warm-up hold (modeld handback_hold.py)."""
import math
from pathlib import Path

import numpy as np

from openpilot.selfdrive.modeld.constants import Plan
from openpilot.selfdrive.modeld import handback_hold as hh
from openpilot.selfdrive.modeld.handback_hold import HandbackHold

DT = 0.05
MPH = 0.44704
ROOT = Path(__file__).resolve().parents[4]


def out(v_ms, lead_x=100.0, tag=0.0):
  plan = np.zeros((1, 33, 15), dtype=np.float32)
  plan[0, :, Plan.VELOCITY.start] = v_ms
  return {'plan': plan, 'lead': np.full((1, 3), lead_x, dtype=np.float32), 'tag': np.array([tag], dtype=np.float32)}


def drive_handback(hold, small_frames, v_ego=77.9 * MPH, t0=0.0, big_frames=5):
  t = t0
  for i in range(big_frames):
    hold.update(out(v_ego, 318 / 3.28, tag=1.0), True, t, v_ego)
    t += DT
  pub = []
  for o in small_frames:
    pub.append(hold.update(o, False, t, v_ego))
    t += DT
  return pub


def is_big(o):
  return float(o['tag'][0]) == 1.0


def test_four_junk_frames_are_replaced_by_the_last_big_output():
  # Highway hand-back at 78 mph: 4 small frames at ~28 mph with a fake lead 43-49 ft ahead, then sane frames.
  junk = [out(28.0 * MPH, 46 / 3.28) for _ in range(4)]
  sane = [out(74.2 * MPH, 348 / 3.28) for _ in range(6)]
  pub = drive_handback(HandbackHold(), junk + sane)
  assert all(is_big(o) for o in pub[:4])
  assert not any(is_big(o) for o in pub[4:])   # 5th frame agrees within 10 mph: the small model drives from it
  assert all(abs(float(o['plan'][0, 0, Plan.VELOCITY][0]) - 77.9 * MPH) < 4.5 for o in pub)


def test_hold_is_capped_at_ten_frames():
  junk = [out(20.0 * MPH) for _ in range(15)]
  pub = drive_handback(HandbackHold(), junk)
  assert [is_big(o) for o in pub] == [True] * 10 + [False] * 5


def test_min_frames_even_when_small_agrees_at_once():
  pub = drive_handback(HandbackHold(), [out(77.0 * MPH) for _ in range(6)])
  assert [is_big(o) for o in pub] == [True] * 4 + [False] * 2


def test_no_hold_at_modeld_start():
  h = HandbackHold()
  o = out(10.0)
  assert h.update(o, False, 0.0, 30.0) is o
  assert not h.holding


def test_no_hold_on_small_to_big_swap():
  h = HandbackHold()
  for i in range(3):
    h.update(out(30.0), False, i * DT, 30.0)
  o = out(10.0, tag=1.0)
  assert h.update(o, True, 0.2, 30.0) is o


def test_no_hold_when_last_big_is_old():
  h = HandbackHold()
  h.update(out(30.0, tag=1.0), True, 0.0, 30.0)
  o = out(10.0)
  assert h.update(o, False, 0.6, 30.0) is o


def test_no_hold_when_last_big_not_finite_or_bad_output():
  h = HandbackHold()
  bad = out(30.0, tag=1.0)
  bad['plan'][0, 0, 0] = math.nan
  h.update(out(30.0, tag=1.0), True, 0.0, 30.0)
  h.last_big = bad   # a kept output that is not finite is never held
  o = out(10.0)
  assert h.update(o, False, 0.05, 30.0) is o
  h2 = HandbackHold()
  h2.update(out(30.0, tag=1.0), True, 0.0, 30.0)
  o2 = out(10.0)
  assert h2.update(o2, False, 0.05, 30.0, bad_output=True) is o2


def test_not_finite_big_output_is_never_kept():
  h = HandbackHold()
  h.update(out(30.0, tag=1.0), True, 0.0, 30.0)
  bad = out(30.0, tag=2.0)
  bad['plan'][0, 0, 0] = math.inf
  h.update(bad, True, 0.05, 30.0)
  assert float(h.last_big['tag'][0]) == 1.0


def test_reset_after_big_failure_means_no_hold():
  h = HandbackHold()
  h.update(out(30.0, tag=1.0), True, 0.0, 30.0)
  h.reset()
  o = out(10.0)
  assert h.update(o, False, 0.05, 30.0) is o


def test_none_output_passes_through():
  h = HandbackHold()
  h.update(out(30.0, tag=1.0), True, 0.0, 30.0)
  assert h.update(None, False, 0.05, 30.0) is None


def test_bad_output_reason_is_read_from_the_retired_model():
  class S:
    pass
  m = S()
  m._retired = (object(), 'jetlink output not finite')
  assert hh.bad_output_handback(m)
  m._retired = (object(), 'large model held 5 frames')
  assert not hh.bad_output_handback(m)
  w = S()
  w.inner = m
  m._retired = (object(), 'jetlink output not finite')
  assert hh.bad_output_handback(w)


def test_modeld_wires_the_hold_and_keeps_big_false():
  src = (ROOT / "openpilot/selfdrive/modeld/modeld.py").read_text()
  assert "handback_hold.update(model_output, bool(model.chestnut)" in src
  assert "modelv2_send.modelV2.big = model.chestnut" in src
  assert src.index("handback_hold.update(") < src.index("fill_model_msg(modelv2_send")
  assert src.index("handback_hold.update(") < src.index("fill_pose_msg(posenet_send")

