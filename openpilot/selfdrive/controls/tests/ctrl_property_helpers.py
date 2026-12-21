"""Shared probes and a closed loop for the control-layering property tests (step 2, Phase A, today's code).

Nothing here changes behavior. Probe wraps today's planner stages with pass-through spies (each returns exactly what the wrapped
code returns) and records one row per planner tick:
  mpc_raw / mpc      get_accel_from_plan before / after cap_lead_decel (the radar-priority cap)
  arb                CurveArbiter record (comfort_raw, comfort, bypass, dt, reset, above_set, the comfort state before the tick)
  arb_out            the arbitration output, i.e. what enters the add-only chain (lead_accel_cap, shape_stop, comfort_regen)
  chain              (name, in, out) for each add-only layer
  final              output_a_target after the ACCEL_MIN / ACCEL_MAX clip
  e2e, a_curve, a_cruise, experimental, reset, force stop state, published leadOne

run_probed() drives a golden_replay_harness scenario through H.run_scenario with the probe installed. run_loop() is the
same closed loop as H.run_scenario (radard, planner, LongControl, the AP1 CarController; Pre-AP: the real PreApCarController
on the harness's CarState double, the plant following its VirtualDAS jerk-limited accel while the pedal is commanding)
with two test-owned additions: the plant applies the CarParams longitudinalActuatorDelay as a pure delay before the
harness's first-order lag, and the run ends early once the car has stopped (or has driven through a stopped car). On the Pre-AP
regen plant (Scenario.plant "preap_regen" / "preap_regen_slow") the harness RegenPlant replaces both: its own measured 0.16 s command
delay, the speed-dependent regen ceiling (no friction brake) and its lag. The request itself is never limited.
"""
from __future__ import annotations

import contextlib
import functools
import math
from collections import deque
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

from openpilot.selfdrive.controls.tests import golden_replay_harness as H

TOL = 1e-9
FORCE_STOP_PARAMS = (("ForceStops", "1"), ("Phase3ForceStopsEnabled", "1"))
STOPPED_DISTANCE_FT = 10   # IncreasedStoppedDistance setting used for the non-zero offset runs (feet; 3.048 m)
STOPPED_DISTANCE_PARAMS = (("IncreasedStoppedDistance", str(STOPPED_DISTANCE_FT)), ("Phase3StoppedDistanceEnabled", "1"))
FT_TO_M = 0.3048


