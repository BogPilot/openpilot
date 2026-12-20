"""Step 1: the in-memory record of the four control stages is complete and names the right winner, every tick.

The planner and radard run closed loop on golden scenarios (golden_replay_harness); after each planner update the records are
checked against the values the stack actually used: every contributor is present (None when it does not take part), the
winner follows the rule documented in arbitration_record.py, the record objects are reused (no per-tick allocation) and the
cloudlog event fires only on a winner change, at most once per second per stage.
"""
import ast
import math
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

from openpilot.selfdrive.controls.lib import arbitration_record as ar
from dataclasses import replace

from openpilot.selfdrive.controls.tests.golden_replay_harness import SCENARIOS, run_scenario

COVERAGE = ("stopped_lead_50m_from_15ms", "stop_and_go", "cut_in", "lead_brake_minus3", "red_light_force_stop", "force_decel_15",
            "curve_above_set", "hlc_closer_inlane", "radar_priority_late_camera", "slc_override_then_tap", "tap_in_lat_only_gas_hold",
            "x_curve_above_set", "preap_curve_above_set_pedal_csc_off", "preap_stop_and_go", "experimental_stopped_lead_50m_from_15ms",
            "preap_uncal_stopped_lead_50m_from_15ms", "preap_uncal_experimental_stopped_lead_50m_from_15ms",
            "lead_brake_minus3_ap1_profile",
            # step 0 revised: leadTwo, same tick events, slew crossings, engage ticks, Experimental Mode, radar tracks, phantom stops
            "lead_two_braking", "lead_two_braking_x", "lead_two_braking_preap_radar", "slew_cross_tight_curve",
            "slew_cross_tight_curve_preap", "slew_cross_tight_curve_preap_uncal", "slew_cross_curve_above_set_x",
            "engage_with_lead_ahead", "disengage_reengage_lead_braking", "disengage_reengage_lead_braking_preap",
            "tap_with_cruise_engage_same_tick", "resume_with_cruise_engage_same_tick_preap", "tap_with_gas_start_same_tick_x",
            "experimental_cut_in", "experimental_toggle_lead_brake", "experimental_red_light_force_stop_x",
            "experimental_stop_and_go_model_launch", "ghost_track_while_speeding_up_preap", "stopped_lead_radar_only_x",
            "nostop_crest_long_20ms", "nostop_rail_crossing_long_10ms_preap")


