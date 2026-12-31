"""CSC (Curve Speed Control) standing safety and behavior invariants (bp-alpha-csc)."""
from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.common.constants import CV
from openpilot.selfdrive.controls.lib.arbitration import build_candidates, plain_min
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import LongitudinalPlanSource
from openpilot.selfdrive.controls.lib.ap1_curve_speed import Ap1CurveSpeed
from openpilot.selfdrive.controls.lib.curve_speed_planner import (
  A_FRICTION_CAP,
  CurveSpeedPlanner,
  TESLA_CSC_MAX_LAT_ACCEL,
)
from openpilot.system.bogpilot.osm.mapd_v2 import _polyline_curvatures


def _make_ap1_cp():
  return SimpleNamespace(
    carFingerprint="TESLA_AP1_MODELS",
    openpilotLongitudinalControl=True,
    brand="tesla",
  )


def _make_sm(v_ego: float, v_cruise: float, *, left_blinker: bool = False, right_blinker: bool = False,
             lane_change: bool = False, enabled: bool = True, long_active: bool = True):
  n = 33
  x = [float(i * 5.0) for i in range(n)]
  v = [v_ego] * n
  yaw = [0.0] * n
  yaw_t = [float(i) * 0.1 for i in range(n)]
  cs = SimpleNamespace(
    vEgo=v_ego,
    aEgo=0.0,
    leftBlinker=left_blinker,
    rightBlinker=right_blinker,
    steeringAngleDeg=0.0,
    steeringPressed=False,
    gasPressed=False,
    brakePressed=False,
    standstill=v_ego < 0.1,
    cruiseState=SimpleNamespace(enabled=enabled, speed=v_cruise, speedCluster=v_cruise),
  )
  lc_state = SimpleNamespace(raw=2 if lane_change else 0)
  model = SimpleNamespace(
    position=SimpleNamespace(x=x, y=[0.0] * n, t=yaw_t),
    velocity=SimpleNamespace(x=v),
    orientationRate=SimpleNamespace(z=yaw, t=yaw_t),
    meta=SimpleNamespace(laneChangeState=lc_state),
  )
  cc = SimpleNamespace(longActive=long_active, enabled=enabled)
  radar = SimpleNamespace(leadOne=SimpleNamespace(status=False, present=False, dRel=150.0, vLead=v_ego, vRel=0.0))
  data = {
    "carState": cs,
    "modelV2": model,
    "carControl": cc,
    "radarState": radar,
    "selfdriveState": SimpleNamespace(enabled=enabled),
  }

  class _SM(dict):
    def __init__(self, d):
      super().__init__(d)
      self.alive = {k: True for k in d}
      self.valid = {k: True for k in d}
      self.updated = {k: True for k in d}
      self.recv_frame = {k: 10 for k in d}

  return _SM(data)


class _StubMapTracker:
  def __init__(self, pts, *, gate_ok: bool = True, have: bool = True):
    self._pts = list(pts)
    self.gate_ok = gate_ok
    self.have = have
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


class _StubMapReader:
  def __init__(self, pts, *, gate_ok: bool = True, have: bool = True):
    self.path = _StubMapTracker(pts, gate_ok=gate_ok, have=have)
    self.junction_path = None
    self._t = 100.0

  def _mono(self):
    self._t += 0.05
    return self._t


class _StubMapTick:
  def __init__(self, reader, *, way_id=1001, way_selection="matched",
               way_center_distance=0.5, highway_class="motorway", is_forward=True):
    self.reader = reader
    self._d = SimpleNamespace(
      way_id=way_id,
      way_selection=way_selection,
      way_center_distance=way_center_distance,
      highway_class=highway_class,
      is_forward=is_forward,
    )

  def get(self):
    return self._d


def _bend_62mph_points(dist_m: float = 120.0):
  # Target 62 mph (~27.717 m/s) at TESLA_CSC_MAX_LAT_ACCEL (2.0 m/s^2) -> k = a_lat / v^2
  v_curve = 62.0 * CV.MPH_TO_MS
  k = TESLA_CSC_MAX_LAT_ACCEL / (v_curve * v_curve)
  return [(dist_m + 10.0 * i, k) for i in range(8)]


def _make_csc_with_map(pts, **tick_kw):
  csc = Ap1CurveSpeed(_make_ap1_cp(), dt=0.05, store=None)
  csc.enabled_toggle = True
  csc._toggle_on = lambda: True
  csc._map_on = lambda: True
  csc._exp_disable_on = lambda: False
  csc._live_map_scale = lambda: 1.0
  reader = _StubMapReader(pts)
  tick = _StubMapTick(reader, **tick_kw)
  csc._map_tick = tick
  csc._map_reader = lambda: (tick.get(), reader)
  return csc, reader, tick


