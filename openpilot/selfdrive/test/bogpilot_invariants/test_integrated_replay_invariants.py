"""Integrated real-drive slice replay invariants (local stripped fixtures only).

Local fixtures live outside git in $BOGPILOT_INVARIANT_FIXTURES (or
/golden_rlogs/invariant_slices when mounted) and have all identifiers stripped.
"""
from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.selfdrive.controls.lib import phase3_lanechange as p3lc
from openpilot.selfdrive.controls.lib.ap1_curve_speed import Ap1CurveSpeed
from openpilot.selfdrive.controls.lib.curve_speed_planner import TESLA_CSC_MAX_LAT_ACCEL
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.ui.onroad.bogpilot.no_gps_indicator import NoGpsIndicator
from openpilot.system.bogpilot import car_gps_check as cgc
from openpilot.system.bogpilot.car_gps_blend import GpsBlend
from openpilot.system.bogpilot.osm.mapd_v2 import _project_path_with_ids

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
  every frame must stay under 50 ms budget, never mutate vCruise, and respect -3.0 friction cap.
  Map input stays on, fed with the offline road-graph nodes of the logged sparse-node motorway,
  and must not reproduce the false 41-44 mph highway CSC targets."""
  sl = _load_slice("highway_csc_slice.json")
  frames = sl["frames"]
  assert len(frames) >= 50

  cp = SimpleNamespace(carFingerprint="TESLA_AP1_MODELS", openpilotLongitudinalControl=True, brand="tesla")
  csc = Ap1CurveSpeed(cp, dt=0.05, store=None)
  csc.enabled_toggle = True
  csc._toggle_on = lambda: True
  csc._map_on = lambda: True  # map input stays on: the slice carries the offline road-graph nodes ahead

  # Offline road-graph nodes ahead of the vehicle (east/north meters, relative, no absolute position),
  # rebuilt per frame and projected with the mapd v2 path projection under test.
  map_nodes = _load_slice("highway_csc_slice_map_nodes.json")["frames"]
  assert len(map_nodes) == len(frames)
  origin_lat, origin_lon = 10.0, 10.0
  m_per_deg = math.pi / 180.0 * 6371000.0

  class _Path:
    def __init__(self):
      self._pts = []
      self.gate_ok = True
      self.have = False
      self.junction_changed = False
      self.candidate_seq = 1
      self.has_candidate = False

    def ahead(self, _v_ego, _dt_s, _now):
      return list(self._pts)

    def accept(self, _now, same_road: bool = True):
      pass

    def clear(self):
      self._pts = []
      self.have = False

  class _Reader:
    def __init__(self):
      self.path = _Path()
      self.junction_path = None
      self._t = 100.0

    def _mono(self):
      self._t += 0.05
      return self._t

  reader = _Reader()
  tick = SimpleNamespace(reader=reader, _d=SimpleNamespace(
    way_id=1001, way_selection="current", way_center_distance=0.5, highway_class="motorway", is_forward=True))
  csc._map_tick = tick
  csc._map_reader = lambda: (tick._d, reader)
  csc._exp_disable_on = lambda: False
  csc._live_map_scale = lambda: 1.0
  map_targets_mph = []
  map_frames_consumed = 0
  csc_controlling_frames = 0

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

    nodes = map_nodes[fr["t_idx"]]["nodes_enu_m"]
    latlon = [(origin_lat + y / m_per_deg, origin_lon + x / (m_per_deg * math.cos(math.radians(origin_lat))), 0.0)
              for x, y in nodes]
    projected = _project_path_with_ids(origin_lat, origin_lon, latlon) if len(latlon) >= 2 else None
    reader.path._pts = list(projected[0]) if projected else []
    reader.path.have = bool(reader.path._pts)
    tick._d.highway_class = str(map_nodes[fr["t_idx"]]["highway_class"])

    t0 = time.perf_counter()
    csc.update(sm, v_ego, v_cruise, False)
    dt_step = time.perf_counter() - t0
    assert dt_step < 0.050, f"Frame {fr['t_idx']} exceeded 50 ms budget: {dt_step*1000:.2f} ms"
    assert cs.cruiseState.speed == v_cruise, "Stored set speed mutated during replay"
    assert csc.a_brake >= -3.0 - 1e-6, f"Curve friction cap (-3.0) violated: {csc.a_brake}"
    # A straight stretch can legitimately project to no curved nodes; count frames that carried map points.
    if reader.path._pts:
      assert csc.map_points, f"Frame {fr['t_idx']}: map input was not consumed"
      map_frames_consumed += 1
    if csc.map_points:
      k_max = max(abs(k) for _, k in csc.map_points)
      if k_max > 1e-4:
        map_targets_mph.append(math.sqrt(TESLA_CSC_MAX_LAT_ACCEL / k_max) / CV.MPH_TO_MS)
    if csc.controlling:
      csc_controlling_frames += 1

  # Sparse-node motorway: the logged drive had false 41-44 mph CSC targets here. With the fix the map
  # target must stay well above highway speed and CSC must not brake.
  assert map_frames_consumed >= len(frames) // 2, f"Map input consumed on only {map_frames_consumed} frames"
  assert csc_controlling_frames == 0, f"CSC braked on {csc_controlling_frames} frames of sparse-node straight motorway"
  assert min(map_targets_mph) >= 55.0, f"False sparse-node highway curve target: {min(map_targets_mph):.1f} mph"


def test_integrated_replay_blinker_override_slice_cancels_lane_change():
  """Replay stripped real-drive left-blinker + counter-steer slice through DesireHelper:
  the automatic (nudgeless) lane change must genuinely start, then the moment ap1DriverYield
  or opposing steering torque occurs during laneChangeStarting, the lane change must cancel
  and stay cancelled while the blinker remains on (no retry)."""
  sl = _load_slice("blinker_override_slice.json")
  frames = sl["frames"]
  assert len(frames) >= 100

  # Lane Changes adopted, Automatic Lane Changes adopted through its own row marker, 1.0 s delay.
  store = FakeParamsStore({
    "Phase3LaneChangeEnabled": "1",
    "Phase3NudgelessLaneChangeEnabled": "1",
    "LaneChanges": "1",
    "NudgelessLaneChange": "1",
    "LaneChangeTime": "1.0",
    "MinimumLaneChangeSpeed": "35.0",
  })
  cfg = p3lc.read_settings(store)
  assert cfg.enabled and cfg.nudgeless, "Replay setup must have Automatic Lane Changes active"
  dh = DesireHelper()
  dh.lane_change_settings = p3lc.LaneChangeSettingsReader(store=store)

  LCS = log.LaneChangeState
  saw_start = False
  start_idx = None
  abort_idx = None
  first_override_idx = None
  retries_after_abort = 0
  prev_state = dh.lane_change_state
  for fr in frames:
    # The abort path reads the AP1 driver-override flag from carState.bogpilot.ap1DriverYield.
    cs = SimpleNamespace(
      vEgo=float(fr["vEgo"]),
      leftBlinker=bool(fr["leftBlinker"]),
      rightBlinker=bool(fr["rightBlinker"]),
      steeringPressed=bool(fr["steeringPressed"]),
      steeringTorque=float(fr["steeringTorque"]),
      bogpilot=SimpleNamespace(ap1DriverYield=bool(fr["ap1DriverYield"])),
      standstill=bool(fr["standstill"]),
      leftBlindspot=bool(fr["leftBlindspot"]),
      rightBlindspot=bool(fr["rightBlindspot"]),
    )
    dh.update(cs, bool(fr["latActive"]), float(fr["laneChangeProb"]), None, model_valid=True)
    state = dh.lane_change_state
    if state == LCS.laneChangeStarting and not saw_start:
      saw_start = True
      start_idx = fr["t_idx"]
    override = bool(fr["ap1DriverYield"]) or (cs.leftBlinker and cs.steeringTorque <= -2.0)
    if saw_start and abort_idx is None and override:
      first_override_idx = fr["t_idx"]
      assert state == LCS.off, (
        f"Frame {fr['t_idx']}: driver override (yield={fr['ap1DriverYield']}, trq={cs.steeringTorque}) did not cancel lane change"
      )
      assert dh.desire == log.Desire.none
      abort_idx = fr["t_idx"]
    elif abort_idx is not None and cs.leftBlinker:
      if state == LCS.laneChangeStarting and prev_state != LCS.laneChangeStarting:
        retries_after_abort += 1
      assert state != LCS.laneChangeStarting, (
        f"Frame {fr['t_idx']}: lane change re-armed after override without cycling blinker"
      )
    prev_state = state

  assert saw_start, "Replay never entered laneChangeStarting, so the override abort was never exercised"
  assert abort_idx is not None, "Replay never reached a driver override after the lane change started"
  assert first_override_idx == abort_idx
  assert retries_after_abort == 0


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