class Checker:
  def __init__(self):
    self.ids = None
    self.winners = {s: set() for s in ("speed_target", "accel_limits", "arbitration", "lead_selection")}

  def __call__(self, tick, planner, rd, sm, lp):
    recs = planner.stage_records
    assert recs.enabled, "the planner record turned itself off"
    ids = (id(recs.speed_target), id(recs.speed_target.contributors), id(recs.accel_limits.contributors),
           id(recs.arbitration.contributors), id(recs.arbitration.extra), id(rd.lead_record.rec.contributors))
    assert self.ids in (None, ids), "the records must be reused in place"
    self.ids = ids
    self.speed_target(recs.speed_target)
    self.accel_limits(planner, recs.accel_limits, sm, recs.speed_target.value)
    self.arbitration(planner, recs.arbitration, lp)
    self.lead(rd)
    for name, rec in (("speed_target", recs.speed_target), ("accel_limits", recs.accel_limits),
                      ("arbitration", recs.arbitration), ("lead_selection", rd.lead_record.rec)):
      self.winners[name].add(rec.winner)

  @staticmethod
  def speed_target(rec):
    c = rec.contributors
    assert tuple(c) == ar.SPEED_TARGET
    assert c["driver_set"] is not None and rec.winner in ar.SPEED_TARGET
    assert c[rec.winner] == rec.value
    if c["force_decel"] is not None:
      assert rec.winner == "force_decel" and rec.value == 0.0
    elif c["force_stop"] is not None:
      assert rec.winner == "force_stop"
    elif c["slc"] is not None:
      assert rec.winner == "slc"
    elif c["tap_latch"] is not None:
      assert rec.winner == "tap_latch"
    else:
      assert rec.winner == "driver_set"

  @staticmethod
  def accel_limits(planner, rec, sm, v_control):
    from openpilot.selfdrive.controls.lib.ap1_planning import AP1_CRUISE_GAIN
    c = rec.contributors
    assert tuple(c) == ar.ACCEL_LIMITS
    assert (c["max_stock"] is None) != (c["max_profile"] is None)
    for k in ("floor", "speed_error", "jerk_low", "jerk_high"):
      assert c[k] is not None, k
    # the speed target record is the target the cruise accel was computed from
    v_ego = sm['carState'].vEgo
    gain = AP1_CRUISE_GAIN if planner.ap1_plan.active and not planner.experimental else 1.0
    expected = gain * (v_control - v_ego) if gain != 1.0 else v_control - v_ego
    assert c["speed_error"] == expected
    a_max = min(v for v in (c["max_stock"], c["max_profile"], c["max_turn"], c["max_throttle"]) if v is not None)
    limited = float(np.clip(np.clip(c["speed_error"], c["floor"], a_max), c["jerk_low"], c["jerk_high"]))
    assert limited == rec.extra["limited"], "the record reproduces get_cruise_accel exactly"
    assert rec.value == planner.a_cruise
    w = rec.winner
    if w in ("rp_inhibit", "curve_cap"):
      assert c[w] == rec.value
    elif w in ("jerk_low", "jerk_high"):
      assert limited == c[w]
    elif w.startswith("max_"):
      assert c[w] == a_max and limited == a_max
    elif w == "floor":
      assert limited == c["floor"]
    else:
      assert w == "speed_error" and limited == c["speed_error"]
    if w not in ("rp_inhibit", "curve_cap"):
      assert rec.value == limited

  @staticmethod
  def arbitration(planner, rec, lp):
    c, x = rec.contributors, rec.extra
    assert tuple(c) == ar.ARBITRATION and tuple(x) == ar.ARBITRATION_EXTRA
    assert c["mpc"] is not None and c["cruise"] == planner.a_cruise
    assert (c["e2e"] is not None) == planner.experimental
    assert (c["curve"] is not None) == (planner.curve_speed.a_curve < 0.0)
    if planner.arbiter is None:
      present = [(n, c[n]) for n in ar.ARBITRATION if c[n] is not None]
      best = min(v for _, v in present)
      assert rec.value == best and rec.winner == next(n for n, v in present if v == best)
      assert x["comfort"] is None
    else:
      pool = [(n, c[n]) for n in ("mpc", "e2e") if c[n] is not None] + [("comfort", x["comfort"])]
      best = min(v for _, v in pool)
      first = next(n for n, v in pool if v == best)
      assert rec.value == best
      assert rec.winner == first if first != "comfort" else rec.winner in ("cruise", "curve")
    assert x["final"] == float(planner.output_a_target) and np.float32(x["final"]) == np.float32(lp.aTarget)   # aTarget is float32
    assert x["should_stop"] == bool(lp.shouldStop)
    assert (x["final_by"] == rec.winner) == (x["final"] == rec.value)
    # the add-only transforms never raise the request
    assert x["lead_accel_cap"] <= rec.value and x["shape_stop"] <= x["lead_accel_cap"] and x["comfort_regen"] <= x["shape_stop"]

  @staticmethod
  def lead(rd):
    rec = rd.lead_record.rec
    assert rd.lead_record.enabled
    c = rec.contributors
    assert tuple(c) == ar.LEAD_SELECTION
    lead = rd.radar_state.leadOne
    if not lead.present:
      assert rec.winner == "none" and rec.value is None
      return
    assert rec.winner in ar.LEAD_WINNERS and rec.value == float(lead.dRel)
    if c["stopped_offset"] is None:
      assert c[rec.winner] == rec.value
    # no layer after the winner replaced leadOne
    later = ar.LEAD_WINNERS[ar.LEAD_WINNERS.index(rec.winner) + 1:]
    assert all(c[n] is None for n in later)


@pytest.mark.parametrize("name", COVERAGE)
def test_record_complete_and_winner_follows_the_rule(name):
  chk = Checker()
  run_scenario(SCENARIOS[name], observer=chk)
  assert chk.ids is not None


