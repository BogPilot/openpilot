"""The step 0 scenario set does what its names say (control-layering spec, step 0, revised).

The golden replay tests pin bit-exact numbers; this file pins the intent of the scenarios, so a golden cannot quietly turn into a
scenario that no longer exercises its case (a leadTwo that never brakes, a tap that no longer lands on the same tick, a curve that
no longer crosses the -1.0 m/s^2 bypass). Most checks read the committed golden files; the ones that need the arbiter's own record
(slew crossings, reset ticks, which car has the arbiter) run the scenario with the step 1 probe.
"""
from dataclasses import replace

import pytest

from openpilot.selfdrive.controls.lib import radar_priority as rp
from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import BYPASS_ACCEL
from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P
from openpilot.selfdrive.controls.tests import golden_replay_harness as H

SC = H.SCENARIOS
SUFFIXES = {"x": {"car": "X"}, "preap": {"car": "PREAP"}, "preap_uncal": {"car": "PREAP", "preap_pedal_live": False}}
THREE = ("", "_x", "_preap")   # AP1 Model S, AP1 Model X, Pre-AP (calibrated pedal)
K = H.CTRL_PER_TICK


def golden(name):
  return H.load_golden(name)


def tick_of(t):
  return int(round(t / (K * H.DT_CTRL)))


# ---------------------------------------------------------------- every scenario on all three cars

def test_every_scenario_runs_on_all_three_cars():
  base = [s for s in SC.values() if s.car == "S" and not s.name.endswith("_ap1_profile")]
  assert len(base) >= 50
  missing = []
  for sc in base:
    for suffix, kw in SUFFIXES.items():
      files = {"x": sc.files, "preap": sc.files + H.PREAP_PEDAL_FILES, "preap_uncal": sc.files + H.PREAP_PEDAL_UNCALIBRATED_FILES}[suffix]
      want = replace(sc, name="", files=files, **kw)
      if not any(replace(h, name="") == want for h in SC.values()):
        missing.append(f"{sc.name} on {suffix}")
  assert not missing, missing


@pytest.mark.parametrize("name", ["stop_and_go", "slew_cross_tight_curve", "nostop_curve_20ms", "lead_brake_minus3"])
def test_only_the_calibrated_cars_have_the_curve_arbiter(name):
  has = {}
  for suffix in ("", "_x", "_preap", "_preap_uncal"):
    _, ticks = P.run_probed(SC[name + suffix])
    has[suffix] = {t["has_arbiter"] for t in ticks}
  assert has == {"": {True}, "_x": {True}, "_preap": {True}, "_preap_uncal": {False}}, has


# ---------------------------------------------------------------- a second car ahead of the lead

def _required(g, side, i):
  r, v = g["radar"], g["inputs"]["v_ego"][i]
  if not r[f"{side}.present"][i]:
    return 0.0
  return rp.required_decel(v, r[f"{side}.vLead"][i], r[f"{side}.dRel"][i])


@pytest.mark.parametrize("name,marked", [("lead_two_braking", True), ("lead_two_braking_x", True), ("lead_two_braking_preap", False),
                                         ("lead_two_braking_preap_radar", False), ("lead_two_braking_preap_uncal", False)])
def test_lead_two_braking_is_driven_by_the_second_car(name, marked):
  g = golden(name)
  r, n = g["radar"], g["ticks"]
  two = [i for i in range(n) if r["leadTwo.present"][i]]
  binds = [i for i in two if _required(g, "leadTwo", i) > 0.3 and _required(g, "leadTwo", i) >= _required(g, "leadOne", i)]
  radar_marked = [i for i in range(n) if r["leadOne.present"][i] and r["leadOne.radar"][i] and abs(r["leadOne.modelProb"][i] - rp.RP_MODEL_PROB) < 1e-5]
  assert len(two) == n and len(binds) > 20, (len(two), len(binds))
  assert min(g["plan"]["aTarget"]) < -2.5 and g["inputs"]["v_ego"][-1] < 0.5, "the car brakes hard behind the second car and stops"
  # AP1 marks a radar-only leadOne (radar priority) while the camera is late; Pre-AP does not
  assert bool(radar_marked) == marked, len(radar_marked)
  if marked:
    assert set(binds) & set(radar_marked), "the second car is the binding one while the first is a radar priority lead"


# ---------------------------------------------------------------- a stalk tap and a cruise or gas change on the same tick

def _transitions(g):
  s = g["ctrl"]["loc_state"]
  return [f for f in range(1, len(s)) if s[f] != s[f - 1]]


