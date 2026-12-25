"""Map Curve Speed (CSCMapCurvature, mapd v2 mapCurveSpeed) in Ap1CurveSpeed: on by default with mapd v2, one point of the
curve speed planner's envelope (rescaled to the one lateral limit, never up), never changes the cruise speed itself, only
where CSC could control, fails closed on stale data, follows mapd's value raw (no hold; a short mapd
gap keeps the point, see MapCurvePoint). Synthetic, no mapd."""
import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import ap1_curve_speed as A
from openpilot.selfdrive.controls.lib.bogpilot_csc import CRUISING_SPEED
from openpilot.selfdrive.controls.lib.curve_speed_planner import MAP_GAP_S
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs, planner, drive, road
from openpilot.system.bogpilot.osm.mapd_v2 import MapdV2Data, NO_V2, map_curve_cap


class Store:
  def __init__(self, csc=True, map_curve=True, engine=True):
    self.vals = {"CurveSpeedController": csc, "CSCMapCurvature": map_curve, "MapdV2": engine}
    self.reads = []

  def toggle_bool(self, key):
    self.reads.append(key)
    return self.vals[key]

  def get_bool(self, key, default=None):
    self.reads.append(key)
    return self.vals[key]

  def get(self, key, default=None):
    return default

  def put(self, key, value):
    pass


class Tick:
  def __init__(self, data=NO_V2):
    self.data = data
    self.calls = 0

  def get(self):
    self.calls += 1
    return self.data


def csc(store, tick=None):
  c = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, store)
  c._map_tick = tick
  return c


def step(c, v_ego=25.0, v_cruise=30.0, **kw):
  return c.update(SM(msgs(v_ego, v_cruise, **kw)), v_ego, v_cruise, False)


def test_toggle_defaults_on_with_mapd_v2():
  from openpilot.common.bogpilot_params import BOGPILOT_PARAMS
  assert BOGPILOT_PARAMS["CSCMapCurvature"][2] == "1" and BOGPILOT_PARAMS["MapdV2"][2] == "1"
  assert BOGPILOT_PARAMS["CSCMapCurvature"][4] in (None, "0")


def test_toggle_off_never_reads_mapd_and_output_is_unchanged():
  for vals in ({"map_curve": False},):
    tick = Tick(MapdV2Data(True, 25.0, 0, 0, 12.0))
    c, base = csc(Store(**vals), tick), csc(Store(map_curve=False, engine=False), Tick())
    for _ in range(50):
      assert step(c) == step(base)
    assert tick.calls == 0 and c.map_cap == 0.0


def test_map_point_is_rescaled_never_up_and_cruise_speed_is_unchanged():
  c = csc(Store(), Tick(MapdV2Data(True, 25.0, 0, 0, 12.0)))
  assert step(c) == pytest.approx(30.0)                     # the cruise speed is never lowered for curves
  lat = min(c.csc.effective_lateral_acceleration(), A.TESLA_CSC_MAX_LAT_ACCEL)
  # rescaled to the lateral limit (never up), then raised by Increase Curve Target Speed (test_curve_target_speed_increase.py)
  # curve blend on: the map point is the rescaled map speed, unraised; the increase lifts the target at the end
  assert c.map_cap == pytest.approx(map_curve_cap(12.0, lat)) and c.map_cap <= 12.0 + 1e-9
  assert c.planner.v_limit == pytest.approx(c.map_cap * c.map_scale) and c.controlling
  assert c.v_cruise_out == pytest.approx(c.planner.v_limit)  # IC set digit (display) follows the curve speed
  # set speed below the map curve speed: nothing limits
  c2 = csc(Store(), Tick(MapdV2Data(True, 25.0, 0, 0, 12.0)))
  assert step(c2, v_ego=10.0, v_cruise=10.0) == pytest.approx(10.0)
  assert c2.v_cruise_out == pytest.approx(10.0) and not c2.planner.limiting


def test_cap_rescale_math():
  assert map_curve_cap(20.0, 2.0) == pytest.approx(20.0)
  assert map_curve_cap(20.0, 3.0) == pytest.approx(20.0)                 # never above mapd's own speed
  assert map_curve_cap(20.0, 1.0) == pytest.approx(20.0 * 0.5 ** 0.5)
  for bad in (0.0, float("nan"), float("inf"), -5.0, 100.0):
    assert map_curve_cap(bad, 2.0) == 0.0
  assert map_curve_cap(20.0, float("nan")) == 0.0