def test_csc_blinker_never_drops_map_curves_normal():
  """80 mph highway approach to a 62 mph bend with blinker + lane change active
  must keep map curve control active (only vision pauses)."""
  v_ego = 80.0 * CV.MPH_TO_MS
  v_cruise = 80.0 * CV.MPH_TO_MS
  csc, _reader, _tick = _make_csc_with_map(_bend_62mph_points(110.0))

  # Prime on straight approach before signaling
  for _ in range(10):
    sm = _make_sm(v_ego, v_cruise, left_blinker=False)
    csc.update(sm, v_ego, v_cruise, False)
  assert csc.a_brake < -0.1, "CSC should be braking for 62 mph bend from 80 mph"

  # Turn on left blinker and initiate lane change
  for _ in range(10):
    sm = _make_sm(v_ego, v_cruise, left_blinker=True, lane_change=True)
    csc.update(sm, v_ego, v_cruise, False)
  assert csc.a_brake < -0.1, "Blinker + lane change must NOT drop active map curve braking"


@pytest.mark.xfail(
  strict=True,
  reason="Bug #3 (df1a11b5): ap1_curve_speed.py L637 wipes map_points=[] when blinker=True during bad-way bridge",
)
def test_csc_blinker_never_drops_map_curves_bad_way_bridge():
  """80 mph approach to 62 mph bend: transient bad-way hop while blinker is on
  must bridge the map curve, never wipe map points and speed up."""
  v_ego = 80.0 * CV.MPH_TO_MS
  v_cruise = 80.0 * CV.MPH_TO_MS
  csc, _reader, tick = _make_csc_with_map(_bend_62mph_points(110.0))

  for _ in range(15):
    csc.update(_make_sm(v_ego, v_cruise, left_blinker=False), v_ego, v_cruise, False)
  assert csc.a_brake < -0.1

  # Simulate transient off-road / bad-way hop during lane change with blinker active
  tick._d.way_center_distance = 25.0  # exceeds MAX_WAY_OFFSET_M -> bridging_bad_way=True
  for _ in range(6):
    csc.update(_make_sm(v_ego, v_cruise, left_blinker=True, lane_change=True), v_ego, v_cruise, False)

  assert csc.map_ready, "Map curve must remain bridged through transient bad-way hop while signaling"
  assert csc.a_brake < -0.1, "80->62 mph bend must NOT release braking on blinker + bad-way hop"


@pytest.mark.xfail(
  strict=True,
  reason="Bug #3 (b18da5fd): ap1_curve_speed.py L652 gates map-dropout bridge on 'not blinker'",
)
def test_csc_blinker_never_drops_map_curves_dropout_bridge():
  """80 mph approach to 62 mph bend: brief map dropout while blinker is on
  must carry the map-dropout bridge, never wipe and speed up."""
  v_ego = 80.0 * CV.MPH_TO_MS
  v_cruise = 80.0 * CV.MPH_TO_MS
  csc, reader, _tick = _make_csc_with_map(_bend_62mph_points(110.0))

  for _ in range(15):
    csc.update(_make_sm(v_ego, v_cruise, left_blinker=False), v_ego, v_cruise, False)
  assert csc.a_brake < -0.1

  # Brief map dropout (tracker returns empty points) while signaling a lane change
  reader.path._pts = []
  reader.path.have = False
  for _ in range(6):
    csc.update(_make_sm(v_ego, v_cruise, left_blinker=True, lane_change=True), v_ego, v_cruise, False)

  assert csc.map_ready, "Map-dropout bridge must carry through while blinker is active"
  assert csc.a_brake < -0.1, "80->62 mph bend must NOT release braking on blinker + brief map dropout"


@pytest.mark.xfail(
  strict=True,
  reason="Bug #7: ap1_curve_speed.py module docstring still says control needs 'no blinker or model lane change'",
)
def test_csc_docstring_matches_blinker_policy():
  """ap1_curve_speed.py docstring must not contradict the standing blinker rule."""
  src = Path(__file__).resolve().parents[2] / "controls" / "lib" / "ap1_curve_speed.py"
  head = " ".join(" ".join(src.read_text(encoding="utf-8").splitlines()[:35]).lower().split())
  assert "no blinker" not in head, "Out-of-date docstring still claims CSC requires 'no blinker'"


def test_csc_no_exit_hold_and_no_no_raise_latch():
  """Once the curve clears ahead, CSC must release smoothly toward 0.0 with no
  exit hold and no no-raise latch."""
  planner = CurveSpeedPlanner()
  v_ego = 28.0
  pts = [(80.0, 0.008), (90.0, 0.008), (100.0, 0.008)]
  # Engage on curve
  for _ in range(25):
    planner.update(v_ego, 0.05, TESLA_CSC_MAX_LAT_ACCEL, vision=None, map_points=pts, v_cruise=v_ego)
  a_in_curve = planner.a_curve
  assert a_in_curve < -0.3

  # Clear curve completely: release must begin immediately (no exit hold) and reach 0.0
  a_after_3 = None
  for i in range(80):
    planner.update(v_ego, 0.05, TESLA_CSC_MAX_LAT_ACCEL, vision=None, map_points=[], v_cruise=v_ego)
    if i == 3:
      a_after_3 = planner.a_curve
  assert (0.0 if a_after_3 is None else a_after_3) > a_in_curve, "Release must begin immediately with no exit hold"
  assert (0.0 if planner.a_curve is None else planner.a_curve) == pytest.approx(0.0, abs=1e-3), "a_curve must return cleanly to 0.0 with no latch"
  assert not planner.engaged