class Probe:
  def __init__(self):
    self.ticks = []
    self.cur = None

  @contextlib.contextmanager
  def install(self):
    from openpilot.selfdrive.car.cruise import V_CRUISE_UNSET
    from openpilot.selfdrive.controls.lib import longitudinal_planner as LP
    from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import CurveArbiter
    from openpilot.selfdrive.controls.lib.ap1_planning import Ap1Planning
    from openpilot.selfdrive.controls.lib.longcontrol import LongCtrlState
    probe = self
    o_update, o_cap = LP.LongitudinalPlanner.update, LP.cap_lead_decel
    o_arb, o_lead = CurveArbiter.arbitrate, LP.LongitudinalPlanner._apply_lead_accel_cap
    o_shape, o_regen = Ap1Planning.shape_stop, LP.LongitudinalPlanner._apply_comfort_regen

    def update(planner, sm):
      cs, car = sm['controlsState'], sm['carState']
      reset = (cs.longControlState == LongCtrlState.off) if planner.CP.openpilotLongitudinalControl else not sm['selfdriveState'].enabled
      lead = sm['radarState'].leadOne
      t = {"tick": len(probe.ticks), "reset": bool(reset or car.vCruise == V_CRUISE_UNSET), "e2e": float(sm['modelV2'].action.desiredAcceleration),
           "v_ego": float(car.vEgo), "has_arbiter": planner.arbiter is not None, "force_decel": bool(cs.forceDecel), "chain": [],
           "lead_present": bool(lead.present), "lead_dRel": float(lead.dRel), "lead_vRel": float(lead.vRel)}
      probe.cur = t
      try:
        o_update(planner, sm)
      finally:
        probe.cur = None
      fs = planner.force_stop_result
      t.update(final=float(planner.output_a_target), experimental=bool(planner.experimental), a_curve=float(planner.curve_speed.a_curve),
               a_cruise=float(planner.a_cruise), should_stop=bool(planner.output_should_stop),
               forcing_stop=bool(fs.forcing_stop) if fs is not None else False, v_target=float(fs.target) if fs is not None else math.nan)
      probe.ticks.append(t)

    def cap(a, lead, *args, **kwargs):
      out = o_cap(a, lead, *args, **kwargs)
      if probe.cur is not None:
        probe.cur.update(mpc_raw=float(a), mpc=float(out))
      return out

    def arbitrate(arb, candidates, dt, reset, ages=None, above_set=False):
      prev, init = float(arb.comfort), bool(arb.initialized)
      res = o_arb(arb, candidates, dt, reset, ages=ages, above_set=above_set)
      if probe.cur is not None:
        last = arb.last
        probe.cur["arb"] = {"prev": prev, "initialized_before": init, "reset": bool(reset), "above_set": bool(above_set),
                            "comfort_raw": last["comfort_raw"], "comfort": last["comfort"], "bypass": bool(last["bypass"]),
                            "dt": float(last["dt"]), "candidates": dict(last["candidates"]), "out": float(res[0]), "winner": res[1]}
      return res

    def lead_cap(planner, sm, a_target, *a, **k):
      out = o_lead(planner, sm, a_target, *a, **k)
      if probe.cur is not None:
        probe.cur["arb_out"] = float(a_target)
        probe.cur["chain"].append(("lead_accel_cap", float(a_target), float(out)))
      return out

    def shape(plan, sm, a_plan, enabled):
      out = o_shape(plan, sm, a_plan, enabled)
      if probe.cur is not None:
        probe.cur["chain"].append(("shape_stop", float(a_plan), float(out)))
      return out

    def regen(planner, sm, a_target, *a, **k):
      out = o_regen(planner, sm, a_target, *a, **k)
      if probe.cur is not None:
        probe.cur["chain"].append(("comfort_regen", float(a_target), float(out)))
      return out

    with contextlib.ExitStack() as es:
      es.enter_context(mock.patch.object(LP.LongitudinalPlanner, "update", update))
      es.enter_context(mock.patch.object(LP, "cap_lead_decel", cap))
      es.enter_context(mock.patch.object(CurveArbiter, "arbitrate", arbitrate))
      es.enter_context(mock.patch.object(LP.LongitudinalPlanner, "_apply_lead_accel_cap", lead_cap))
      es.enter_context(mock.patch.object(Ap1Planning, "shape_stop", shape))
      es.enter_context(mock.patch.object(LP.LongitudinalPlanner, "_apply_comfort_regen", regen))
      yield self


@functools.cache
def run_probed(sc: H.Scenario):
  """(harness record, probe ticks) for one scenario through the unmodified harness closed loop."""
  probe = Probe()
  with probe.install():
    rec = H.run_scenario(sc)
  assert len(probe.ticks) == rec["ticks"], (len(probe.ticks), rec["ticks"])
  for t, a in zip(probe.ticks, rec["plan"]["aTarget"], strict=True):
    assert float(np.float32(t["final"])) == a   # the probe saw exactly the published plan (aTarget is a float32 field)
  return rec, tuple(probe.ticks)


def brake_bound(t):
  """I1 brake-class bound for one tick: min(a_mpc after the RP cap, e2e if experimental, curve if brake class). Curve is brake
  class when the arbiter bypasses it (comfort_raw <= BYPASS_ACCEL) and always on cars without the arbiter (plain min())."""
  from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import BYPASS_ACCEL
  vals = [t["mpc"]]
  if t["experimental"]:
    vals.append(t["e2e"])
  if t["a_curve"] < 0.0:
    arb = t.get("arb")
    if not t["has_arbiter"] or (arb is not None and arb["comfort_raw"] is not None and arb["comfort_raw"] <= BYPASS_ACCEL):
      vals.append(t["a_curve"])
  return min(vals)


