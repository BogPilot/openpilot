"""AP1 stalk twist follow distance, end to end, with automatic speed on.

Ring steps 1.0 (Traffic), 1.125, 1.25, 1.35, 1.45, 1.725, 2.0 s with the shipped profile times (1.25 / 1.45 / 2.0):
stalk_follow (detent -> seconds) -> phase3_following (live profile seconds, personality sync) -> the planner's
t_follow_override -> the MPC. The personality is shown at once and saved once, 0.3 s after the ring stops; Traffic
never writes. The planner part needs the native MPC, so it runs on AGNOS."""
from types import SimpleNamespace

import pytest

from opendbc.car.tesla_ap1 import stalk_follow as sf
from openpilot.selfdrive.controls.lib import phase3_following as pf

RAW = (0, 33, 66, 100, 133, 166, 200)
STEPS = (1.0, 1.125, 1.25, 1.35, 1.45, 1.725, 2.0)
SHIPPED = SimpleNamespace(custom_personalities=True, aggressive_follow=1.25, standard_follow=1.45, relaxed_follow=2.0)


def decisions():
  prev, out = None, []
  for raw in RAW:
    prev = sf.map_stalk_follow(raw, prev)
    out.append(prev)
  return out


def test_ring_steps_are_the_seven_follow_times():
  got = [pf.live_stalk_seconds(sf.follow_seconds(d), SHIPPED) for d in decisions()]
  assert got == pytest.approx(STEPS)
  assert decisions()[0].traffic and not any(d.traffic for d in decisions()[1:])


class Params:
  def __init__(self, value=1):
    self.value, self.puts = value, []

  def get(self, key, return_default=False):
    return self.value

  def put(self, key, value):
    self.puts.append(value)
    self.value = value


def test_personality_shown_at_once_and_saved_once_after_the_ring_rests():
  p = Params(1)
  sync = pf.Ap1PersonalitySync(p)
  t = 0.0
  prev = None
  for raw in (100, 133, 166, 200):            # twist to Relaxed, 0.1 s per detent
    prev = sf.map_stalk_follow(raw, prev)
    sync.update(prev, t)
    t += 0.1
  assert sync.shown == 2 and p.puts == []     # on screen and in the planner at once, not saved yet
  sync.update(prev, t - 0.1 + 0.29)
  assert p.puts == []
  sync.update(prev, t - 0.1 + 0.30)
  assert p.puts == [2]                        # saved once, 0.3 s after the last move
  for k in range(20):
    sync.update(prev, t + 0.5 + k * 0.1)
  assert p.puts == [2]


def test_traffic_never_writes():
  p = Params(1)
  sync = pf.Ap1PersonalitySync(p)
  prev = None
  for raw in (66, 33, 0):                     # Aggressive -> Traffic: the ring rests on Traffic
    prev = sf.map_stalk_follow(raw, prev)
    sync.update(prev, 0.0)
  for k in range(1, 40):
    sync.update(prev, k * 0.1)
  assert p.puts == []


@pytest.mark.parametrize("index", range(7))
def test_planner_hands_the_stalk_seconds_to_the_mpc_with_automatic_speed(index, monkeypatch):
  try:
    import openpilot.selfdrive.controls.lib.longitudinal_planner as lp
  except ImportError as e:                    # the native MPC is built for AGNOS
    pytest.skip(f"native MPC unavailable here: {e.__class__.__name__}")
  from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs
  from openpilot.selfdrive.controls.lib.phase3_speed_control import Ap1SpeedControl
  p = lp.LongitudinalPlanner(ap1_cp(), init_v=20.0)
  p.speed_control = Ap1SpeedControl(p.CP, adopted=False)
  assert p.automatic_speed
  default_s = sf.follow_seconds(decisions()[index])
  monkeypatch.setattr(p.ap1_plan, "t_follow", lambda cs, enabled: default_s)
  seen = []
  orig = p.mpc.update
  def spy(*a, **k):
    seen.append(k.get("t_follow_override"))
    return orig(*a, **k)
  monkeypatch.setattr(p.mpc, "update", spy)
  for _ in range(3):
    p.update(SM(msgs(20.0, 30.0, lead=(40.0, 18.0), a_ego=0.0)))
  expected = pf.live_stalk_seconds(default_s, p.following.toggles) if hasattr(p.following, "toggles") else STEPS[index]
  assert seen and seen[-1] == pytest.approx(expected)
  assert p.experimental
