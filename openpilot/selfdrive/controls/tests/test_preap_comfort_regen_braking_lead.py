"""Pre-AP Bosch radar retrofit: corroborated braking-lead early regen in the comfort regen layer."""
from types import SimpleNamespace as NS

import pytest

import openpilot.selfdrive.controls.lib.comfort_regen as cr
from openpilot.selfdrive.controls.lib.comfort_regen import ComfortRegen, preap_radar_retrofit_comfort
from opendbc.car.tesla_ap1.regen_aware import braking_lead_decel

DT = 0.05
TF = 1.75


def lead(d, v, a=0.0, prob=0.95, radar=True, present=True, tid=7, vk=None):
  return NS(dRel=d, vLead=v, vLeadK=v if vk is None else vk, aLeadK=a, modelProb=prob,
            radar=radar, present=present, radarTrackId=tid)


def retrofit():
  c = ComfortRegen(enabled=True, dt=DT)
  c.radar_retrofit = True
  return c


def step(c, stock, v, ld, engaged=True, gas=False, standstill=False):
  return c.update(stock, engaged=engaged, gas_pressed=gas, standstill=standstill, v_ego=v, lead=ld, t_follow=TF)


def scenario(c, seconds=6.0, v=20.0, vl=19.8, d=70.0, a_lead=-1.5, prob=0.95, radar=True, brake_at=1.0):
  """Lead cruising, then braking at a_lead from brake_at. Returns list of (t, out)."""
  out = []
  for i in range(int(seconds / DT)):
    t = i * DT
    a = a_lead if t >= brake_at else 0.0
    out.append((t, step(c, 0.0, v, lead(d, vl, a=a, prob=prob, radar=radar))))
    if t >= brake_at:
      vl = max(0.0, vl + a_lead * DT)
    d += (vl - v) * DT
  return out


def onset(trace, thr=-0.02):
  for t, o in trace:
    if o < thr:
      return t
  return None


def test_platform_gate():
  P = "TESLA_PREAP_MODELS"
  assert preap_radar_retrofit_comfort(NS(carFingerprint=P, openpilotLongitudinalControl=True, radarUnavailable=False))
  assert not preap_radar_retrofit_comfort(NS(carFingerprint=P, openpilotLongitudinalControl=True, radarUnavailable=True))
  assert not preap_radar_retrofit_comfort(NS(carFingerprint=P, openpilotLongitudinalControl=False, radarUnavailable=False))
  assert not preap_radar_retrofit_comfort(NS(carFingerprint=P, openpilotLongitudinalControl=True))  # missing: fail closed
  for fp in ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_AP2_MODELS", "TESLA_MODEL_3"):
    assert not preap_radar_retrofit_comfort(NS(carFingerprint=fp, openpilotLongitudinalControl=True, radarUnavailable=False))
  assert not preap_radar_retrofit_comfort(None)
  # enabled=False never turns the retrofit path on
  assert ComfortRegen(NS(carFingerprint=P, openpilotLongitudinalControl=True, radarUnavailable=False),
                      enabled=False).radar_retrofit is False


def test_retrofit_starts_earlier_than_base_for_braking_lead():
  base = ComfortRegen(enabled=True, dt=DT)
  new = retrofit()
  tb, tn = scenario(base), scenario(new)
  ob, on = onset(tb), onset(tn)
  assert on is not None
  assert ob is None or on < ob
  assert min(o for _, o in tn) >= -cr.A_GENTLE_ON - 1e-9


def test_non_retrofit_is_unchanged():
  base = ComfortRegen(enabled=True, dt=DT)
  assert base.radar_retrofit is False
  a = scenario(base)
  b = scenario(ComfortRegen(enabled=True, dt=DT))
  assert a == b
  # a braking radar lead with camera corroboration does nothing extra without the retrofit
  c = ComfortRegen(enabled=True, dt=DT)
  for _ in range(20):
    assert step(c, 0.0, 20.0, lead(70.0, 19.8, a=-1.5)) == 0.0


def test_requires_camera_corroboration_and_radar():
  for kw in ({"prob": 0.6}, {"radar": False}):
    c = retrofit()
    tr = scenario(c, **kw)
    ref = scenario(ComfortRegen(enabled=True, dt=DT), **kw)
    assert tr == ref


def test_mild_lead_decel_does_not_trigger():
  c = retrofit()
  tr = scenario(c, a_lead=-0.3)
  ref = scenario(ComfortRegen(enabled=True, dt=DT), a_lead=-0.3)
  assert tr == ref


def test_faster_lead_pulling_away_ignored():
  c = retrofit()
  for _ in range(40):
    assert step(c, 0.0, 20.0, lead(70.0, 22.0, a=-2.0)) == 0.0


def test_request_matches_projection_and_is_capped():
  c = retrofit()
  v, vl, d, a = 25.0, 20.0, 60.0, -2.0
  for _ in range(80):
    out = step(c, 0.0, v, lead(d, vl, a=a))
  req = braking_lead_decel(v, vl, a, d)
  assert out == pytest.approx(-min(req * cr.MARGIN, cr.A_GENTLE_ON), abs=1e-6)
  assert out >= -cr.A_GENTLE_ON - 1e-9
  # very hard projection: still capped at the comfort ceiling
  c = retrofit()
  for _ in range(80):
    out = step(c, 0.0, 25.0, lead(25.0, 10.0, a=-3.0))
  assert out >= -cr.A_GENTLE_ON - 1e-9


def test_onset_jerk_is_faster_but_bounded():
  c = retrofit()
  tr = scenario(c, a_lead=-3.0)
  steps = [b - a for (_, a), (_, b) in zip(tr, tr[1:], strict=False)]
  assert min(steps) >= -cr.PREAP_BRAKING_JERK_MAX * DT - 1e-9
  assert c.braking_jerk == pytest.approx(cr.PREAP_BRAKING_JERK_MAX)


def test_strong_stock_braking_still_wins_and_never_above_stock():
  c = retrofit()
  scenario(c)
  assert step(c, -3.5, 20.0, lead(40.0, 10.0, a=-2.0)) == -3.5
  for kw in ({"engaged": False}, {"gas": True}, {"standstill": True}):
    c = retrofit()
    scenario(c)
    assert step(c, 0.3, 20.0, lead(40.0, 10.0, a=-2.0), **kw) == 0.3


def test_releases_when_lead_stops_braking():
  c = retrofit()
  scenario(c, seconds=4.0)
  assert c.request is not None and c.request < -0.1
  outs = [step(c, 0.0, 20.0, lead(60.0, 20.0, a=0.0)) for _ in range(80)]
  assert outs[-1] == 0.0 and c.request is None