def run_loop(sc: H.Scenario, *, delay: float | None = None, max_seconds: float | None = None, stop_hold_s: float = 1.0,
             probe: Probe | None = None):
  """Closed loop as H.run_scenario plus a pure actuator delay (CarParams longitudinalActuatorDelay unless given). Ends when the
  car has been stopped for stop_hold_s, when it is 2 m past car 1 (drove through it), or at max_seconds (default sc.seconds).
  Returns per-frame and per-tick series; gap is the TRUE distance to car 1 (radar to rear bumper, the harness frame), never
  the published dRel."""
  from opendbc.car import structs
  from opendbc.car.tesla_ap1.carcontroller import CarController
  from opendbc.car.tesla_ap1.interface import CarInterface
  from opendbc.car.tesla_ap1.preap.carcontroller import PreApCarController
  from opendbc.car.tesla_ap1.tests.ap1_harness import decode
  from opendbc.car.tesla_ap1.values import DBC
  from openpilot.selfdrive.controls.lib.longcontrol import LongControl
  from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
  ctx = probe.install() if probe is not None else contextlib.nullcontext()
  out = NS(t=[], ego_s=[], v=[], a=[], gap=[], cc_accel=[], tick_t=[], a_target=[], should_stop=[], lead_present=[], lead_dRel=[],
           gap_tick=[], model_stop=[], ended="time", delay=None, requested=[], regen_floor=[])
  with ctx, H.hermetic(sc.params, sc.files) as env:
    CP = H.car_params(sc)
    plant = H.RegenPlant(sc.plant, sc.a0) if sc.plant != "ideal" else None
    assert plant is None or sc.car == "PREAP", "the regen plant is a Pre-AP plant"
    if plant is not None:
      assert delay is None, "the regen plant has its own measured delay"
      delay = H.PREAP_REGEN_DELAY
    delay = float(CP.longitudinalActuatorDelay) if delay is None else float(delay)
    out.delay = delay
    rd = H.make_radard(CP, env)
    planner = LongitudinalPlanner(CP, init_v=sc.v0, init_a=sc.a0)
    loc = LongControl(CP)
    ctl = pcs = None
    if sc.car == "PREAP":
      ctl = PreApCarController(DBC[CP.carFingerprint], CP)   # the real pedal chain: PreAPLongController, VirtualDAS, PedalAuthority
      pcs = H.PreApCS(sc.preap_pedal_live)
    else:
      ctl = CarController(DBC[CP.carFingerprint], CP)
      ctl.cluster = None
    world = H.World(sc)
    rd_sm = H.SM(['modelV2', 'carState', 'radarTracks'])
    pl_sm = H.SM(['carControl', 'carState', 'controlsState', 'vehicleParameters', 'radarState', 'modelV2', 'selfdriveState'])
    pm = H.FakePM()
    v, a, ego_s = sc.v0, sc.a0, 0.0
    pipe = deque([sc.a0] * max(int(round(delay / H.DT_CTRL)), 0)) if plant is None else deque()
    a_target, should_stop, fcw = 0.0, False, False
    n_frames = int(round((max_seconds if max_seconds is not None else sc.seconds) / H.DT_CTRL))
    FCW = structs.CarControl.HUDControl.VisualAlert.fcw
    stopped_for = 0.0
    lead_car = sc.cars[0].id if sc.cars else None
    for f in range(n_frames):
      t = f * H.DT_CTRL
      env.clock.t = H.T0 + t
      objs = world.objects(t, ego_s)
      gap = next((o[1] for o in objs if o[0].id == lead_car), math.nan)
      if f % H.CTRL_PER_TICK == 0:
        tick = f // H.CTRL_PER_TICK
        msgs = H.build_inputs(sc, t, ego_s, v, a, objs, loc.long_control_state, CP)
        mono = int(round((H.T0 + t) * 1e9))
        rd_sm.feed(msgs, mono, tick + 1)
        rd.update(rd_sm, msgs['radarTracks'], traffic_mode=False)
        msgs['radarState'] = rd.radar_state
        pl_sm.feed(msgs, mono, tick + 1)
        planner.update(pl_sm)
        planner.publish(pl_sm, pm)
        planner.publish_bogpilot_plan(pm)
        lp = pm.sent['longitudinalPlan'].longitudinalPlan
        a_target, should_stop, fcw = float(lp.aTarget), bool(lp.shouldStop), bool(lp.fcw)
        lead = rd.radar_state.leadOne
        v_cruise = float(pm.sent['bogpilotPlan'].bogpilotPlan.vCruise)
        out.tick_t.append(t)
        out.a_target.append(a_target)
        out.should_stop.append(should_stop)
        out.lead_present.append(bool(lead.present))
        out.lead_dRel.append(float(lead.dRel))
        out.gap_tick.append(gap)
        out.model_stop.append(float(msgs['modelV2'].acceleration.x[0]) < 0.0)   # the synthetic model reports a stop point
      gas = sc.window(sc.gas, t)
      long_active = gas is None
      lc_cs = NS(brakePressed=False, cruiseState=NS(standstill=False), aEgo=a, vEgo=v)
      if not long_active:
        loc.reset()
      accel = float(loc.update(long_active, lc_cs, a_target, should_stop, CarInterface.get_pid_accel_limits(CP, v, sc.v_set)))
      CC = structs.CarControl()
      CC.enabled = True
      CC.latActive = True
      CC.longActive = long_active
      CC.actuators.accel = accel
      CC.actuators.longControlState = loc.long_control_state
      if fcw:
        CC.hudControl.visualAlert = FCW
      cs = NS(out=NS(steeringAngleDeg=0.0, vEgo=v, vEgoRaw=v, gasPressed=not long_active, standstill=v < 0.01, aEgo=a,
                     steeringTorque=0.0, steeringRateDeg=0.0, gearShifter=structs.CarState.GearShifter.drive),
              steer_warning="EAC_ERROR_IDLE", hands_on_level=0, eac_fault=False, eac_status="EAC_ACTIVE", acc_state=4,
              das_control_counters=deque([f % 8]), msg_stw_actn_req={}, cluster_stock={}, stock_steer_counters=(),
              stock_ap_active=False)
      if pcs is not None:
        CC.hudControl.setSpeed = v_cruise
        pcs.step(f, v, a, not long_active)
        _, can = ctl.update(CC.as_reader() if hasattr(CC, "as_reader") else CC, pcs, int(round((H.T0 + t) * 1e9)))
        pedal = [bytes(m[1]) for m in map(H._can_tuple, can) if m[0] == 0x551]
        enabled = bool(decode(0x551, pedal[0])[1].get("ENABLE", 0)) if pedal else False
        cc_accel = float(pcs.vdas_limited_accel) if enabled else accel   # as in H.run_scenario
      else:
        res, _ = ctl.update(CC.as_reader() if hasattr(CC, "as_reader") else CC, cs, int(round((H.T0 + t) * 1e9)))
        cc_accel = float(res.accel)
      sent = cc_accel if long_active else float(gas[2])
      out.requested.append(sent)
      if plant is not None:
        a = plant.step(sent, a, v)
        out.regen_floor.append(plant.floor)
      else:
        if pipe:
          pipe.append(sent)
          sent = pipe.popleft()
        a += (sent - a) * H.DT_CTRL / H.TAU
      v = max(0.0, v + a * H.DT_CTRL)
      if v == 0.0:
        a = min(a, 0.0)
      ego_s += v * H.DT_CTRL
      world.step(t)
      out.t.append(t)
      out.ego_s.append(ego_s)
      out.v.append(v)
      out.a.append(a)
      out.cc_accel.append(cc_accel)
      out.gap.append(gap)
      stopped_for = stopped_for + H.DT_CTRL if v < 0.01 else 0.0
      if stopped_for >= stop_hold_s:
        out.ended = "stopped"
        break
      if gap == gap and gap < -2.0:
        out.ended = "through"
        break
  return out


