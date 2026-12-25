"""First moving stalk UP tap leaves SLC and steps up from the current cruise target speed, not the travel speed.

Following a 32 mph lead with a 40 mph SLC target: shallow up -> 41, deep up -> 45. Stalk DOWN is unchanged: it still
latches the travel speed -1 (light, 31) / the previous multiple of 5 below it (deep, 30 at 32 mph).
Later taps keep the standard steps. AP1 Model S / X openpilot long (planner holdoff) and Pre-AP pedal (VCruiseHelper).
"""
import pytest

from openpilot.selfdrive.controls.tests import test_stalk_repeat_1mph_preap as pa
from openpilot.selfdrive.controls.tests.test_tap_latch_travel_speed import CPS, MPH, ctl_for, engage, run, tap


def slc_40(model):
  """Pull engage at 40 mph with a 35 mph limit (35 + 5 offset = 40), then a lead slows the car to 32."""
  ctl, sm = ctl_for(model)
  assert engage(ctl, sm, 40 * MPH, 35 * MPH, 40 * MPH) == pytest.approx(40 * MPH, abs=1e-3)
  assert run(ctl, sm, 40 * MPH, 32 * MPH, limit=35 * MPH, n=40) == pytest.approx(40 * MPH, abs=1e-3)
  return ctl, sm


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("spd,want", [(16, 41), (4, 45)], ids=["shallow_up", "deep_up"])
def test_up_tap_behind_a_32_lead_steps_from_the_40_target(model, spd, want):
  ctl, sm = slc_40(model)
  assert tap(ctl, sm, 40 * MPH, 32 * MPH, "up", spd, limit=35 * MPH) == pytest.approx(want * MPH, abs=1e-3)
  assert run(ctl, sm, 40 * MPH, 32 * MPH, limit=35 * MPH, n=60) == pytest.approx(want * MPH, abs=1e-3)
  # Later taps step normally from that set: light +1, deep to the next 5.
  assert tap(ctl, sm, 40 * MPH, 32 * MPH, "up", 16, limit=35 * MPH) == pytest.approx((want + 1) * MPH, abs=1e-3)
  nxt5 = (want // 5 + 1) * 5
  assert tap(ctl, sm, 40 * MPH, 32 * MPH, "up", 4, limit=35 * MPH) == pytest.approx(nxt5 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_light_up_held_into_deep_becomes_target_plus_5(model):
  ctl, sm = slc_40(model)
  assert run(ctl, sm, 40 * MPH, 32 * MPH, limit=35 * MPH, up=True, spd=16) == pytest.approx(41 * MPH, abs=1e-3)
  outs = [run(ctl, sm, 40 * MPH, 32 * MPH, limit=35 * MPH, up=True, spd=4) for _ in range(30)]
  assert all(o == pytest.approx(45 * MPH, abs=1e-3) for o in outs)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("spd,want", [(32, 32), (8, 32)], ids=["shallow_dn", "deep_dn"])
def test_down_tap_behind_a_32_lead_still_latches_the_travel_speed(model, spd, want):
  ctl, sm = slc_40(model)
  assert tap(ctl, sm, 40 * MPH, 32 * MPH, "dn", spd, limit=35 * MPH) == pytest.approx(want * MPH, abs=1e-3)
  assert run(ctl, sm, 40 * MPH, 32 * MPH, limit=35 * MPH, n=60) == pytest.approx(want * MPH, abs=1e-3)
  assert tap(ctl, sm, 40 * MPH, 32 * MPH, "dn", 32, limit=35 * MPH) == pytest.approx((want - 1) * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_down_tap_at_32_point_4_deep_locks_exact_travel_speed(model):
  ctl, sm = slc_40(model)
  assert tap(ctl, sm, 40 * MPH, 32.4 * MPH, "dn", 8, limit=35 * MPH) == pytest.approx(32 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("spd", [16, 4], ids=["shallow_up", "deep_up"])
def test_standstill_up_tap_keeps_the_stopped_rules(model, spd):
  """Stopped (vEgo 0) with the SLC set 40: an up tap still steps from the set (41 / 45), never from a 0 travel speed."""
  ctl, sm = ctl_for(model)
  assert engage(ctl, sm, 40 * MPH, 35 * MPH, 40 * MPH) == pytest.approx(40 * MPH, abs=1e-3)
  run(ctl, sm, 40 * MPH, 0.0, limit=35 * MPH, n=20)
  want = 41 if spd == 16 else 45
  assert tap(ctl, sm, 40 * MPH, 0.0, "up", spd, limit=35 * MPH) == pytest.approx(want * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_metric_up_tap_steps_1_or_5_kph_from_the_target(model):
  ctl, sm = ctl_for(model, IsMetric="1")
  kph = 1 / 3.6
  set_kph = round(engage(ctl, sm, 70 * kph, 60 * kph, 70 * kph) / kph)
  assert tap(ctl, sm, 70 * kph, 52 * kph, "up", 16) == pytest.approx((set_kph + 1) * kph, abs=1e-3)
  ctl, sm = ctl_for(model, IsMetric="1")
  engage(ctl, sm, 70 * kph, 60 * kph, 70 * kph)
  assert tap(ctl, sm, 70 * kph, 52 * kph, "up", 4) == pytest.approx((set_kph + 5) * kph, abs=1e-3)


@pytest.mark.parametrize("lever,want", [(pa.LIGHT_UP, 41), (pa.DEEP_UP, 45)])
def test_preap_up_tap_behind_a_32_lead_steps_from_the_40_set(lever, want):
  h = pa.make(40)
  assert pa.stepped(pa.drive(h, [(lever, 0.1), (0, 0.3)], v_ego=32 * MPH)) == [want]
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_UP, 0.1), (0, 0.3)], v_ego=32 * MPH)) == [want + 1]


@pytest.mark.parametrize("lever,want", [(pa.LIGHT_DOWN, 32), (pa.DEEP_DOWN, 32)])
def test_preap_down_tap_behind_a_32_lead_still_latches_the_travel_speed(lever, want):
  assert pa.stepped(pa.drive(pa.make(40), [(lever, 0.1), (0, 0.3)], v_ego=32 * MPH)) == [want]


def test_preap_light_up_held_into_deep_becomes_set_plus_5():
  assert pa.stepped(pa.drive(pa.make(40), [(pa.LIGHT_UP, 0.05), (pa.DEEP_UP, 1.0), (0, 0.2)], v_ego=32 * MPH)) == [41, 45]
