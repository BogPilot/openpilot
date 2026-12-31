"""MapWayHopGuard on mapdExtendedOut.path: hold the last accepted path while mapd is on a different, unconfirmed way
(up to 2 s), adopt when mapd confirms a way, startup passes through. Synthetic."""
from openpilot.selfdrive.controls.lib.ap1_curve_speed import MapWayHopGuard, MAP_DROPOUT_BRIDGE_S, WAY_HOP_CONFIRM_S
from openpilot.system.bogpilot.osm.mapd_v2 import MapPathTracker, parse
from types import SimpleNamespace

DT = 0.05


def sample(tr, pts, now):
  tr.gate_ok = True
  tr.new_candidate(list(pts), now)


def confirmed(g, tr, pts, now, way=1):
  sample(tr, pts, now)
  g.update(tr, way, "current", DT, now)


def test_transient_hop_holds_last_confirmed_path_and_counts_down():
  g, tr = MapWayHopGuard(), MapPathTracker()
  confirmed(g, tr, [(150.0, 0.01)], 0.0)
  assert tr.ahead(20.0, DT, 0.0)[0][0] < 150.0
  # hop to another way, unconfirmed, with a tighter curve close ahead
  sample(tr, [(30.0, 0.05)], 0.5)
  held = None
  for i in range(20):   # 1 s
    g.update(tr, 2, "possible", DT, 0.5 + i * DT)
    held = tr.ahead(20.0, DT, 0.5 + i * DT)
  assert held and held[0][1] == 0.01          # still the confirmed road's curve
  # snap back: confirmed again, next sample adopted
  sample(tr, [(120.0, 0.01)], 1.6)
  g.update(tr, 1, "current", DT, 1.6)
  out = tr.ahead(0.0, DT, 1.6)
  assert out[0][1] == 0.01 and out[0][0] == 120.0


def test_hop_confirmed_current_on_new_way_accepts_new_path():
  g, tr = MapWayHopGuard(), MapPathTracker()
  confirmed(g, tr, [(150.0, 0.01)], 0.0)
  sample(tr, [(30.0, 0.05)], 0.2)
  g.update(tr, 2, "possible", DT, 0.2)
  sample(tr, [(30.0, 0.05)], 0.4)
  g.update(tr, 2, "current", DT, 0.4)
  assert tr.ahead(0.0, DT, 0.4)[0][1] == 0.05


def test_startup_without_prior_current_way_passes_through():
  g, tr = MapWayHopGuard(), MapPathTracker()
  sample(tr, [(30.0, 0.05)], 0.0)
  g.update(tr, 5, "possible", DT, 0.0)
  assert tr.ahead(0.0, DT, 0.0)[0][1] == 0.05


def test_sustained_unconfirmed_way_is_accepted_after_timeout():
  g, tr = MapWayHopGuard(), MapPathTracker()
  confirmed(g, tr, [(150.0, 0.01)], 0.0)
  sample(tr, [(30.0, 0.05)], 0.1)
  adopted = False
  t = 0.1
  for _ in range(int(WAY_HOP_CONFIRM_S / DT) + 3):
    g.update(tr, 2, "extended", DT, t)
    t += DT
    if tr.points and tr.points[0][1] == 0.05:
      adopted = True
      break
  assert adopted


def test_missing_way_fields_pass_through():
  g, tr = MapWayHopGuard(), MapPathTracker()
  confirmed(g, tr, [(150.0, 0.01)], 0.0)
  sample(tr, [(30.0, 0.05)], 0.2)
  g.update(tr, 0, "", DT, 0.2)
  assert tr.ahead(0.0, DT, 0.2)[0][1] == 0.05


def test_parse_carries_way_fields_and_tile_loaded():
  msg = SimpleNamespace(tileLoaded=True, speedLimit=20.0, nextSpeedLimit=0.0, nextSpeedLimitDistance=0.0,
                        mapCurveSpeed=12.0, roadName="Main", wayId=42, waySelectionType="possible",
                        distanceFromWayCenter=3.0)
  d = parse(msg)
  assert d.way_id == 42 and d.way_selection == "possible" and d.tile_loaded
  msg.tileLoaded = False
  assert not parse(msg).tile_loaded