def first_stop_index(run, v_stop=0.01):
  return next((i for i, v in enumerate(run.v) if v < v_stop), None)


# ---------------------------------------------------------------- shared corpus and reporting

class PropertyFailed(Exception):
  """A property is false on today's code (a measured finding). Known findings are xfail(strict=True, raises=PropertyFailed); a
  plain AssertionError means the measured numbers moved away from the recorded finding and fails the test."""


# Hypothesis is not in the build image. The derandomized draw (and so the numbers pinned in the xfail findings) depends on the
# exact Hypothesis version, so the property tests run only with this version and skip otherwise (with
# CTRL_PROPERTY_REQUIRE_HYPOTHESIS=1 a missing or different version is a collection error instead of a skip). To run them, put
# the pure-Python wheels hypothesis 6.148.9, attrs 26.1.0 and sortedcontainers 2.4.0 on PYTHONPATH (e.g. unpack them into a
# directory with `python3 -m zipfile -e <wheel> <dir>`), no network needed at test time. Determinism: derandomize=True, no
# example database, explicit + generate phases only (no shrinking), no deadline, so a run draws the same examples every time.
HYPOTHESIS_VERSION = "6.148.9"


def require_hypothesis():
  import os

  import pytest
  try:
    import hypothesis
    found = hypothesis.__version__
  except ImportError:
    found = None
  if found != HYPOTHESIS_VERSION:
    msg = f"property tests need hypothesis {HYPOTHESIS_VERSION} (found {found}); see ctrl_property_helpers.HYPOTHESIS_VERSION"
    if os.environ.get("CTRL_PROPERTY_REQUIRE_HYPOTHESIS") == "1":
      raise RuntimeError(msg)
    pytest.skip(msg, allow_module_level=True)