def test_scenarios_reach_the_main_winners():
  """The coverage set exercises the winners the rules distinguish (a rule never reached would be untested)."""
  seen = {k: set() for k in ("speed_target", "accel_limits", "arbitration", "lead_selection")}
  for name in COVERAGE:
    chk = Checker()
    run_scenario(SCENARIOS[name], observer=chk)
    for k in seen:
      seen[k] |= chk.winners[k]
    # 1.0 ships the Speed Limit Controller off by default (alpha ships it on), so run the set again with it on to reach the slc
    # winner (with SLC on the curve scenarios no longer reach the curve arbitration winner, hence both passes)
    chk = Checker()
    sc = SCENARIOS[name]
    sc = replace(sc, params=tuple(p for p in sc.params if p[0] != "SpeedLimitController") + (("SpeedLimitController", "1"),))
    run_scenario(sc, observer=chk)
    for k in seen:
      seen[k] |= chk.winners[k]
    # 1.0 also ships Curve Speed Control off by default, so a third pass turns it on (SLC left at its default) to reach the curve
    # arbitration winner
    chk = Checker()
    sc = SCENARIOS[name]
    sc = replace(sc, params=tuple(q for q in sc.params if q[0] != "CurveSpeedController") + (("CurveSpeedController", "1"),))
    run_scenario(sc, observer=chk)
    for k in seen:
      seen[k] |= chk.winners[k]
  assert {"driver_set", "force_decel", "force_stop", "slc"} <= seen["speed_target"], seen["speed_target"]
  assert {"mpc", "cruise", "curve"} <= seen["arbitration"], seen["arbitration"]
  assert {"stock", "none"} <= seen["lead_selection"], seen["lead_selection"]
  assert {"speed_error", "jerk_low", "jerk_high"} & seen["accel_limits"], seen["accel_limits"]


def test_winner_event_only_on_change_and_at_most_once_per_second():
  rec = ar.StageRecord("arbitration", ar.ARBITRATION)
  ns = 1_000_000_000
  with mock.patch.object(ar.cloudlog, "event") as event:
    rec.close("cruise", 0.1, 10 * ns)            # first winner: logged
    rec.close("cruise", 0.2, 10 * ns + ns // 20)  # same winner: not logged
    rec.close("mpc", -0.5, 10 * ns + ns // 2)     # change inside the second: not logged yet
    rec.close("mpc", -0.6, 11 * ns + ns // 10)    # a second later and still different from the last logged: logged
    rec.close("mpc", -0.6, 13 * ns)               # same as logged: not logged
    rec.close("cruise", 0.0, 13 * ns + 1)         # change, a second after the last event: logged
    rec.close("curve", -0.2, 13 * ns + 2)         # change inside the second: not logged
    rec.close("cruise", 0.0, 15 * ns)             # back to the logged winner: nothing to report
    rec.close("mpc", -0.1, 15 * ns + 1)           # change, two seconds after the last event: logged
    rec.close("curve", -0.3, 16 * ns)             # change inside the second: not logged
  winners = [c.kwargs["winner"] for c in event.call_args_list]
  assert winners == ["cruise", "mpc", "cruise", "mpc"], winners
  assert all(c.args == (ar.EVENT,) and c.kwargs["stage"] == "arbitration" for c in event.call_args_list)
  with mock.patch.object(ar.cloudlog, "event") as event:
    rec.close("e2e", -1.0, None)
  assert not event.called


def test_record_module_reads_nothing():
  """No file, Params, cereal or messaging access in the record module (in-memory only)."""
  src = Path(ar.__file__).read_text()
  tree = ast.parse(src)
  names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
  imports = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
  imports |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
  assert not names & {"open", "Params", "ParamStore", "write_text", "read_text", "messaging", "PubMaster", "SubMaster"}
  assert imports <= {"annotations", "__future__", "math", "cloudlog", "openpilot.common.swaglog"}, imports
  assert not math.isnan(ar.LOG_INTERVAL_NS) and ar.LOG_INTERVAL_NS == 1_000_000_000