def test_csc_stored_set_speed_never_mutated():
  """CSC must never mutate the driver's stored cruise set speed."""
  v_ego = 30.0
  v_cruise = 32.0
  csc, _reader, _tick = _make_csc_with_map(_bend_62mph_points(90.0))
  sm = _make_sm(v_ego, v_cruise)
  for _ in range(15):
    csc.update(sm, v_ego, v_cruise, False)
  assert sm["carState"].cruiseState.speed == v_cruise
  assert sm["carState"].cruiseState.speedCluster == v_cruise


def test_csc_real_braking_never_limited():
  """Longitudinal arbitration is a pure lowest-wins min() over candidates:
  stronger lead/MPC/Pre-AP braking must never be weakened or limited by CSC."""
  cands = build_candidates(
    a_mpc=-4.0, mpc_source=LongitudinalPlanSource.lead0, stop_mpc=False,
    a_cruise=0.5, stop_cruise=False, experimental=False, a_e2e=0.5, stop_e2e=False,
    a_curve=-0.8,
  )
  out, src = plain_min(cands)
  assert out <= -4.0 + 1e-9, f"Real braking (-4.0) was weakened to {out}"
  assert src == LongitudinalPlanSource.lead0

  cands2 = build_candidates(
    a_mpc=0.5, mpc_source=LongitudinalPlanSource.cruise, stop_mpc=False,
    a_cruise=0.5, stop_cruise=False, experimental=False, a_e2e=0.5, stop_e2e=False,
    a_curve=-1.5,
  )
  out2, _ = plain_min(cands2)
  assert out2 <= -1.5 + 1e-9


def test_csc_curve_only_friction_cap_minus_3():
  """Curve-only friction cap must be -3.0 m/s^2."""
  assert A_FRICTION_CAP == pytest.approx(-3.0, abs=1e-6)
  planner = CurveSpeedPlanner()
  # Extreme close hairpin curve
  pts = [(15.0, 0.05), (20.0, 0.05), (25.0, 0.05)]
  for _ in range(60):
    planner.update(35.0, 0.05, TESLA_CSC_MAX_LAT_ACCEL, vision=None, map_points=pts, v_cruise=35.0)
    assert planner.a_curve >= -3.0 - 1e-6, f"Curve-only decel exceeded -3.0 cap: {planner.a_curve}"


def test_csc_regen_first_ordering():
  """Modest curve decel within regen edge uses regen only; friction engages only
  when decel request exceeds the regen ceiling."""
  planner = CurveSpeedPlanner()
  v_ego = 28.0
  # Gentle distant bend -> small decel well inside regen ceiling (~0.8..1.2 m/s^2)
  gentle_pts = [(160.0, 0.0032), (175.0, 0.0032)]
  for _ in range(30):
    planner.update(v_ego, 0.05, TESLA_CSC_MAX_LAT_ACCEL, vision=None, map_points=gentle_pts, v_cruise=v_ego)
  assert planner.a_curve < 0.0
  assert planner.a_curve >= -1.5, "Gentle distant bend should stay in regen range without hard friction"

  # Much tighter close curve -> requires decel beyond regen edge (friction blends in)
  sharp_pts = [(40.0, 0.015), (50.0, 0.015)]
  for _ in range(40):
    planner.update(v_ego, 0.05, TESLA_CSC_MAX_LAT_ACCEL, vision=None, map_points=sharp_pts, v_cruise=v_ego)
  assert planner.a_curve < -1.5, "Sharp curve exceeding regen edge must blend friction"
  assert planner.a_curve >= -3.0 - 1e-6


@pytest.mark.xfail(
  strict=True,
  reason="Bug #2 (808ba218): mapd_v2._polyline_curvatures() clamps sparse (>30 m) straight legs to 14 m, turning 4 deg kinks into false 41-44 mph curves",
)
def test_csc_sparse_node_straight_motorway_no_false_braking():
  """A sparse-node straight motorway (>60 m spacing with a 4 deg digitization kink)
  must NOT compute a sharp curve target (< 55 mph at 62 mph)."""
  # Straight motorway heading East with 80 m node spacing and a 4 deg digitization kink at vertex 1
  ang = math.radians(4.0)
  xy = [
    (0.0, 0.0),
    (80.0, 0.0),
    (80.0 + 80.0 * math.cos(ang), 80.0 * math.sin(ang)),
  ]
  ks = _polyline_curvatures(xy)
  k_max = max(abs(k) for k in ks)
  v_target_mph = (math.sqrt(TESLA_CSC_MAX_LAT_ACCEL / k_max) / CV.MPH_TO_MS) if k_max > 1e-6 else 200.0
  assert v_target_mph >= 55.0, (
    f"4 deg kink on 80 m sparse motorway produced false sharp curve: k={k_max:.5f} ({v_target_mph:.1f} mph)"
  )
