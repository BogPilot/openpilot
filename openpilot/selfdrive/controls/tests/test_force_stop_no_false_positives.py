"""Force Stops must not act where nothing is there to stop for (control-layering spec, step 9 gate), measured on today's code.

Each scenario runs with Force Stops on and no lead and no stop line. The synthetic model reports a plan that ends short for a while
(a stop point d metres ahead, d fixed) as the car passes a place on the road; in the real world a hill crest, a bend, an overhead
gantry or sign and a rail crossing are where a camera model can do this. Nothing is really there, so the car must keep going.
"Fired" = the force stop flag went up on any planner tick. Three cars (AP1 Model S, AP1 Model X, Pre-AP real pedal chain), Pre-AP
with the calibrated pedal.

  short artifacts, up to about 1.25 s: do not fire (the 1 s confirmation absorbs them) - a normal test, pinned
  long artifacts (a crest 80 m / 4 s, a gantry 45 m / 3 s, a rail crossing 40 m / 4 s) and the bend: fire today - xfail(strict)

Only the model's plan is invented; the scenario's road, lead and speed are ordinary, so this is a replay of the trigger, not of the
cars' braking (the bend scenario also has a real curve, so its slow-down is partly the curve).
"""
import functools

import pytest

from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P
from openpilot.selfdrive.controls.tests import golden_replay_harness as H

SUFFIX = {"S": "", "X": "_x", "PREAP": "_preap"}
# name -> (artifact, flag ticks today on AP1 (S and X, identical), flag ticks today on Pre-AP)
FIRES = {
  "nostop_crest_20ms": ("crest, 30 m for 1.5 s", 1, 1),
  "nostop_curve_20ms": ("bend with a real curve, 35 m for 1.8 s", 16, 16),   # C^0 smooth CSC approach: 15 -> 16 ticks (matches Pre-AP)
  "nostop_crest_long_20ms": ("crest, 80 m for 4 s", 51, 52),
  "nostop_gantry_long_15ms": ("overhead gantry, 45 m for 3 s", 30, 32),
  "nostop_rail_crossing_long_10ms": ("rail crossing, 40 m for 4 s", 54, 54),
}
QUIET = {
  "nostop_crest_short_20ms": "crest, 12 m for 0.6 s",
  "nostop_gantry_25ms": "overhead gantry, 15 m for 0.6 s at 56 mph",
  "nostop_gantry_slow_12ms": "overhead gantry, 15 m for 1.25 s at 27 mph",
  "nostop_rail_crossing_15ms": "rail crossing, 45 m for 3 s at 34 mph",
}


@functools.cache
def measure(name, car):
  sc = H.SCENARIOS[name + SUFFIX[car]]
  assert sc.params == P.FORCE_STOP_PARAMS and not sc.cars and sc.stop_line is None and sc.phantom_stops
  probe = P.Probe()
  r = P.run_loop(sc, probe=probe, stop_hold_s=8.0)
  flags = [t["forcing_stop"] for t in probe.ticks]
  return {"name": name, "car": car, "flag_ticks": sum(flags), "first": next((i for i, f in enumerate(flags) if f), None),
          "stopped": r.ended == "stopped", "v0": sc.v0, "min_v": min(r.v), "min_a": min(r.a_target)}


def _line(m):
  fired = f"FIRED on {m['flag_ticks']} ticks from tick {m['first']}" if m["flag_ticks"] else "never"
  state = "STOPPED" if m["stopped"] else "kept driving"
  return (f"{m['car']:5s} {m['name']}: force stop {fired}, lowest speed {m['min_v']:.1f} of {m['v0']:.1f} m/s, {state}, " +
          f"peak planner decel {-m['min_a']:.2f} m/s^2")


@pytest.mark.parametrize("car", list(SUFFIX))
@pytest.mark.parametrize("name", list(QUIET))
def test_short_artifacts_do_not_fire(name, car):
  m = measure(name, car)
  P.report(f"short artifact {QUIET[name]}", [_line(m)])
  assert m["flag_ticks"] == 0 and not m["stopped"], _line(m)
  assert m["min_v"] > m["v0"] - 0.2, _line(m)


@pytest.mark.xfail(strict=True, raises=P.PropertyFailed, reason=(
  "finding on today's code: with Force Stops on, nothing ahead and no line, a camera plan that ends short for 1.5 s or longer " +
  "raises the force stop flag: a 30 m crest at 45 mph (20 m/s) for 1 tick, a bend for 16 ticks, an 80 m crest for 51-52 ticks " +
  "(the car slows from 45 to 40 mph on AP1, to 35 mph on Pre-AP), a 45 m gantry at 34 mph for 30-32 ticks, a 40 m rail crossing at " +
  "22 mph for 54 ticks (the car slows to 14 mph on AP1, 12 mph on Pre-AP). None of these stops the car outright, because the " +
  "artifact ends first; AP1 Model S and Model X are identical"))
def test_no_false_positive_force_stop():
  ms = [measure(n, c) for n in {**FIRES, **QUIET} for c in SUFFIX]
  P.report("force stop on artifacts, all", [_line(m) for m in ms])
  fired = {(m["name"], m["car"]): m for m in ms if m["flag_ticks"]}
  if fired:
    assert {k[0] for k in fired} == set(FIRES), sorted(fired)
    for name, (_, ap1, preap) in FIRES.items():
      for car in SUFFIX:
        assert fired[(name, car)]["flag_ticks"] == (preap if car == "PREAP" else ap1), _line(fired[(name, car)])
    assert not any(m["stopped"] for m in ms)
    raise P.PropertyFailed(f"{len(fired)} of {len(ms)} artifact runs raised the force stop flag")
