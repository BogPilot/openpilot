import pytest
"""Radar priority through the real LongitudinalPlanner (synthetic messages; needs the native msgq/MPC, so it runs on AGNOS).

Marked lead (radar only, not camera confirmed): the lead-derived plan may not brake harder than the cap, and the cruise candidate
may not accelerate while that lead closes fast inside 100 m. Without the mark the planner is unchanged."""
from types import SimpleNamespace as NS

import numpy as np

import openpilot.selfdrive.controls.lib.longitudinal_planner as lp
from openpilot.selfdrive.controls.lib import radar_priority as rp
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs

V = 20.0


def new_planner(regen=True):
  p = LongitudinalPlanner(ap1_cp(), init_v=V)
  if not regen:
    p.comfort_regen.enabled = False
  from openpilot.selfdrive.controls.lib.phase3_speed_control import Ap1SpeedControl
  p.speed_control = Ap1SpeedControl(p.CP, adopted=False)
  return p


def run(lead, prob, v=V, v_cruise=30.0, steps=60, regen=True):
  p = new_planner(regen)
  out = []
  for _ in range(steps):
    m = msgs(v, v_cruise, lead=lead, a_ego=0.0)
    if lead is not None:
      m['radarState'].leadOne.modelProb = prob
    p.update(SM(m))
    out.append(float(p.output_a_target))
  return np.array(out)


def test_unmarked_lead_is_unchanged_whatever_its_prob():
  lead = (22.0, 8.0)
  assert np.array_equal(run(lead, 1.0), run(lead, 0.5)) and np.array_equal(run(lead, 1.0), run(lead, 0.0))


def test_no_lead_is_unchanged():
  assert np.array_equal(run(None, 1.0), run(None, rp.RP_MODEL_PROB))


def test_marked_lead_braking_is_capped_and_unmarked_is_not(monkeypatch):
  monkeypatch.setattr(rp, "RP_URGENT_ENABLED", False)   # the plain 1.5 m/s^2 cap; the close-lead ramp has its own tests below
  lead = (22.0, 8.0)                              # 12 m/s closing at 22 m: hard braking
  stock, marked = run(lead, 1.0), run(lead, rp.RP_MODEL_PROB)
  assert stock.min() < -rp.RP_DECEL_CAP - 0.2     # the scenario needs more than the cap
  assert marked.min() >= -rp.RP_DECEL_CAP - 1e-6
  assert np.all(marked <= 0.0 + 1e-6) and marked.min() < -1.0   # still brakes


def test_marked_lead_cap_leaves_gentle_braking_alone():
  lead = (70.0, 14.0)
  stock, marked = run(lead, 1.0), run(lead, rp.RP_MODEL_PROB)
  assert stock.min() > -rp.RP_DECEL_CAP
  assert np.all(marked <= stock + 1e-9)           # only the cruise inhibit can lower it


def test_marked_closing_lead_never_accelerates_and_is_never_above_stock():
  lead = (95.0, 14.5)                             # 5.5 m/s closing inside 100 m, set speed far above
  stock, marked = run(lead, 1.0), run(lead, rp.RP_MODEL_PROB)
  assert marked.max() <= 1e-6 and np.all(marked <= stock + 1e-9)


@pytest.mark.usefixtures("manual_speed")
def test_cruise_inhibit_bites_when_cruise_and_the_plan_both_ask_for_acceleration(monkeypatch):
  # the real planner never accelerates at this closing speed, so force both candidates positive to prove the hook
  monkeypatch.setattr(lp, "get_accel_from_plan", lambda *a, **k: 0.8)
  monkeypatch.setattr(lp, "get_cruise_accel", lambda *a, **k: 1.0)
  lead = (95.0, 14.5)
  stock, marked = run(lead, 1.0, regen=False), run(lead, rp.RP_MODEL_PROB, regen=False)
  assert stock[-1] > 0.3 and marked[-1] <= 1e-6
  slow = (95.0, 17.0)                             # 3 m/s closing: no inhibit
  assert np.array_equal(run(slow, 1.0, regen=False), run(slow, rp.RP_MODEL_PROB, regen=False))


def test_slow_closing_marked_lead_keeps_cruise_accel():
  lead = (95.0, 17.0)                             # 3 m/s closing: below the inhibit threshold
  assert np.array_equal(run(lead, 1.0), run(lead, rp.RP_MODEL_PROB))


def test_replacement_lead_is_never_faster_than_the_stock_lead_it_replaces():
  p = rp.RadarPriority(0.05, enabled=True)
  for k in range(21):
    p.update(V, {1: NS(dRel=75.0 - 8.0 * k * 0.05, yRel=0.0, vRel=-8.0, vLead=V - 8.0, identifier=1)})
  c = p.cand
  pairs = []
  for d in range(int(c.dRel) + 2, 150, 9):
    for vl in (0.0, 4.0, 8.0, 11.0, 14.0, 17.0, 20.0):
      for radar in (False, True):
        if p.select(V, True, float(d), float(vl), radar, 99) is not None:
          pairs.append((float(d), float(vl)))
  assert pairs
  marked = run((c.dRel, c.vLead), rp.RP_MODEL_PROB, steps=40)[-1]
  for d, vl in pairs:
    assert marked <= run((d, vl), 1.0, steps=40)[-1] + 1e-6, (d, vl)


def test_close_marked_lead_ramps_past_the_cap_but_never_past_stock():
  lead = (22.0, 8.0)                              # 12 m/s closing at 22 m: stopping needs far more than 1.2 m/s^2
  stock, marked = run(lead, 1.0), run(lead, rp.RP_MODEL_PROB)
  assert rp.RP_URGENT_ENABLED
  assert marked.min() < -rp.RP_DECEL_CAP - 0.5    # past the plain cap
  assert marked.min() >= -rp.RP_URGENT_CAP - 1e-6
  assert np.all(marked >= stock - 1e-6)           # never harder than the unmarked stock plan
  assert np.all(marked <= 0.0 + 1e-6)


def test_far_marked_lead_keeps_the_plain_cap():
  lead = (70.0, 14.0)                             # gentle: the urgent ramp must not engage
  assert not rp.lead_is_urgent(V, NS(present=True, radar=True, modelProb=rp.RP_MODEL_PROB, dRel=70.0, vLead=14.0))
  stock, marked = run(lead, 1.0), run(lead, rp.RP_MODEL_PROB)
  assert np.all(marked <= stock + 1e-9)


def test_urgent_cap_ramp_rate_and_release():
  c = rp.UrgentDecelCap(0.05, enabled=True)
  close = NS(present=True, radar=True, modelProb=rp.RP_MODEL_PROB, dRel=25.0, vLead=0.0)
  caps = [c.update(10.7, close) for _ in range(8)]
  assert caps[0] > rp.RP_DECEL_CAP and abs(caps[-1] - rp.RP_URGENT_CAP) < 1e-9   # 1.5 -> 3.5 in 0.25 s (5 steps), then held
  assert abs(caps[4] - rp.RP_URGENT_CAP) < 1e-9
  gone = NS(present=False, radar=False, modelProb=0.0, dRel=0.0, vLead=0.0)
  assert c.update(10.7, gone) < rp.RP_URGENT_CAP and c.update(10.7, gone, reset=True) == rp.RP_DECEL_CAP
  off = rp.UrgentDecelCap(0.05, enabled=False)
  assert off.update(10.7, close) == rp.RP_DECEL_CAP