def test_wsel_fail_way_id_zero_and_high_dw_bridge_briefly_then_clear():
  for args in ((0, "fail", 0.0), (0, "possible", 0.0), (1, "extended", 22.0)):
    g, tr = MapWayHopGuard(), MapPathTracker()
    confirmed(g, tr, [(100.0, 0.02)], 0.0, way=1)
    assert tr.ahead(10.0, DT, 0.0)
    # Transient bad_way (1.0 s < MAP_DROPOUT_BRIDGE_S) keeps dead-reckoning the accepted path
    t = DT
    for _ in range(20):
      g.update(tr, args[0], args[1], DT, t, way_center_distance=args[2])
      assert g.bridging_bad_way
      out = tr.ahead(10.0, DT, t)
      assert out and out[0][1] == 0.02
      t += DT
    # Lasting bad_way past MAP_DROPOUT_BRIDGE_S clears cleanly
    for _ in range(int(MAP_DROPOUT_BRIDGE_S / DT) + 2):
      g.update(tr, args[0], args[1], DT, t, way_center_distance=args[2])
      t += DT
    assert not g.bridging_bad_way and tr.ahead(10.0, DT, t) == []


def test_arterial_to_local_downgrade_not_accepted_on_first_current():
  g, tr = MapWayHopGuard(), MapPathTracker()
  sample(tr, [(150.0, 0.005)], 0.0)
  g.update(tr, 10, "current", DT, 0.0, way_center_distance=2.0, highway_class="tertiary", is_forward=True)
  assert tr.ahead(15.0, DT, 0.0)[0][1] == 0.005

  # Side-road hop onto residential with high dW (7.8 m) and flipped isForward, even on "current"
  sample(tr, [(12.0, 0.032)], 0.5)
  g.update(tr, 20, "current", DT, 0.5, way_center_distance=7.8, highway_class="residential", is_forward=False)
  out = tr.ahead(15.0, DT, 0.5)
  assert out and out[0][1] == 0.005   # held confirmed road, side-road sharp curve NOT accepted

  # Next ticks dW jumps to 22 m -> bridges confirmed road briefly (side-road curve never fed), then clears after timeout
  t = 0.55
  g.update(tr, 20, "extended", DT, t, way_center_distance=22.0, highway_class="residential", is_forward=False)
  out_br = tr.ahead(15.0, DT, t)
  assert out_br and out_br[0][1] == 0.005
  for _ in range(int(MAP_DROPOUT_BRIDGE_S / DT) + 2):
    t += DT
    g.update(tr, 20, "extended", DT, t, way_center_distance=22.0, highway_class="residential", is_forward=False)
  assert tr.ahead(15.0, DT, t) == []


def test_legitimate_arterial_to_local_turn_confirms_after_timeout():
  g, tr = MapWayHopGuard(), MapPathTracker()
  sample(tr, [(150.0, 0.005)], 0.0)
  g.update(tr, 10, "current", DT, 0.0, way_center_distance=2.0, highway_class="primary", is_forward=True)
  sample(tr, [(80.0, 0.02)], 0.1)
  t = 0.1
  adopted = False
  for _ in range(int(WAY_HOP_CONFIRM_S / DT) + 3):
    g.update(tr, 20, "current", DT, t, way_center_distance=7.2, highway_class="residential", is_forward=False)
    t += DT
    if tr.points and tr.points[0][1] == 0.02:
      adopted = True
      break
  assert adopted and g.confirmed_way == 20


