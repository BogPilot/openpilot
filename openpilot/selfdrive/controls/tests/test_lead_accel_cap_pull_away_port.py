"""Pull-away relaxation of Adaptive Accel Near Lead through the planner bridge (LongAccelPort). Synthetic leads only.

Needs the native msgq library, so it runs on AGNOS."""
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import ap1_cp
from openpilot.selfdrive.controls.lib.phase3_long_accel import LongAccelPort

CEIL = 1.6


class Store:
  def __init__(self, on=True):
    self.on = on

  def toggle_bool(self, key, level=None):
    return self.on if key == "AdaptiveAccelLead" else True

  def get_bool(self, key, default=False):
    return True

  def toggle_int(self, key, level=None):
    return 2


def port(on=True):
  p = LongAccelPort(ap1_cp(), store=Store(on))
  p.profiles = NS(adaptive_lead=on)
  p.tracking_lead = True
  return p


def lead(d, v_lead, a_lead, present=True, v_ego=0.0):
  return NS(present=present, dRel=d, vLead=v_lead, aLeadK=a_lead, vRel=v_lead - v_ego)


def caps(p, frames, t_follow=2.0):
  return [p.lead_accel_cap(v, CEIL, lead(d, vl, al, present, v), t_follow) for (v, d, vl, al, present) in frames]


def pull_frames(n, v=1.0):
  return [(v, 12.0, v + 4.0, 1.0, True)] * n


def test_pull_away_relaxes_the_cap():
  p, q = port(), port()
  frames = pull_frames(30)
  new = caps(p, frames)
  # reference: same cap without any relaxation
  from openpilot.selfdrive.controls.lib.lead_accel_cap import lead_accel_cap
  base = [lead_accel_cap(CEIL, v, d, vl, 2.0) for (v, d, vl, al, present) in frames]
  assert p.pull_away.relax == pytest.approx(1.0)
  assert all(n is None or b is None or n >= b - 1e-9 for n, b in zip(new, base, strict=True))
  assert any(b is not None and (n is None or n > b + 0.05) for n, b in zip(new, base, strict=True))
  assert new[:5] == base[:5]   # nothing changes before the 0.3 s confirmation


def test_lead_braking_during_pull_away_restores_full_strength_immediately():
  p = port()
  caps(p, pull_frames(30))
  assert p.pull_away.relax == pytest.approx(1.0)
  out = p.lead_accel_cap(4.0, CEIL, lead(20.0, 8.0, -0.5, v_ego=4.0), 2.0)
  from openpilot.selfdrive.controls.lib.lead_accel_cap import lead_accel_cap
  assert p.pull_away.relax == 0.0
  assert out == lead_accel_cap(CEIL, 4.0, 20.0, 8.0, 2.0)


def test_closing_on_the_lead_restores_full_strength():
  p = port()
  caps(p, pull_frames(30))
  p.lead_accel_cap(6.0, CEIL, lead(20.0, 5.5, 0.5, v_ego=6.0), 2.0)
  assert p.pull_away.relax == 0.0


def test_single_noisy_frame_does_not_trigger():
  p = port()
  frames = [(10.0, 25.0, 10.0, 0.0, True)] * 10
  frames[4] = (10.0, 25.0, 12.0, 1.5, True)
  caps(p, frames)
  assert p.pull_away.relax == 0.0


def test_no_lead_and_steady_lead_are_unchanged():
  from openpilot.selfdrive.controls.lib.lead_accel_cap import lead_accel_cap
  p = port()
  for i in range(60):
    out = p.lead_accel_cap(10.0, CEIL, lead(25.0, 10.0, 0.0, v_ego=10.0), 1.45)
    assert out == lead_accel_cap(CEIL, 10.0, 25.0, 10.0, 1.45)
  p = port()
  for i in range(20):
    p.lead_accel_cap(10.0, CEIL, lead(0.0, 0.0, 0.0, present=False), 1.45)
  assert p.pull_away.relax == 0.0


def test_toggle_off_never_relaxes():
  p = port(on=False)
  assert all(c is None for c in caps(p, pull_frames(30)))


def test_relaxed_cap_is_still_only_a_ceiling():
  p = port()
  for c in caps(p, pull_frames(40)):
    assert c is None or 0.0 <= c <= CEIL
