"""forceDecel braking profile on today's code (control-layering spec, defect S1, step 9 target). Pins today's numbers.

forceDecel (driver-monitoring no-response or soft disable) only zeroes v_cruise; the braking comes through the cruise candidate,
which on AP1 is shaped by AP1_CRUISE_GAIN 0.30 and the jerk scale AP1_CRUISE_J_SCALE 0.40 (ap1_planning.py) on top of the
stock J_CRUISE_VALS, and floored by the deceleration profile:
  AP1 Model S shipped profile Eco+ (DecelerationProfile 2): floor ACCEL_MIN/4 = -0.875 with no lead tracked
  registry default Eco (DecelerationProfile 1, what the step 0 harness runs): floor ACCEL_MIN/2 = -1.75
  any profile with a lead tracked: floor ACCEL_MIN = -3.5, but the AP1 jerk still binds
Stock 0.11.2 (release-mici): -1.2 floor, stock jerk, -1.2 in 1.125 s at 15 m/s and 1.50 s at 25 m/s.
"""
import pytest

from opendbc.car.interfaces import ACCEL_MIN
from openpilot.common.bogpilot_store import ParamStore
from openpilot.selfdrive.controls.lib.ap1_planning import AP1_CRUISE_J_SCALE
from openpilot.selfdrive.controls.lib.longitudinal_planner import A_CRUISE_MAX_BP, J_CRUISE_VALS, get_cruise_accel
from openpilot.selfdrive.controls.lib.phase3_long_accel import Profiles
from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P
from openpilot.selfdrive.controls.tests import golden_replay_harness as H

import numpy as np

DT = 0.05
# 1.0: the accel/decel profiles only apply while AccelDecelProfiles is on (default off on 1.0)
ECO_PLUS = (("DecelerationProfile", "2"), ("AccelDecelProfiles", "1"))
ECO = (("AccelDecelProfiles", "1"),)
STOCK = {15.0: 1.125, 25.0: 1.50}   # stock law: seconds to -1.2 (A_CRUISE_MIN) from 0 at the stock jerk


def _profile_limits(params, v, tracking_lead):
  sc = H.SCENARIOS["force_decel_15"]
  with H.hermetic(params) as _:
    CP = H.car_params(sc)
    prof = Profiles.read(ParamStore(), CP.carFingerprint)
    return CP, prof.limits(v, 0.0, ACCEL_MIN, tracking_lead=tracking_lead)


def _ramp(CP, v, limits, ticks=200):
  """Today's get_cruise_accel with v_cruise = 0 (forceDecel), AP1 shaping, above_set, constant v_ego, from a_prev = 0."""
  a, out = 0.0, []
  for _ in range(ticks):
    a = get_cruise_accel(False, 0.0, v, a, 0.0, CP, DT, 2.0, True, limits, None, ap1_shape=True, above_set=True)
    out.append(a)
  return out


def _first(series, level):
  return next(((i + 1) * DT for i, a in enumerate(series) if a <= level + 1e-9), None)


@pytest.mark.parametrize("v,t_0875,t12_lead", [(15.0, 2.10, 2.85), (25.0, 2.75, 3.75)])
def test_force_decel_cruise_ramp_pinned(v, t_0875, t12_lead):
  j = float(np.interp(v, A_CRUISE_MAX_BP, J_CRUISE_VALS)) * AP1_CRUISE_J_SCALE
  CP, lim = _profile_limits(ECO_PLUS, v, tracking_lead=False)
  assert lim[0] == pytest.approx(ACCEL_MIN / 4) == pytest.approx(-0.875)
  ramp = _ramp(CP, v, lim)
  assert min(ramp) == pytest.approx(-0.875)
  assert 0.875 / j == pytest.approx({15.0: 2.051, 25.0: 2.734}[v], abs=1e-3)   # continuous time
  assert _first(ramp, -0.875) == pytest.approx(t_0875)                            # on 20 Hz ticks
  assert _first(ramp, -1.2) is None                                              # Eco+ never reaches the stock -1.2
  CP, lim = _profile_limits(ECO_PLUS, v, tracking_lead=True)
  assert lim[0] == ACCEL_MIN
  ramp = _ramp(CP, v, lim)
  assert 1.2 / j == pytest.approx({15.0: 2.813, 25.0: 3.750}[v], abs=1e-3)
  assert _first(ramp, -1.2) == pytest.approx(t12_lead)
  # registry default (Eco), the profile the step 0 goldens run with
  CP, lim = _profile_limits(ECO, v, tracking_lead=False)
  assert lim[0] == pytest.approx(ACCEL_MIN / 2) == pytest.approx(-1.75)