def test_floor_at_cruising_speed():
  c = csc(Store(), Tick(MapdV2Data(True, 25.0, 0, 0, 4.5)))
  step(c)
  assert c.map_cap == pytest.approx(max(CRUISING_SPEED, map_curve_cap(4.5, 2.0) * c.map_scale))
  step(c)
  assert c.map_cap >= CRUISING_SPEED


def test_stale_or_missing_map_data_is_no_cap():
  for d in (NO_V2, MapdV2Data(fresh=True), MapdV2Data(False, 25.0, 0, 0, 12.0)):
    c = csc(Store(), Tick(d))
    assert step(c) == pytest.approx(30.0) and c.map_cap == 0.0


class Boom:
  def get(self):
    raise RuntimeError("x")


def test_reader_failure_fails_closed():
  c = csc(Store(), Boom())
  assert step(c) == pytest.approx(30.0)


@pytest.mark.parametrize("kw", [{"enabled": False}, {"blinker": True}])
def test_not_where_csc_cannot_cap(kw):
  c = csc(Store(), Tick(MapdV2Data(True, 25.0, 0, 0, 12.0)))
  assert step(c, **kw) == pytest.approx(30.0) and c.map_cap == 0.0


def test_slow_speed_and_csc_off():
  c = csc(Store(), Tick(MapdV2Data(True, 25.0, 0, 0, 12.0)))
  assert step(c, v_ego=CRUISING_SPEED - 1, v_cruise=30.0) == pytest.approx(30.0)
  c = csc(Store(csc=False), Tick(MapdV2Data(True, 25.0, 0, 0, 12.0)))
  assert step(c) == pytest.approx(30.0)


def test_lower_raise_and_release_are_immediate():
  tick = Tick(MapdV2Data(True, 25.0, 0, 0, 15.0))
  c = csc(Store(), tick)
  step(c)
  a = c.map_cap
  v_hi = c.planner.v_limit
  tick.data = MapdV2Data(True, 25.0, 0, 0, 11.0)
  step(c)
  assert c.map_cap < a and c.planner.v_limit < v_hi                                        # starts slewing down immediately
  for _ in range(15):
    step(c)
  assert c.planner.v_limit == pytest.approx(c.map_cap * c.map_scale)                       # settles at lowered target
  kept = c.planner.v_limit
  tick.data = MapdV2Data(True, 25.0, 0, 0, 0.0)              # curve left mapd's report
  assert step(c) == pytest.approx(30.0) and c.map_cap == 0.0
  assert c.planner.v_limit == pytest.approx(kept)            # kept through a short mapd gap (same curve, counted down)
  for _ in range(int(MAP_GAP_S / DT_MDL) + 1):
    step(c)
  assert c.planner.v_limit == float("inf") and c.v_cruise_out == pytest.approx(30.0)   # released after MAP_GAP_S


def test_immediate_rise_at_curve_exit():
  tick = Tick(MapdV2Data(True, 25.0, 0, 0, 10.0))
  c = csc(Store(), tick)
  step(c)
  low = c.map_cap
  assert low <= 10.0 * c.map_scale + 1e-9
  tick.data = MapdV2Data(True, 25.0, 0, 0, 18.0)             # exit: mapd's next-curve speed rises
  step(c)
  up = c.map_cap
  assert up > low and c.planner.v_limit >= up - 1e-9 and c.planner.v_limit <= up * c.map_scale + 1e-9
  assert up <= 18.0 * c.map_scale + 1e-9 and up >= CRUISING_SPEED
  tick.data = MapdV2Data(True, 25.0, 0, 0, 25.0)
  step(c)
  assert c.map_cap > up                                      # follows mapd upward every tick, still never above mapd x the increase


def test_no_hold_constant_left():
  assert not hasattr(A, "MAP_HOLD_S")