SAME_TICK = {   # name -> (window field, edge index of the window, stalk kind)
  "tap_with_gas_release_same_tick": ("gas", 1, "accel"),
  "tap_with_gas_start_same_tick": ("gas", 0, "accel"),
  "tap_with_cruise_engage_same_tick": ("cruise_off", 1, "accel"),
  "tap_with_cruise_disengage_same_tick": ("cruise_off", 0, "accel"),
  "resume_with_cruise_engage_same_tick": ("cruise_off", 1, "resume"),
}


@pytest.mark.parametrize("suffix", THREE)
@pytest.mark.parametrize("name", list(SAME_TICK))
def test_tap_and_state_change_land_on_the_same_tick(name, suffix):
  field, edge, kind = SAME_TICK[name]
  sc = SC[name + suffix]
  win = getattr(sc, field)[0]
  (t0, t1, k) = sc.stalk[0]
  assert k == kind and t0 == win[edge], (win, sc.stalk)   # the tap starts exactly on the state change
  tick = tick_of(t0)
  g = golden(name + suffix)
  assert K * tick in _transitions(g), (tick, _transitions(g))   # LongControl changes state in the first frame of that very tick
  if field == "cruise_off" and kind == "accel" and suffix != "_preap":   # Pre-AP's set speed does not move with the tap
    vc = g["bp"]["vCruise"]
    # On alpha the accel tap moved the set speed on the tick cruise engaged or disengaged. On 1.0 (and on the 29cc08ce base, same
    # golden digest) a tap on the same tick as a cruise engage or disengage does not move the set speed at all.
    assert all(v == vc[0] for v in vc), "on 1.0 the tap on the cruise state change does not move the set speed"


# ---------------------------------------------------------------- -1.0 slew crossings, reset and engage ticks

def _crossings(ticks):
  down = up = 0
  prev = None
  for t in ticks:
    arb = t.get("arb")
    if arb is None or arb["comfort_raw"] is None:
      prev = None
      continue
    now = arb["comfort_raw"] <= BYPASS_ACCEL
    if prev is not None and now != prev:
      down, up = down + now, up + (not now)
    prev = now
  return down, up


@pytest.mark.parametrize("name", ["slew_cross_tight_curve", "slew_cross_tight_curve_x", "slew_cross_tight_curve_preap",
                                  "slew_cross_curve_above_set", "slew_cross_curve_above_set_x", "slew_cross_curve_above_set_preap"])
def test_comfort_request_crosses_the_bypass_in_both_directions(name):
  sc = SC[name]
  if "tight_curve" in name:
    # 1.0 ships Curve Speed Control off by default (alpha ships it on); the tight-curve crossing needs it on
    sc = replace(sc, params=tuple(p for p in sc.params if p[0] != "CurveSpeedController") + (("CurveSpeedController", "1"),))
  _, ticks = P.run_probed(sc)
  down, up = _crossings(ticks)
  assert down >= 1 and up >= 1, (down, up)
  assert any(t["arb"]["bypass"] for t in ticks if t.get("arb")) and any(t["arb"] and not t["arb"]["bypass"] for t in ticks if t.get("arb"))


ENGAGE = {"engage_with_lead_ahead": (0, 40), "disengage_reengage_lead_braking": (80, 140)}   # reset tick block [first, end)


@pytest.mark.parametrize("suffix", THREE)
@pytest.mark.parametrize("name", list(ENGAGE))
def test_reset_ticks_and_the_engage_tick(name, suffix):
  first, end = ENGAGE[name]
  _, ticks = P.run_probed(SC[name + suffix])
  reset = [t["tick"] for t in ticks if t["reset"]]
  if first > 0:
    assert reset[0] == 0, "the very first tick is a reset tick too (nothing engaged yet)"
    reset = reset[1:]
  # one contiguous block of reset ticks: the planner is held off while cruise is off and the first tick after is a normal one
  assert reset == list(range(reset[0], reset[-1] + 1)), reset
  assert first <= reset[0] <= first + 1 and end <= reset[-1] + 1 <= end + 2, (reset[0], reset[-1])
  assert all(not t["reset"] for t in ticks[reset[-1] + 1:]) and len(ticks) > reset[-1] + 20
  for t in ticks:
    if t.get("arb") is not None and t["arb"]["comfort_raw"] is not None:
      assert t["arb"]["reset"] == t["reset"], t["tick"]   # the arbiter sees exactly the planner's reset flag


# ---------------------------------------------------------------- Experimental Mode

