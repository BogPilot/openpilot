"""Planner side of the dashboard limit map-guess rule: the real AP1 CarState (logged speed-limit frames ->
dashboardSpeedLimit) feeds the real Ap1SpeedControl. Replays the reported 4:01 PM mark: on a residential street with
the camera reading no sign and the car's base map 0, the GTW map and then fused went 25 -> 55; main targeted 55 + 7
and a stalk pull engaged at 62. The SLC target and the pull engage must stay at 25 + offset (30 mph here). Tap rules
are untouched: a tap still sets the current travel speed."""
import pytest

from opendbc.car.tesla_ap1.tests.test_ap1_speed_limit_map_guess import Replay
from openpilot.selfdrive.controls.lib import phase3_speed_control as sc
from openpilot.selfdrive.controls.tests.test_phase3_slc_base_map_guard import STEPS_PER_PLAN, _fake_store
from openpilot.selfdrive.controls.tests.test_phase3_speed_control import CP_AP1, Sm, run
from openpilot.common.bogpilot_onroad_toggles import onroad_toggles

MPH = sc.MPH_TO_MS
DT_PLAN = STEPS_PER_PLAN * 0.01


class Drive:
  def __init__(self, guard=True):
    store = _fake_store()
    t = onroad_toggles(store, CP_AP1)
    self.ctl = sc.Ap1SpeedControl(CP_AP1, store=store, toggles_fn=lambda: t, clock=lambda: 0.0, adopted=True)
    self.sm, self.car = Sm(), Replay()
    if not guard:   # no guard: for this signature (fused echo, no camera) main's guard returns the same 55
      self.car.state.base_map_guard_args = lambda cp, cp_cam: {}
    self.t = 0.0

  def limit(self):
    out = 0.0
    for _ in range(STEPS_PER_PLAN):
      out = self.car.frame() * MPH
    self.t += DT_PLAN
    return out

  def tick(self, v_set, v_ego, changes=None, **kw):
    if changes:
      self.car.s.update(changes)
      self.car.n = 0
    return run(self.ctl, self.sm, v_set, v_ego, limit=self.limit(), **kw) / MPH


def _mark_1601(d, pull_at_s=4.78, after_s=3.0):
  v_ego = 20 * MPH
  zone = {"fused": 25, "vision": 25, "ui": 25, "base": 24.6}
  d.car.s.update(zone)
  for _ in range(60):
    d.tick(0.0, v_ego, cruise=False)
  events = [(0.89, {"vision": 0}), (2.70, {"base": 0.0}), (4.19, {"ui": 55}), (4.43, {"fused": 55})]
  out, t = [], 0.0
  while t < pull_at_s:
    ch = {}
    while events and events[0][0] <= t + 1e-9:
      ch.update(events.pop(0)[1])
    out.append(("off", d.tick(0.0, v_ego, ch, cruise=False)))
    t += DT_PLAN
  d.tick(0.0, v_ego, cruise=False, rwd=True)                    # stalk pull
  d.tick(0.0, v_ego, cruise=False)
  v_set = 30 * MPH
  for _ in range(int(after_s / DT_PLAN)):
    out.append(("on", d.tick(v_set, v_ego, cruise=True)))
  return out, d


def test_mark_1601_slc_and_pull_engage_stay_30_never_62():
  out, d = _mark_1601(Drive())
  on = [v for k, v in out if k == "on"]
  assert on[0] == pytest.approx(30.0, abs=0.05)
  assert max(v for _, v in out) <= 30.0 + 1e-3
  assert d.ctl.slc.target / MPH == pytest.approx(25.0, abs=1e-3)


def test_mark_1601_main_reproduction_without_the_guard_targets_62():
  """Control: the same frames with no guard reproduce the reported 55 + 7 (main's result for this signature)."""
  out, _ = _mark_1601(Drive(guard=False))
  assert max(v for k, v in out if k == "on") == pytest.approx(62.0, abs=0.05)


def test_drive_start_residential_guess_caps_slc_and_pull_engage_at_30_plus_offset():
  """Nothing held yet, residential street (car map class 6, inferred), camera no sign, base map 0, map / fused 55:
  the limit is capped at 30, so SLC and the pull engage target 30 + 5 (offset unchanged), not 55 + 7."""
  d, v_ego = Drive(), 20 * MPH
  d.car.s.update({"fused": 55, "vision": 0, "ui": 55, "base": 0.0, "cls": 6})
  for _ in range(40):
    d.tick(0.0, v_ego, cruise=False)
  d.tick(0.0, v_ego, cruise=False, rwd=True)
  d.tick(0.0, v_ego, cruise=False)
  on = [d.tick(35 * MPH, v_ego, cruise=True) for _ in range(40)]
  assert on[0] == pytest.approx(35.0, abs=0.05)
  assert max(on) <= 35.0 + 1e-3
  assert d.ctl.slc.target / MPH == pytest.approx(30.0, abs=1e-3)
