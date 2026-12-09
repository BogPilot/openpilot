"""I3 (control-layering spec, step 2): comfort slew bounds.

When comfort_raw > BYPASS_ACCEL the comfort value moves at most COMFORT_JERK_DOWN*dt (5.0) down and COMFORT_JERK_UP*dt (1.2) up per
planner tick, dt being the ModelClock dt the arbiter used. Bypass ticks (comfort_raw <= BYPASS_ACCEL), reset ticks and the first
tick (the state is seeded from the raw value) are not slew ticks; they are counted.
Runs on today's code through the step 0 harness closed loop (golden scenarios plus a fixed Hypothesis-drawn set).
"""
import pytest

pytest.importorskip("hypothesis")

from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import COMFORT_JERK_DOWN, COMFORT_JERK_UP
from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P

TOL = 1e-9


def _scan(above_set_base):
  """Slew ticks outside the bounds. above_set_base: measure from min(previous comfort, 0) on above_set ticks (the arbiter drops
  positive comfort before the slew when the car is above the set speed); False measures from the previous comfort as I3 says."""
  bad, counts = [], {"slew": 0, "bypass": 0, "seed": 0, "above_set_drop": 0}
  for sc in P.property_corpus():
    _, ticks = P.run_probed(sc)
    for t in ticks:
      arb = t.get("arb")
      if arb is None or arb["comfort_raw"] is None:
        continue
      if arb["reset"] or not arb["initialized_before"]:
        counts["seed"] += 1
        continue
      if arb["bypass"]:
        counts["bypass"] += 1
        continue
      counts["slew"] += 1
      base = arb["prev"]
      if arb["above_set"] and base > 0.0:
        counts["above_set_drop"] += 1
        if above_set_base:
          base = 0.0
      d, dt = arb["comfort"] - base, arb["dt"]
      if d < -COMFORT_JERK_DOWN * dt - TOL or d > COMFORT_JERK_UP * dt + TOL:
        bad.append({"scenario": sc.name, "tick": t["tick"], "delta": d, "dt": dt, "rate": d / dt, "prev": arb["prev"], "raw": arb["comfort_raw"],
                        "comfort": arb["comfort"], "above_set": arb["above_set"]})
  return bad, counts


@pytest.mark.xfail(strict=True, raises=P.PropertyFailed, reason=(
  "finding on today's code: on an above-set tick CurveArbiter first drops a positive comfort state to 0 " +
  "(ap1_curve_arbitration.py, 'if above_set: self.comfort = min(self.comfort, 0.0)'), then slews, so comfort can fall faster " +
  "than 5.0 m/s^3. Worst in the corpus: red_light_force_stop_cruising tick 2, comfort +0.954 -> -0.009 m/s^2 in one 0.05 s " +
  "tick (-0.963, i.e. -19.3 m/s^3 against the -5.0 bound). I3 needs this as a named exception"))
def test_i3_comfort_slew_within_bounds_strict():
  bad, counts = _scan(above_set_base=False)
  P.report("I3 strict", [f"counts={counts} violations={len(bad)}"] + [str(b) for b in bad[:10]])
  if bad:
    worst = min(bad, key=lambda b: b["rate"])
    assert worst["scenario"] == "red_light_force_stop_cruising" and worst["tick"] == 2, worst
    assert worst["delta"] == pytest.approx(-0.963, abs=0.005), worst
    assert all(b["above_set"] and b["prev"] > 0.0 and b["delta"] < 0.0 for b in bad), bad   # every violation is the above-set drop
    raise P.PropertyFailed(f"{len(bad)} slew ticks outside the bounds; worst {worst}")


def test_i3_comfort_slew_within_bounds_with_above_set_drop_named():
  bad, counts = _scan(above_set_base=True)
  P.report("I3 with the above-set drop as a named exception", [f"counts={counts}"])
  assert counts["slew"] > 1000 and counts["bypass"] > 0 and counts["seed"] > 0
  assert not bad, f"{len(bad)} slew ticks outside the bounds, first {bad[:5]}"
