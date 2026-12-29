"""Per-tick record of the four longitudinal control stages: who took part and who won.

Stages (the target layering): speed target, accel limits, arbitration, lead selection. Each stage keeps ONE StageRecord object,
rewritten in place every tick (the pattern CurveArbiter.last uses): `contributors` maps every contributor name to its value this
tick, None when it does not take part; `winner` names the contributor that set the stage output and `value` is that output.
Nothing here changes a control value: the records are read from values the planner and radard already computed.

On device the only output is a cloudlog event (EVENT) when a stage's winner changes, at most once per LOG_INTERVAL_NS per stage; a
change inside the interval is reported by the next event once the interval has passed (if the winner still differs). No file, no
cereal field, no Params read. The time base is the modelV2 logMonoTime the planner and radard already read.

Winner rules (also the contract test_arbitration_record_complete.py checks):
  speed_target    force_decel if set; else force_stop if its target is below the set speed; else slc while the Speed Limit
                  Controller is on; else tap_latch when the stalk set (tap latch / engage set) differs from the car's set; else
                  driver_set. value = the cruise target the cruise accel is computed from.
  accel_limits    rp_inhibit if the radar priority inhibit lowered the cruise accel; else curve_cap if the curve cap lowered it;
                  else jerk_low / jerk_high if the jerk clip moved it; else the binding max (max_stock or max_profile, then
                  max_turn, then max_throttle, the last one that lowered it) when the speed error is above it; else floor when the
                  speed error is below the floor; else speed_error. value = the stored cruise accel (self.a_cruise).
  arbitration     the min() winner. Without the curve arbiter: argmin over (mpc, cruise, e2e, curve) in that order (the order of
                  the planner's candidate list; the first of equal values wins). With the curve arbiter (CSC cars): argmin over
                  (mpc, e2e, comfort) in that order, comfort being min(cruise, curve) after the comfort slew, named cruise or curve
                  as CurveArbiter names it. value = the arbitrated accel before the add-only transforms; extra holds the comfort
                  values, each add-only transform's output, the final (clipped) output and final_by, the last transform that
                  changed it (or the winner).
  lead_selection  the last selection layer that replaced leadOne, in radard order: stock, human_lane_change, radar_only,
                  glitch_filter, radar_priority, vision_restore; none when no lead is present. stopped_offset is a transform of
                  the selected lead (recorded, never a winner). value = the published leadOne dRel, None without a lead.
"""
from __future__ import annotations

import math

from openpilot.common.swaglog import cloudlog

EVENT = "ctrl_stage_winner"
LOG_INTERVAL_NS = 1_000_000_000

SPEED_TARGET = ("driver_set", "slc", "tap_latch", "force_decel", "force_stop")
ACCEL_LIMITS = ("max_stock", "max_profile", "max_turn", "max_throttle", "floor", "speed_error", "jerk_low", "jerk_high",
                "curve_cap", "rp_inhibit")
ACCEL_LIMITS_EXTRA = ("limited",)   # get_cruise_accel's output (after the jerk clip, before the curve cap and the inhibit)
ARBITRATION = ("mpc", "settle", "cruise", "e2e", "curve", "regen", "lead_cap")
ARBITRATION_EXTRA = ("comfort_raw", "comfort", "should_stop_raw", "should_stop", "comfort_regen",
                     "final", "final_by")
LEAD_SELECTION = ("stock", "human_lane_change", "radar_only", "glitch_filter", "far_hold", "radar_priority", "vision_restore",
                  "stopped_gate", "stopped_offset")
LEAD_WINNERS = LEAD_SELECTION[:-1]
POST_TRANSFORMS = ("comfort_regen",)


def _num(v):
  try:
    v = float(v)
  except (TypeError, ValueError):
    return None
  return v if math.isfinite(v) else None


class StageRecord:
  __slots__ = ("stage", "contributors", "extra", "winner", "value", "_logged", "_log_ns")

  def __init__(self, stage: str, names, extra=()):
    self.stage = stage
    self.contributors = dict.fromkeys(names)
    self.extra = dict.fromkeys(extra)
    self.winner = None
    self.value = None
    self._logged = None
    self._log_ns = None

  def clear(self):
    for k in self.contributors:
      self.contributors[k] = None
    for k in self.extra:
      self.extra[k] = None

  def close(self, winner, value, mono_ns):
    self.winner = winner
    self.value = value
    if winner != self._logged and mono_ns is not None and (self._log_ns is None or mono_ns - self._log_ns >= LOG_INTERVAL_NS):
      self._logged = winner
      self._log_ns = mono_ns
      try:
        cloudlog.event(EVENT, stage=self.stage, winner=winner, value=_num(value),
                       contributors={k: _num(v) for k, v in self.contributors.items() if v is not None})
      except Exception:
        pass


# ---------------------------------------------------------------- winner rules (pure)