def test_parse_carries_highway_class_and_is_forward():
  msg = SimpleNamespace(tileLoaded=True, speedLimit=20.0, nextSpeedLimit=0.0, nextSpeedLimitDistance=0.0,
                        mapCurveSpeed=12.0, roadName="Main", wayId=42, waySelectionType="current",
                        distanceFromWayCenter=3.5, highwayClass="tertiary", isForward=True)
  d = parse(msg)
  assert d.highway_class == "tertiary" and d.is_forward is True and d.way_center_distance == 3.5


def test_map_path_tracker_complementary_filter_eases_and_snaps():
  tr = MapPathTracker()
  tr.gate_ok = True
  # 1) Initial path snaps immediately (no prior path)
  tr.new_candidate([(100.0, 0.015), (120.0, 0.02)], 0.0, node_ids=[(1, 1), (2, 2)])
  tr.accept(0.0, same_road=True)
  assert tr.s_offset == 0.0
  # Run 1.0 s at 10 m/s -> dead-reckoned distances are 90 m, 110 m
  for i in range(20):
    pts = tr.ahead(10.0, DT, (i + 1) * DT)
  assert abs(pts[0][0] - 90.0) < 1e-6

  # 2) Same-road update jumps +4.0 m forward (GPS says 86 m, 106 m): complementary filter holds continuity & eases in
  tr.new_candidate([(86.0, 0.015), (106.0, 0.02)], 1.0, node_ids=[(1, 1), (2, 2)])
  tr.accept(1.0, same_road=True)
  assert abs(tr.s_offset - 4.0) < 1e-6
  pts_after_accept = tr.ahead(10.0, DT, 1.05)
  # Continuity: almost no jump vs 90 - 0.5 = 89.5 (decayed by exp(-0.05/2.0) * 4.0)
  assert abs(pts_after_accept[0][0] - (86.0 - 0.5 + 4.0 * __import__("math").exp(-0.05 / 2.0))) < 1e-5
  # After 2.0 s of driving (40 ticks), offset decayed to ~1/e of 4.0 m
  for i in range(40):
    tr.ahead(10.0, DT, 1.05 + (i + 1) * DT)
  assert 1.2 < tr.s_offset < 1.6

  # 3) Large jump (> MAP_POS_SNAP_M = 15 m) snaps immediately
  tr.new_candidate([(40.0, 0.015), (60.0, 0.02)], 3.1, node_ids=[(1, 1), (2, 2)])
  tr.accept(3.1, same_road=True)
  assert tr.s_offset == 0.0

  # 4) Road change (same_road=False) snaps immediately even if residual is small
  tr.new_candidate([(37.0, 0.015), (57.0, 0.02)], 3.15, node_ids=[(1, 1), (2, 2)])
  tr.accept(3.15, same_road=False)
  assert tr.s_offset == 0.0