@pytest.mark.parametrize("suffix", THREE)
def test_experimental_toggle_window(suffix):
  g = golden("experimental_toggle_lead_brake" + suffix)
  on = [i for i, e in enumerate(g["bp"]["experimentalMode"]) if e]
  # On alpha the recorded bogpilotPlan experimental flag followed the 5-11 s window. On 1.0 automatic speed keeps the model
  # candidate on for the whole run, so the recorded flag is on at every tick (same on the 29cc08ce base).
  assert on == list(range(g["ticks"])), (on[:1], on[-1:])


@pytest.mark.parametrize("name", ["experimental_cut_in", "experimental_lead_brake_minus3", "experimental_curve_above_set",
                                  "experimental_red_light_force_stop"])
@pytest.mark.parametrize("suffix", THREE)
def test_experimental_scenarios_are_experimental_throughout(name, suffix):
  assert all(golden(name + suffix)["bp"]["experimentalMode"])


# ---------------------------------------------------------------- radar tracks the camera does not confirm

def test_a_track_that_keeps_its_range_while_the_ego_speeds_up():
  # a car seen by camera and radar that stays 35 m ahead whatever the ego does. AP1 trusts the radar track throughout (and the
  # ego, held by it, does not speed up). On alpha, Pre-AP's stuck-track filter dropped the radar track after its 5 s window (the
  # lead then came from the camera alone) and the ego sped up. On 1.0 (and on the 29cc08ce base) Pre-AP keeps the radar track for
  # the whole run and the ego does not speed up either.
  for suffix in ("", "_x"):
    g = golden("ghost_track_while_speeding_up" + suffix)
    r = g["radar"]
    assert all(r["leadOne.present"]) and all(r["leadOne.radar"])
    assert max(g["inputs"]["v_ego"]) < 10.1
  for name in ("ghost_track_while_speeding_up_preap", "ghost_track_while_speeding_up_preap_uncal", "preap_ghost_track_radar_retrofit"):
    g = golden(name)
    r, v = g["radar"], g["inputs"]["v_ego"]
    backed = [i for i, (p, b) in enumerate(zip(r["leadOne.present"], r["leadOne.radar"], strict=True)) if p and b]
    assert all(r["leadOne.present"]), "the camera keeps the lead after the radar track is dropped"
    assert backed == list(range(g["ticks"])), (backed[:1], backed[-1:], len(backed))
    assert max(v) < 10.1, "the ego does not speed up while the radar track is kept"


def test_a_stopped_car_only_the_radar_sees():
  # AP1's low-speed lead override takes the radar-only stopped car 15 m ahead of a car creeping at 1.5 m/s and the car stops short of
  # it. Pre-AP has the override off and (camera only trust) never sees it. On alpha it drove on through the stopped car's position; on
  # 1.0 (and on the 29cc08ce base) it still never reports the lead, but slows from 1.5 m/s to about 0.15 m/s and ends about 10 m in,
  # short of the stopped car's position.
  for suffix in ("", "_x"):
    g = golden("stopped_lead_radar_only" + suffix)
    assert all(g["radar"]["leadOne.present"]) and g["inputs"]["v_ego"][-1] == 0.0 and g["inputs"]["ego_s"][-1] < 15.0
  for suffix in ("_preap", "_preap_uncal"):
    g = golden("stopped_lead_radar_only" + suffix)
    assert not any(g["radar"]["leadOne.present"]) and g["inputs"]["v_ego"][-1] < 0.3 and g["inputs"]["ego_s"][-1] < 15.0


# ---------------------------------------------------------------- experimental_stop_and_go: the synthetic model, not the code

@pytest.mark.parametrize("suffix", THREE)
def test_experimental_stop_and_go_stays_stopped_only_because_the_synthetic_model_never_plans_a_launch(suffix):
  # same scenario, the car in front pulls away at 10 s. The plain synthetic model holds the current speed (0 m/s), so Experimental
  # Mode, which follows the model's plan, has nothing to follow and the car stays stopped. With a model that plans the pull-away
  # (model_launch) the very same code accelerates: it asks for the model's 1.0 m/s^2 and the car drives off.
  stuck, launch = golden("experimental_stop_and_go" + suffix), golden("experimental_stop_and_go_model_launch" + suffix)
  assert SC["experimental_stop_and_go_model_launch" + suffix].model_launch and not SC["experimental_stop_and_go" + suffix].model_launch
  late = slice(tick_of(14.0), None)
  assert stuck["inputs"]["v_ego"][-1] == 0.0 and max(stuck["plan"]["aTarget"][late]) <= 0.0
  assert launch["inputs"]["v_ego"][-1] > 8.0
  assert sum(a == pytest.approx(1.0) for a in launch["plan"]["aTarget"][late]) > 100, "the plan follows the model's launch request"
  assert set(launch["plan"]["source"][late]) <= {0, 1, 4}