def speed_target_winner(c):
  if c["force_decel"] is not None:
    return "force_decel", c["force_decel"]
  if c["slc"] is not None:
    v_set, name = c["slc"], "slc"
  elif c["tap_latch"] is not None:
    v_set, name = c["tap_latch"], "tap_latch"
  else:
    v_set, name = c["driver_set"], "driver_set"
  if c["force_stop"] is not None and c["force_stop"] < v_set:
    return "force_stop", c["force_stop"]
  return name, v_set


def accel_limits_winner(c, a_out):
  if c["rp_inhibit"] is not None:
    return "rp_inhibit", a_out
  if c["curve_cap"] is not None:
    return "curve_cap", a_out
  base = "max_profile" if c["max_profile"] is not None else "max_stock"
  binder, a_max = base, c[base]
  for name in ("max_turn", "max_throttle"):
    if c[name] is not None and c[name] < a_max:
      binder, a_max = name, c[name]
  target = min(max(c["speed_error"], c["floor"]), a_max)
  if target < c["jerk_low"]:
    return "jerk_low", a_out
  if target > c["jerk_high"]:
    return "jerk_high", a_out
  if c["speed_error"] > a_max:
    return binder, a_out
  if c["speed_error"] < c["floor"]:
    return "floor", a_out
  return "speed_error", a_out


def arbitration_winner_plain(c):
  """min() over the planner's candidate list order: mpc, cruise, e2e, curve (absent = None); the first of equal values wins."""
  winner, best = None, math.inf
  for name in ARBITRATION:
    v = c[name]
    if v is not None and v < best:
      winner, best = name, v
  return winner, best


class PlannerRecords:
  """The planner's three stage records, filled once per planner update after the output is final."""

  def __init__(self):
    self.speed_target = StageRecord("speed_target", SPEED_TARGET)
    self.accel_limits = StageRecord("accel_limits", ACCEL_LIMITS, ACCEL_LIMITS_EXTRA)
    self.arbitration = StageRecord("arbitration", ARBITRATION, ARBITRATION_EXTRA)
    self.enabled = True

  def disable(self):
    self.enabled = False
    cloudlog.exception("control stage record failed; recording off for this drive")


def record_speed_target(rec: StageRecord, *, v_driver, force_decel, v_sc_in, v_sc_out, slc_active, v_set, v_control, mono_ns):
  c = rec.contributors
  rec.clear()
  c["driver_set"] = v_driver
  if force_decel:
    c["force_decel"] = 0.0
  if slc_active:
    c["slc"] = v_sc_out
  elif v_sc_out != v_sc_in:
    c["tap_latch"] = v_sc_out
  if v_control < v_set:
    c["force_stop"] = v_control
  winner, value = speed_target_winner(c)
  rec.close(winner, value, mono_ns)


def record_arbitration(rec: StageRecord, *, a_mpc, a_settle=None, a_cruise, a_e2e, a_curve, a_regen_cand=None,
                       a_lead_cap=None, arbiter_last=None, a_arb, should_stop_raw, should_stop,
                       a_comfort_regen, a_final, mono_ns):
  c, x = rec.contributors, rec.extra
  rec.clear()
  c["mpc"] = a_mpc
  c["settle"] = a_settle
  c["cruise"] = a_cruise
  c["e2e"] = a_e2e
  c["curve"] = a_curve
  c["regen"] = a_regen_cand
  c["lead_cap"] = a_lead_cap
  if arbiter_last is not None:
    winner = arbiter_last.get("winner")
    x["comfort_raw"] = arbiter_last.get("comfort_raw")
    x["comfort"] = arbiter_last.get("comfort")
  else:
    winner, _ = arbitration_winner_plain(c)
  x["should_stop_raw"] = should_stop_raw
  x["should_stop"] = should_stop
  final_by, prev = winner, a_arb
  for name, v in zip(POST_TRANSFORMS, (a_comfort_regen,), strict=True):
    x[name] = v
    if v != prev:
      final_by = name
    prev = v
  if a_final != prev:
    final_by = "clip"
  x["final"] = a_final
  x["final_by"] = final_by
  rec.close(winner, a_arb, mono_ns)


class LeadRecord:
  """radard's lead selection record: begin(), layer(name, lead) for each layer that replaced leadOne, then end(). Never raises:
  any error turns the record off for the drive (radard's own lead selection is never touched)."""

  def __init__(self):
    self.rec = StageRecord("lead_selection", LEAD_SELECTION)
    self.enabled = True
    self._winner = None

  def begin(self):
    if self.enabled:
      self.rec.clear()
      self._winner = None

  def layer(self, name, lead):
    if not self.enabled:
      return
    try:
      self.rec.contributors[name] = float(lead.dRel) if lead.present else None
      if name in LEAD_WINNERS:
        self._winner = name
    except Exception:
      self.disable()

  def end(self, lead, offset_applied, mono_ns):
    if not self.enabled:
      return
    try:
      present = bool(lead.present)
      value = float(lead.dRel) if present else None
      if offset_applied and present:
        self.rec.contributors["stopped_offset"] = value
      self.rec.close(self._winner if present else "none", value, mono_ns)
    except Exception:
      self.disable()

  def disable(self):
    self.enabled = False
    cloudlog.exception("radard: lead selection record failed; recording off for this drive")
