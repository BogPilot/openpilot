"""I2 (control-layering spec, step 2): the layers after the arbitration point never raise accel, every planner tick.

  a_final <= max(ACCEL_MIN, a_arbiter)
  lead_accel_cap, shape_stop and comfort_regen each return min(input, own value); on any error each returns its input.
  StopHold changes should_stop only, never accel: the value that enters the add-only chain is exactly the arbiter output.
Runs on today's code through the step 0 harness closed loop (golden scenarios plus a fixed Hypothesis-drawn set).
"""
import pytest

pytest.importorskip("hypothesis")

from opendbc.car.interfaces import ACCEL_MIN
from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P

TOL = 1e-9
LAYERS = ("lead_accel_cap", "shape_stop", "comfort_regen")


def test_i2_post_arbiter_layers_never_raise_accel():
  bad, lowered, ticks_n = [], dict.fromkeys(LAYERS, 0), 0
  for sc in P.property_corpus():
    _, ticks = P.run_probed(sc)
    for t in ticks:
      ticks_n += 1
      names = [c[0] for c in t["chain"]]
      assert names == list(LAYERS), (sc.name, t["tick"], names)   # every layer ran once, in today's order
      prev = t["arb_out"]
      for name, a_in, a_out in t["chain"]:
        assert a_in == prev, (sc.name, t["tick"], name, a_in, prev)   # each layer is fed the previous layer's output
        if a_out > a_in + TOL:
          bad.append((sc.name, t["tick"], name, a_in, a_out))
        elif a_out < a_in - TOL:
          lowered[name] += 1
        prev = a_out
      if t["final"] > max(ACCEL_MIN, t["arb_out"]) + TOL:
        bad.append((sc.name, t["tick"], "final", t["arb_out"], t["final"]))
  P.report("I2 add-only", [f"ticks={ticks_n} ticks where a layer lowered accel: {lowered}"])
  assert not bad, f"{len(bad)} ticks where a post-arbiter layer raised accel, first {bad[:5]}"


def test_i2_stop_hold_never_changes_accel():
  checked = 0
  for sc in P.property_corpus():
    _, ticks = P.run_probed(sc)
    for t in ticks:
      if t.get("arb") is not None:
        assert t["arb_out"] == t["arb"]["out"], (sc.name, t["tick"], t["arb"]["out"], t["arb_out"])
        checked += 1
  assert checked > 0
