"""I1 (control-layering spec): the final plan accel is never above the brake-class candidates, every planner tick.

  a_out <= max(ACCEL_MIN, min(a_mpc after the radar-priority cap, a_e2e if experimental, a_curve if active))

With lowest-wins plain_min arbitration (CurveArbiter removed in step 1), every candidate (mpc, e2e, curve, cruise) is
unslewed: only the ACCEL_MIN clip (exception i) and cap_lead_decel for a marked radar-priority lead (exception iii) can
sit above raw candidate values. Runs across the full property corpus (golden scenarios plus Hypothesis-drawn set).
"""
from types import SimpleNamespace as NS

import pytest

from opendbc.car.interfaces import ACCEL_MIN
from openpilot.selfdrive.controls.lib.radar_priority import RP_DECEL_CAP, RP_MODEL_PROB, cap_lead_decel
from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P

P.require_hypothesis()

TOL = 1e-9


def _scan():
  rows, counts = [], {"ticks": 0, "clip": 0, "rp_cap": 0, "reset": 0, "curve_active": 0, "original_strict_violations": 0}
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
      if t["mpc"] > t["mpc_raw"] + TOL and t["final"] > t["mpc_raw"] + TOL:
        counts["rp_cap"] += 1
      if t["reset"]:
        counts["reset"] += 1
      if t["a_curve"] is not None:
        counts["curve_active"] += 1
      full = min([t["mpc_raw"]] + ([t["e2e"]] if t["experimental"] else []) + ([t["a_curve"]] if t["a_curve"] is not None else []))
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
  assert not rows, f"{len(rows)} ticks above the brake-class bound, first {rows[:5]}"


def test_i1_exception_i_clip_only_raises_to_accel_min():
  for sc in P.property_corpus():
    _, ticks = P.run_probed(sc)
    for t in ticks:
      assert t["final"] >= ACCEL_MIN - TOL, (sc.name, t["tick"], t["final"])
      if P.brake_bound(t) < ACCEL_MIN:
        assert t["final"] == pytest.approx(ACCEL_MIN, abs=1e-12), (sc.name, t["tick"], t["final"])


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
