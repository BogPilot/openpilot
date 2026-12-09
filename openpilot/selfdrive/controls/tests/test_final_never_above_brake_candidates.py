"""I1 (control-layering spec, step 2): the final plan accel is never above the brake-class candidates, every planner tick.

  a_out <= max(ACCEL_MIN, min(a_mpc after the radar-priority cap, a_e2e if experimental, a_curve if comfort_raw <= BYPASS_ACCEL))

Cars without the curve arbiter (Pre-AP without a calibrated pedal) take a plain min(), so there the curve request is always brake
class. The four stated exceptions are each made explicit and counted:
  (i)   the clip to ACCEL_MIN raises a request below -3.5 (a_out sits above the raw bound on those ticks);
  (ii)  a curve request above the bypass is comfort class and may sit above a_out while the slew ramps;
  (iii) a_mpc is measured after cap_lead_decel, the one stage that raises accel on purpose (a marked radar-priority lead);
  (iv)  reset ticks seed the comfort state from the raw value.
Runs on today's code through the step 0 harness closed loop (golden scenarios plus a fixed Hypothesis-drawn set). Behavior is
not changed: the probe only records what each stage returns.
"""
import pytest

pytest.importorskip("hypothesis")

from types import SimpleNamespace as NS

from opendbc.car.interfaces import ACCEL_MIN
from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import BYPASS_ACCEL, COMFORT_JERK_DOWN, CurveArbiter
from openpilot.selfdrive.controls.lib.radar_priority import RP_DECEL_CAP, RP_MODEL_PROB, cap_lead_decel
from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P

TOL = 1e-9


def _scan():
  rows, counts = [], {"ticks": 0, "clip": 0, "curve_slew": 0, "rp_cap": 0, "reset": 0, "no_arbiter_ticks": 0, "original_strict_violations": 0}
  worst_strict = None
  for sc in P.property_corpus():
    _, ticks = P.run_probed(sc)
    for t in ticks:
      counts["ticks"] += 1
      bound = P.brake_bound(t)
      if t["final"] > max(ACCEL_MIN, bound) + TOL:
        rows.append((sc.name, t["tick"], t["final"], bound))
      if bound < ACCEL_MIN:
        counts["clip"] += 1
      arb = t.get("arb")
      if (arb is not None and t["a_curve"] < 0.0 and arb["comfort_raw"] is not None and arb["comfort_raw"] > BYPASS_ACCEL
          and t["final"] > t["a_curve"] + TOL):
        counts["curve_slew"] += 1
      if t["mpc"] > t["mpc_raw"] + TOL and t["final"] > t["mpc_raw"] + TOL:
        counts["rp_cap"] += 1
      if t["reset"]:
        counts["reset"] += 1
      if not t["has_arbiter"]:
        counts["no_arbiter_ticks"] += 1
      # the original single invariant (no exceptions): min(a_mpc before the cap, e2e, every curve request)
      full = min([t["mpc_raw"]] + ([t["e2e"]] if t["experimental"] else []) + ([t["a_curve"]] if t["a_curve"] < 0.0 else []))
      if t["final"] > max(ACCEL_MIN, full) + TOL:
        counts["original_strict_violations"] += 1
        d = t["final"] - full
        if worst_strict is None or d > worst_strict[0]:
          worst_strict = (d, sc.name, t["tick"])
  return rows, counts, worst_strict


def test_i1_final_never_above_brake_class_every_tick():
  rows, counts, worst_strict = _scan()
  P.report("I1 brake class", [f"scenarios={len(P.property_corpus())} counts={counts}",
                              f"original single invariant (no exceptions): worst {worst_strict}"])
  assert counts["ticks"] > 10000
  assert counts["clip"] > 0, "the corpus no longer reaches the ACCEL_MIN clip (exception i untested)"
  assert counts["no_arbiter_ticks"] > 0, "the corpus no longer covers the plain min() path"
  assert not rows, f"{len(rows)} ticks above the brake-class bound, first {rows[:5]}"


def test_i1_exception_i_clip_only_raises_to_accel_min():
  for sc in P.property_corpus():
    _, ticks = P.run_probed(sc)
    for t in ticks:
      assert t["final"] >= ACCEL_MIN - TOL, (sc.name, t["tick"], t["final"])
      if P.brake_bound(t) < ACCEL_MIN:
        assert t["final"] == pytest.approx(ACCEL_MIN, abs=1e-12), (sc.name, t["tick"], t["final"])


def test_i1_exception_ii_curve_above_bypass_is_slewed():
  # A curve request that appears above the bypass while the cruise request is positive is ramped, not applied at once: the
  # output sits above the curve request for a few ticks. At or below the bypass it is applied the same tick.
  dt = 0.05
  arb = CurveArbiter(dt)
  out, _, _ = arb.arbitrate([("mpc", 1.0), ("cruise", 0.8)], dt, reset=True)
  assert out == 0.8
  out, winner, rec = arb.arbitrate([("mpc", 1.0), ("cruise", 0.8), ("curve", -0.5)], dt, reset=False)
  assert not rec["bypass"] and winner == "curve"
  assert out == pytest.approx(0.8 - COMFORT_JERK_DOWN * dt) and out > -0.5   # above the curve request: exception (ii)
  above = 0
  while out > -0.5 + TOL:
    above += 1
    out, _, _ = arb.arbitrate([("mpc", 1.0), ("cruise", 0.8), ("curve", -0.5)], dt, reset=False)
  assert above == 5   # 0.8 -> -0.5 at 5 m/s^3 (0.25 per 50 ms tick): 5 ticks (0.25 s) above the curve request
  assert out == pytest.approx(-0.5)
  arb = CurveArbiter(dt)
  arb.arbitrate([("mpc", 1.0), ("cruise", 0.8)], dt, reset=True)
  out, _, rec = arb.arbitrate([("mpc", 1.0), ("cruise", 0.8), ("curve", BYPASS_ACCEL - 0.2)], dt, reset=False)
  assert rec["bypass"] and out == BYPASS_ACCEL - 0.2


def test_i1_exception_iii_rp_cap_raises_only_a_marked_lead():
  marked = NS(present=True, radar=True, modelProb=RP_MODEL_PROB)
  unmarked = NS(present=True, radar=True, modelProb=0.9)
  assert cap_lead_decel(-3.0, marked) == -RP_DECEL_CAP
  assert cap_lead_decel(-3.0, unmarked) == -3.0
  for a in (-0.5, 0.0, 1.0):
    assert cap_lead_decel(a, marked) == a
  for sc in P.property_corpus():
    _, ticks = P.run_probed(sc)
    for t in ticks:
      assert t["mpc"] >= t["mpc_raw"] - TOL, (sc.name, t["tick"])
      if t["mpc"] != t["mpc_raw"]:
        assert t["mpc"] == pytest.approx(-RP_DECEL_CAP), (sc.name, t["tick"], t["mpc_raw"], t["mpc"])


def test_i1_exception_iv_reset_ticks_seed_comfort_from_raw():
  seen = 0
  for sc in P.property_corpus():
    _, ticks = P.run_probed(sc)
    for t in ticks:
      arb = t.get("arb")
      if arb is not None and arb["comfort_raw"] is not None and (arb["reset"] or not arb["initialized_before"]):
        seen += 1
        assert arb["comfort"] == arb["comfort_raw"], (sc.name, t["tick"], arb)
  assert seen > 0