def test_closed_loop_map_cap_reaches_map_speed_before_a_curve_vision_cannot_see_yet():
  # straight road for the model; mapd keeps reporting a 12 m/s curve ahead: the planner slows to it (map-only braking,
  # no vision gate), never below CRUISING_SPEED. The car then drives on straight past where the curve must be (the
  # arrival check, test_csc_map_arrival.py), so it is let go afterwards and only eases back up.
  store = Store()
  p = planner(store=store)
  p.curve_speed._map_tick = Tick(MapdV2Data(True, 25.0, 0, 0, 12.0))
  log = []
  out = drive(p, 25.0, 30.0, road(), 25.0, log=log)
  assert all(row[3] <= 30.0 + 1e-9 for row in log)
  target = 12.0 * p.curve_speed.map_scale                   # Increase Curve Target Speed raises the map curve speed
  assert min(v for _, v in out) == pytest.approx(target, abs=0.6)
  assert p.curve_speed.planner.map_memory.is_ghost(12.0) and out[-1][1] < target + 2.0
  assert min(v for _, v in out) >= CRUISING_SPEED
  base = drive(planner(store=Store(map_curve=False)), 25.0, 30.0, road(), 25.0)
  assert base[-1][1] > 24.0


def test_saved_mapd_v2_off_is_ignored():
  """mapd v2 is the only map engine: a MapdV2 = 0 saved by an older build no longer turns Map Curve Speed off."""
  c_off = csc(Store(engine=False), Tick(MapdV2Data(True, 25.0, 0, 0, 12.0)))
  c_on = csc(Store(engine=True), Tick(MapdV2Data(True, 25.0, 0, 0, 12.0)))
  assert c_off._map_on()
  for _ in range(50):
    assert step(c_off) == step(c_on)
  assert c_off.map_cap > 0.0 and c_off.map_cap == pytest.approx(c_on.map_cap)
  assert "MapdV2" not in c_off.store.reads


def test_bad_gps_cold_start_blocks_map_curve_speed_in_csc():
  from types import SimpleNamespace
  from openpilot.system.bogpilot.osm import mapd_v2 as M

  class ColdStartSM:
    def __init__(self):
      self.map_msg = SimpleNamespace(tileLoaded=True, speedLimit=11.2, nextSpeedLimit=0.0,
                                     nextSpeedLimitDistance=0.0, mapCurveSpeed=5.54, roadName="")
      self.gps_msg = SimpleNamespace(hasFix=False, latitude=1.0, longitude=2.0,
                                     horizontalAccuracy=4_294_967.5, source="ublox")
      self.updated = {"mapdOut": False, "gpsLocation": False, "gpsLocationExternal": False}
      self.valid = {"mapdOut": True, "gpsLocation": True, "gpsLocationExternal": True}

    def update(self, _t):
      self.updated["mapdOut"] = True
      self.updated["gpsLocationExternal"] = True

    def __getitem__(self, k):
      return self.map_msg if k == "mapdOut" else self.gps_msg

  sm, t = ColdStartSM(), [0.0]
  reader = M.MapdOutReader(sm_factory=lambda: sm, mono=lambda: t[0])
  tick = M.SharedTick(reader, mono=lambda: t[0], period=0.0)
  c = csc(Store(), tick)

  # Cold start with no-fix / 4,295 km accuracy and 136 km accuracy: bogus 5.54 m/s (12.4 mph) curve must NOT cap cruise.
  for acc in (4_294_967.5, 136_000.0):
    sm.gps_msg = SimpleNamespace(hasFix=False, latitude=1.0, longitude=2.0, horizontalAccuracy=acc, source="ublox")
    t[0] += 0.05
    assert step(c, v_ego=20.0, v_cruise=20.0) == pytest.approx(20.0)
    assert c.map_cap == 0.0 and not c.controlling and c.target == pytest.approx(20.0)

  # Once GPS locks (~2.5 m accuracy), map curve speed works normally.
  sm.gps_msg = SimpleNamespace(hasFix=True, latitude=1.0, longitude=2.0, horizontalAccuracy=2.5, source="ublox")
  sm.map_msg.mapCurveSpeed = 12.0
  t[0] += 0.05
  assert step(c, v_ego=20.0, v_cruise=20.0) == pytest.approx(20.0)
  assert c.map_cap > 0.0 and c.v_cruise_out == pytest.approx(c.planner.v_limit)
