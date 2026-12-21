"""I3 (control-layering spec, step 2): comfort slew bounds.

When comfort_raw > BYPASS_ACCEL the comfort value moves at most COMFORT_JERK_DOWN*dt (5.0) down and COMFORT_JERK_UP*dt (1.2) up per
planner tick, dt being the ModelClock dt the arbiter used. Bypass ticks (comfort_raw <= BYPASS_ACCEL), reset ticks and the first
tick (the state is seeded from the raw value) are not slew ticks; they are counted.
Runs on today's code through the step 0 harness closed loop (golden scenarios plus a fixed Hypothesis-drawn set).
"""
import pytest

from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import COMFORT_JERK_DOWN, COMFORT_JERK_UP
from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P

P.require_hypothesis()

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


def test_i3_comfort_slew_within_bounds_strict():
  # The above-set drop to 0 is gone (smooth tap-down ramp): comfort now slews from its previous value on above-set ticks too,
  # so I3 holds without a named exception.
  bad, counts = _scan(above_set_base=False)
  P.report("I3 strict", [f"counts={counts} violations={len(bad)}"] + [str(b) for b in bad[:10]])
  assert counts["slew"] > 1000 and counts["above_set_drop"] > 0, counts
  assert not bad, f"{len(bad)} slew ticks outside the bounds, first {bad[:5]}"


def test_i3_comfort_slew_within_bounds_with_above_set_drop_named():
  # Kept under its old name; above_set ticks are now measured from the previous comfort like every other tick.
  bad, counts = _scan(above_set_base=False)
  P.report("I3 including above-set ticks, measured from the previous comfort", [f"counts={counts}"])
  assert counts["slew"] > 1000 and counts["bypass"] > 0 and counts["seed"] > 0
  assert not bad, f"{len(bad)} slew ticks outside the bounds, first {bad[:5]}"
