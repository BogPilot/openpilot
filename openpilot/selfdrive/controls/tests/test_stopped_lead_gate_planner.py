"""Stopped lead gate leads through the real LongitudinalPlanner (synthetic messages; needs the native msgq/MPC, so it runs on
AGNOS). The gate's mark gets the Radar Priority braking cap (1.5 m/s2), no cruise acceleration, and the settle request (the
gentle constant decel to stop behind it, from the first frame); it can only lower the plan, never raise it above the set speed
or above what the planner does with no lead at all."""
import numpy as np

from openpilot.selfdrive.controls.lib import stopped_lead_gate as slg
from openpilot.selfdrive.controls.lib import radar_priority as rp
from openpilot.selfdrive.controls.tests.test_radar_priority_planner import run

SLG = slg.SLG_MODEL_PROB


def test_stopped_lead_braking_is_capped_at_1_5_and_matches_radar_priority(monkeypatch):
  monkeypatch.setattr(rp, "RP_URGENT_ENABLED", False)   # the plain cap; the close-lead ramp is tested next
  lead = (30.0, 0.0)                               # stopped car 98 ft ahead at 45 mph: needs hard braking
  stock, marked, rp_marked = run(lead, 1.0), run(lead, SLG), run(lead, rp.RP_MODEL_PROB)
  assert stock[:5].min() < -rp.RP_DECEL_CAP - 0.2
  # the lead braking is capped; after about 2.5 s this close the planner's own stopping ramp adds more, exactly as it
  # already does for a Radar Priority lead (more braking, never less)
  assert marked[:45].min() >= -rp.RP_DECEL_CAP - 1e-6 and marked.min() < -1.0
  assert np.all(marked <= rp_marked + 1e-9) and np.all(marked >= stock - 1e-9)


def test_close_stopped_lead_ramps_past_the_cap_but_never_past_stock():
  lead = (30.0, 0.0)                               # stopped car 98 ft ahead at 45 mph: needs hard braking
  stock, marked = run(lead, 1.0), run(lead, SLG)
  assert rp.RP_URGENT_ENABLED
  assert marked.min() < -rp.RP_DECEL_CAP - 0.5 and marked.min() >= -rp.RP_URGENT_CAP - 1e-6
  assert np.all(marked >= stock - 0.05) and np.all(marked <= 1e-6)   # 0.05: the planner's stopping ramp may differ a little at the -3.5 clip


def test_far_stopped_lead_brakes_gently_and_never_accelerates():
  lead = (140.0, 0.0)
  marked, none, rp_marked = run(lead, SLG), run(None, 1.0), run(lead, rp.RP_MODEL_PROB)
  assert marked.max() <= 1e-6 and np.all(marked <= none + 1e-9) and marked.min() < -0.3
  assert np.all(marked <= rp_marked + 1e-9)


def test_far_stopped_lead_braking_starts_at_once():
  # stopped car 420 ft ahead at 40 mph: the lead plan alone waits; the settle request ramps to about 1.5 m/s2 within 0.75 s
  lead = (128.0, 0.0)
  marked, rp_marked = run(lead, SLG, v=18.0, v_cruise=18.0, steps=30), run(lead, rp.RP_MODEL_PROB, v=18.0, v_cruise=18.0, steps=30)
  want = rp.required_decel(18.0, 0.0, 128.0) * rp.SETTLE_MARGIN
  assert marked[15:].max() <= -want + 0.05 and marked.min() >= -rp.RP_DECEL_CAP - 1e-6
  assert np.all(marked <= rp_marked + 1e-9) and marked[6] < rp_marked[6] - 0.3


def test_never_above_the_no_lead_plan_at_any_set_speed():
  for v_cruise in (15.0, 20.0, 30.0):
    for lead in ((60.0, 0.0), (110.0, 2.0), (149.0, 0.0)):
      marked, none = run(lead, SLG, v_cruise=v_cruise), run(None, 1.0, v_cruise=v_cruise)
      assert np.all(marked <= none + 1e-9), (v_cruise, lead)