def test_blinker_does_not_wipe_bad_way_or_dropout_map_bridge():
  """Standing safety rule: signaling a lane change on an 80 mph highway with a 62 mph map bend
  must NEVER wipe or skip the map-dropout / bad-way bridge."""
  from unittest.mock import MagicMock
  from openpilot.cereal import log
  from openpilot.selfdrive.controls.lib import ap1_curve_speed as acs
  from openpilot.selfdrive.controls.lib.ap1_curve_speed import Ap1CurveSpeed
  from openpilot.system.bogpilot.osm.mapd_v2 import MapPathTracker

  class _Store:
    def toggle_bool(self, k):
      return k in (acs.TOGGLE, acs.MAP_TOGGLE)

  CP = MagicMock()
  CP.carFingerprint = acs.AP1
  CP.openpilotLongitudinalControl = True
  cs_obj = Ap1CurveSpeed(CP, 0.05, _Store())

  # 80 mph (~35.8 m/s) approaching a 62 mph (~27.7 m/s) bend at 120 m: k = 2.0 / 27.7^2
  v_ego = 35.8
  v_cruise = 35.8
  k_bend = 2.0 / (27.7 ** 2)
  tracker = MapPathTracker()
  now = [100.0]

  class _Reader:
    def __init__(self):
      self.path = tracker
      self.junction_path = None
    def _mono(self):
      return now[0]

  reader = _Reader()
  d_state = {"way_id": 1001, "way_selection": "current", "way_center_distance": 0.5, "highway_class": "motorway", "is_forward": True}

  def _fake_reader():
    d = MagicMock()
    for k, v in d_state.items():
      setattr(d, k, v)
    return d, reader

  cs_obj._map_reader = _fake_reader

  def _make_sm(blinker=False, t_ns=0):
    sm = MagicMock()
    sm.alive = {"modelV2": True, "carState": True, "radarState": True, "selfdriveState": True, "controlsState": True, "carControl": True}
    sm.valid = dict(sm.alive)
    sm.logMonoTime = {"modelV2": t_ns}
    m = MagicMock()
    n = acs.ModelConstants.IDX_N
    m.position.x = [float(i * 4) for i in range(n)]
    m.velocity.x = [v_ego] * n
    m.orientationRate.z = [0.0] * n
    m.orientationRate.t = list(acs.ModelConstants.T_IDXS[:n])
    m.meta.laneChangeState = log.LaneChangeState.off
    car_s = MagicMock()
    car_s.vEgo = v_ego
    car_s.aEgo = 0.0
    car_s.leftBlinker = blinker
    car_s.rightBlinker = False
    car_s.brakePressed = False
    car_s.standstill = False
    car_s.gearShifter = 2
    car_s.bogpilot.ap1MotorTorqueNm = 0.0
    lead = MagicMock()
    lead.present = False
    lead.dRel = 0.0
    lead.vRel = 0.0
    rs = MagicMock()
    rs.leadOne = lead
    sds = MagicMock()
    sds.enabled = True
    ctrl = MagicMock()
    ctrl.curvature = 0.0
    cc = MagicMock()
    cc.longActive = True
    data = {"modelV2": m, "carState": car_s, "radarState": rs, "selfdriveState": sds, "controlsState": ctrl, "carControl": cc}
    sm.__getitem__.side_effect = data.__getitem__
    return sm

  # 1. Establish confirmed motorway map bend and engage CSC
  tracker.gate_ok = True
  tracker.new_candidate([(120.0, k_bend), (150.0, k_bend)], now[0])
  for i in range(7):
    now[0] += 0.05
    cs_obj.update(_make_sm(blinker=False, t_ns=int(now[0] * 1e9)), v_ego, v_cruise, False)
  assert cs_obj.a_curve is not None and cs_obj.a_curve < -0.5

  # 2. Driver turns on blinker for lane change AND mapd briefly jumps to bad_way (selection="fail")
  d_state["way_selection"] = "fail"
  for i in range(10):  # 0.5 s (< MAP_DROPOUT_BRIDGE_S)
    now[0] += 0.05
    cs_obj.update(_make_sm(blinker=True, t_ns=int(now[0] * 1e9)), v_ego, v_cruise, False)
    assert cs_obj.a_curve is not None and cs_obj.a_curve < -0.3, f"bad_way+blinker dropped CSC at step {i}"

  # 3. Map recovers, then tracker drops points to [] while blinker stays ON -> dropout bridge must hold
  d_state["way_selection"] = "current"
  tracker.new_candidate([(90.0, k_bend), (120.0, k_bend)], now[0])
  now[0] += 0.05
  cs_obj.update(_make_sm(blinker=True, t_ns=int(now[0] * 1e9)), v_ego, v_cruise, False)
  assert cs_obj.a_curve is not None and cs_obj.a_curve < -0.5

  tracker.new_candidate([], now[0])
  for i in range(10):  # 0.5 s dropout while signaling
    now[0] += 0.05
    cs_obj.update(_make_sm(blinker=True, t_ns=int(now[0] * 1e9)), v_ego, v_cruise, False)
    assert cs_obj.a_curve is not None and cs_obj.a_curve < -0.3, f"dropout+blinker dropped CSC at step {i}"