def _closed_loop(v, params=(), lead=False):
  cars = (H.Car(1, 3.0 * v, v),) if lead else ()
  sc = H.Scenario(f"force_decel_{v:g}_{'lead' if lead else 'open'}_{len(params)}", v0=v, v_set=v, seconds=15.0, force_decel_t=2.0,
                  cars=cars, params=params)
  _, ticks = P.run_probed(sc)
  on = next(t["tick"] for t in ticks if t["force_decel"])
  after = ticks[on:]

  def first(key, level):
    return next(((t["tick"] - on) * DT for t in after if t[key] <= level + 1e-9), None)
  return {"cruise_875": first("a_cruise", -0.875), "final_875": first("final", -0.875), "cruise_12": first("a_cruise", -1.2),
              "final_12": first("final", -1.2), "min_final": min(t["final"] for t in after), "lead_ticks": sum(t["lead_present"] for t in after)}


# closed loop on 1.0 (measured on bogpilot-1.0-testing and identical on the 29cc08ce base): 1.0 automatic speed keeps the model
# (e2e) candidate in the plan, and the profile floor is skipped while e2e is active, so forceDecel brakes with the stock -1.2 m/s^2
# cruise floor whatever the profile, reaching -1.2 in 1.10 s at 15 m/s and 1.45 s at 25 m/s (stock law: 1.125 s / 1.50 s)
CLOSED = {
  (15.0, "eco_plus", False): {"final_875": 0.8, "final_12": 1.1, "min_final": -1.2},
  (25.0, "eco_plus", False): {"final_875": 1.05, "final_12": 1.45, "min_final": -1.2},
  (15.0, "eco_plus", True): {"final_12": 1.1},
  (25.0, "eco_plus", True): {"final_12": 1.45},
  (15.0, "eco", False): {"final_875": 0.8, "final_12": 1.1, "min_final": -1.2},
  (25.0, "eco", False): {"final_875": 1.05, "final_12": 1.45, "min_final": -1.2},
}


@pytest.mark.parametrize("key", list(CLOSED), ids=lambda k: f"{k[0]:g}ms_{k[1]}_{'lead' if k[2] else 'nolead'}")
def test_force_decel_closed_loop_pinned(key):
  v, profile, lead = key
  m = _closed_loop(v, ECO_PLUS if profile == "eco_plus" else ECO, lead)
  P.report(f"forceDecel closed loop {key}", [str(m)])
  if lead:
    assert m["lead_ticks"] > 0
  for k, want in CLOSED[key].items():
    if want is None:
      assert m[k] is None, (k, m)
    else:
      assert m[k] == pytest.approx(want, abs=1e-6), (k, m)


@pytest.mark.xfail(strict=True, raises=P.PropertyFailed, reason=(
  "finding S1 on today's code: forceDecel on AP1 is softer than stock. Stock reaches -1.2 m/s^2 in 1.125 s at 15 m/s and 1.50 s " +
  "at 25 m/s. AP1 Eco+ with no lead never gets past -0.875 (reached after 2.10 s / 2.75 s); with a lead tracked -1.2 takes " +
  "2.85 s / 3.75 s (constant speed; closed loop 2.75 s / 3.65 s)"))
@pytest.mark.parametrize("v", [15.0, 25.0])
def test_force_decel_at_least_stock_authority(v):
  CP, lim = _profile_limits(ECO_PLUS, v, tracking_lead=False)
  t_open = _first(_ramp(CP, v, lim), -1.2)
  CP, lim = _profile_limits(ECO_PLUS, v, tracking_lead=True)
  t_lead = _first(_ramp(CP, v, lim), -1.2)
  assert t_open is None and t_lead == pytest.approx({15.0: 2.85, 25.0: 3.75}[v])
  late = [(name, t) for name, t in (("no lead", t_open), ("lead", t_lead)) if t is None or t > STOCK[v] + 1e-9]
  if late:
    raise P.PropertyFailed(f"{v:g} m/s: -1.2 m/s^2 not reached within the stock {STOCK[v]} s: {late}")
