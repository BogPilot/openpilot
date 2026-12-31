"""Integrated real-drive slice replay invariants (local stripped fixtures only).

Local fixtures live outside git in $BOGPILOT_INVARIANT_FIXTURES (or
/golden_rlogs/invariant_slices when mounted) and have all identifiers stripped.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.selfdrive.controls.lib import phase3_lanechange as p3lc
from openpilot.selfdrive.controls.lib.ap1_curve_speed import Ap1CurveSpeed
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.ui.onroad.bogpilot.no_gps_indicator import NoGpsIndicator
from openpilot.system.bogpilot import car_gps_check as cgc
from openpilot.system.bogpilot.car_gps_blend import GpsBlend

from .conftest import FakeParamsStore


def _fixtures_dir() -> Path:
  env = os.environ.get("BOGPILOT_INVARIANT_FIXTURES")
  if env:
    return Path(env)
  candidates = [
    Path("/golden_rlogs/invariant_slices"),
  ]
  for c in candidates:
    if c.is_dir():
      return c
  return candidates[0]


def _load_slice(filename: str) -> dict:
  p = _fixtures_dir() / filename
  assert p.is_file(), (
    f"Missing local invariant replay slice: {p}. "
    "Set BOGPILOT_INVARIANT_FIXTURES or mount /golden_rlogs/invariant_slices."
  )
  return json.loads(p.read_text(encoding="utf-8"))


def test_integrated_replay_highway_slice_invariants():
  """Replay stripped highway real-drive slice through Ap1CurveSpeed:
  every frame must stay under 50 ms budget, never mutate vCruise, and respect -3.0 friction cap."""
  sl = _load_slice("highway_csc_slice.json")
  frames = sl["frames"]
  assert len(frames) >= 50

  cp = SimpleNamespace(carFingerprint="TESLA_AP1_MODELS", openpilotLongitudinalControl=True, brand="tesla")
  csc = Ap1CurveSpeed(cp, dt=0.05, store=None)
  csc.enabled_toggle = True
  csc._toggle_on = lambda: True
  csc._map_on = lambda: False  # no live msgq in offline replay; exercises full update path

  for fr in frames:
    cs_d = fr["cs"]
    v_ego = float(cs_d["vEgo"])
    v_cruise = float(cs_d["vCruise"])
    cs = SimpleNamespace(
      vEgo=v_ego,
      aEgo=float(cs_d["aEgo"]),
      leftBlinker=bool(cs_d["leftBlinker"]),
      rightBlinker=bool(cs_d["rightBlinker"]),
      steeringAngleDeg=float(cs_d["steeringAngleDeg"]),
      steeringPressed=bool(cs_d["steeringPressed"]),
      gasPressed=False,
      brakePressed=False,
      standstill=v_ego < 0.1,
      cruiseState=SimpleNamespace(enabled=bool(cs_d["enabled"]), speed=v_cruise, speedCluster=v_cruise),
    )
    n = 33
    model = SimpleNamespace(
      position=SimpleNamespace(x=[float(i * 5.0) for i in range(n)], y=[0.0] * n, t=[i * 0.1 for i in range(n)]),
      velocity=SimpleNamespace(x=[v_ego] * n),
      orientationRate=SimpleNamespace(z=[0.0] * n),
      meta=SimpleNamespace(laneChangeState=SimpleNamespace(raw=0)),
    )

    class _SM(dict):
      def __init__(self, d):
        super().__init__(d)
        self.alive = {k: True for k in d}
        self.valid = {k: True for k in d}
        self.updated = {k: True for k in d}
        self.recv_frame = {k: 10 for k in d}

    sm = _SM({
      "carState": cs,
      "modelV2": model,
      "carControl": SimpleNamespace(longActive=True, enabled=True),
      "radarState": SimpleNamespace(leadOne=SimpleNamespace(status=False, dRel=150.0, vLead=v_ego)),
    })

    t0 = time.perf_counter()
    csc.update(sm, v_ego, v_cruise, False)
    dt_step = time.perf_counter() - t0
    assert dt_step < 0.050, f"Frame {fr['t_idx']} exceeded 50 ms budget: {dt_step*1000:.2f} ms"
    assert cs.cruiseState.speed == v_cruise, "Stored set speed mutated during replay"
    assert csc.a_brake >= -3.0 - 1e-6, f"Curve friction cap (-3.0) violated: {csc.a_brake}"


@pytest.mark.xfail(
  strict=True,
  reason="Bug #4: desire_helper.py fails to abort laneChangeStarting on driver counter-steer / ap1DriverYield in real-drive slice",
)
def test_integrated_replay_blinker_override_slice_cancels_lane_change():
  """Replay stripped real-drive left-blinker + counter-steer slice through DesireHelper:
  the moment ap1DriverYield or opposing steering torque occurs during laneChangeStarting,
  the lane change must cancel and stay cancelled while blinker remains on."""
  sl = _load_slice("blinker_override_slice.json")
  frames = sl["frames"]
  assert len(frames) >= 100

  store = FakeParamsStore({
    "Phase3LaneChangeEnabled": "1",
    "LaneChanges": "1",
    "NudgelessLaneChange": "1",
    "LaneChangeTime": "1.0",
    "MinimumLaneChangeSpeed": "35.0",
  })
  dh = DesireHelper()
  dh.lane_change_settings = p3lc.LaneChangeSettingsReader(store=store)

  saw_start = False
  saw_override_after_start = False
  for fr in frames:
    cs = SimpleNamespace(
      vEgo=float(fr["vEgo"]),
      leftBlinker=bool(fr["leftBlinker"]),
      rightBlinker=bool(fr["rightBlinker"]),
      steeringPressed=bool(fr["steeringPressed"]),
      steeringTorque=float(fr["steeringTorque"]),
      ap1DriverYield=bool(fr["ap1DriverYield"]),
      standstill=bool(fr["standstill"]),
      leftBlindspot=bool(fr["leftBlindspot"]),
      rightBlindspot=bool(fr["rightBlindspot"]),
    )
    dh.update(cs, bool(fr["latActive"]), float(fr["laneChangeProb"]))
    if dh.lane_change_state == log.LaneChangeState.laneChangeStarting:
      saw_start = True
    if saw_start and (cs.ap1DriverYield or (cs.steeringPressed and cs.steeringTorque < -1.0)):
      saw_override_after_start = True
      assert dh.lane_change_state == log.LaneChangeState.off, (
        f"Frame {fr['t_idx']}: driver override (yield={cs.ap1DriverYield}, trq={cs.steeringTorque}) did not cancel lane change"
      )
      assert dh.desire == log.Desire.none
    if saw_override_after_start and cs.leftBlinker:
      assert dh.lane_change_state != log.LaneChangeState.laneChangeStarting, (
        f"Frame {fr['t_idx']}: lane change re-armed after override without cycling blinker"
      )

  assert saw_start and saw_override_after_start


def test_integrated_replay_cold_start_gps_slice_invariants():
  """Replay stripped golden cold-start car-GPS slice through CarGpsCheck + GpsBlend + NoGpsIndicator:
  Tesla car GPS becomes primary during modem silence and clears the no-GPS indicator."""
  sl = _load_slice("cold_start_gps_slice.json")
  events = sl["events"]
  assert len(events) >= 10

  chk = cgc.CarGpsCheck()
  blend = GpsBlend(chk)
  ind = NoGpsIndicator()

  ever_fresh = False
  for ev in events:
    t = float(ev["t"])
    if ev["valid"]:
      chk.update_car(int(t * 1e9), float(ev["lat"]), float(ev["lon"]),
                     float(ev["accuracy"]), float(ev["heading"]), float(ev["speed"]))
    fresh = chk.fresh(t)
    if fresh:
      ever_fresh = True
      pos = blend.car(t)
      assert pos is not None
    ind.update(now=t, onroad=True, fix_ok=fresh)

  assert ever_fresh, "Car GPS never became fresh during cold-start slice"
  assert ind.visible is False, "No-GPS indicator should be hidden once Tesla car GPS is fresh"