def hypothesis_settings(max_examples):
  from hypothesis import HealthCheck, Phase, settings
  return settings(derandomize=True, database=None, deadline=None, max_examples=max_examples, phases=(Phase.explicit, Phase.generate),
                  suppress_health_check=list(HealthCheck), print_blob=False)


CORPUS_CARS = {
  "S": {"car": "S"}, "X": {"car": "X"},
  "PREAP_CSC_ON": {"car": "PREAP", "files": H.PREAP_PEDAL_FILES},
  "PREAP_CSC_OFF": {"car": "PREAP", "files": H.PREAP_PEDAL_FILES, "preap_pedal_live": False},
  "PREAP_NO_CSC": {"car": "PREAP"},   # pedal not calibrated: no curve arbiter, the planner takes the plain min()
}


def _corpus_strategy():
  from hypothesis import strategies as st

  @st.composite
  def scenario(draw):
    kind = draw(st.sampled_from(("lead_brake", "stopped_lead", "curve", "force_decel", "cut_in", "force_stop_line", "slower_lead")))
    car = draw(st.sampled_from(tuple(CORPUS_CARS)))
    v0 = draw(st.integers(10, 70)) / 2.0
    kw = dict(CORPUS_CARS[car])
    if kw["car"] == "PREAP" and kind in ("lead_brake", "cut_in", "slower_lead"):
      kw["radar"] = draw(st.booleans())
    if kind == "lead_brake":
      d, b = draw(st.integers(15, 90)), -draw(st.integers(5, 40)) / 10.0
      sc = {"v_set": v0, "cars": (H.Car(1, float(d), v0, accel=((2.0, b),)),)}
    elif kind == "stopped_lead":
      sc = {"v_set": v0, "cars": (H.Car(1, float(draw(st.integers(15, 150))), 0.0),)}
    elif kind == "curve":
      r = draw(st.integers(60, 400))
      sc = {"v_set": v0 + draw(st.integers(-6, 6)), "curve": (float(draw(st.integers(40, 200))), 1.0 / r, 250.0)}
    elif kind == "force_decel":
      sc = {"v_set": v0, "force_decel_t": draw(st.integers(1, 6)) / 2.0}
    elif kind == "cut_in":
      sc = {"v_set": v0, "cars": (H.Car(1, float(draw(st.integers(15, 60))), v0 - draw(st.integers(0, 8)),
                                      y=((0.0, 3.6), (1.5, 3.6), (3.5, 0.0))),)}
    elif kind == "slower_lead":
      sc = {"v_set": v0 + draw(st.integers(0, 6)), "cars": (H.Car(1, float(draw(st.integers(20, 120))), max(v0 - draw(st.integers(2, 15)), 0.0)),)}
    else:
      sc = {"v_set": v0, "stop_line": float(draw(st.integers(60, 200))), "params": FORCE_STOP_PARAMS}
    name = f"corpus_{kind}_{car}_{v0:g}_" + "_".join(f"{k}" for k in sorted(sc))
    return H.Scenario(name, v0=v0, seconds=15.0, a0=0.0, **sc, **kw)

  return scenario()


@functools.cache
def property_corpus(max_examples: int = 30):
  """The golden scenarios plus a fixed Hypothesis-drawn set (derandomized, no example database), deduplicated."""
  from hypothesis import given
  drawn = []

  @hypothesis_settings(max_examples)
  @given(_corpus_strategy())
  def collect(sc):
    drawn.append(sc)

  collect()
  out, seen = list(H.SCENARIOS.values()), set()
  for i, sc in enumerate(drawn):
    key = replace_name(sc, "")
    if key in seen:
      continue
    seen.add(key)
    out.append(replace_name(sc, f"{sc.name}#{i}"))
  return tuple(out)


def replace_name(sc, name):
  from dataclasses import replace
  return replace(sc, name=name)


def report(title, lines):
  print(f"\n== {title}")
  for line in lines:
    print("  " + line)
