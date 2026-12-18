"""Dashboard limit map-guess rule (speed_limit.py dashboard_speed_limit_ms, carstate.py base_map_guard_args).

With the camera reading no sign, DAS_fusedSpeedLimit only echoes the GTW map limit, so a fused rise the car's base map
does not confirm is a map guess: the held limit is kept, a lower value is taken at once. The base map only confirms a
value once it has read the same value for BASE_MAP_VALID_S. The sequences below replay the speed-limit frames of
logged bench drives (times relative to the first event; frame rates as logged: AutopilotStatus 10 Hz here,
UI_driverAssistMapData / UI_gpsVehicleSpeed 2 Hz, UI_driverAssistRoadSign mux 3 about 2.5 Hz).
"""
import pytest

from openpilot.selfdrive.car.tesla import speed_limit as sl
from openpilot.selfdrive.car.tesla.speed_limit import dashboard_speed_limit_ms
from openpilot.selfdrive.car.tesla.tests.test_ap1_speed_limit_base_map_guard import MPH, PACKER, Car, mph
from openpilot.selfdrive.car.tesla.values import CAR

UI = {5: 1, 15: 4, 25: 6, 35: 8, 45: 10, 55: 12, 70: 15}   # UI_mapSpeedLimit enum codes


class Replay(Car):
  """Car with signal state and logged-like frame rates. Steps are 10 ms."""

  def __init__(self, fingerprint=CAR.TESLA_AP1_MODELS, **state):
    super().__init__(fingerprint)
    self.s = dict(fused=None, vision=0, ui=None, base=None, cls=None)
    self.s.update(state)
    self.n = 0
    self.limit_seen = []   # limit_ms passed to the openpilot-long engage set on each step
    if self.state.op_long_set is not None:
      orig = self.state.op_long_set.update

      def spy(*a, **kw):
        self.limit_seen.append(kw.get("limit_ms", 0.0))
        return orig(*a, **kw)
      self.state.op_long_set.update = spy

  def frame(self):
    self.n += 1
    s, chassis, cam = self.s, [], []
    if s["ui"] is not None and self.n % 50 == 1:
      vals = {"UI_mapSpeedLimit": UI[s["ui"]]}
      if s["cls"] is not None:
        vals["UI_roadClass"] = s["cls"]
      chassis.append(PACKER.make_can_msg("UI_driverAssistMapData", self.chassis.bus, vals))
      chassis.append(PACKER.make_can_msg("UI_gpsVehicleSpeed", self.chassis.bus, {"UI_mppSpeedLimit": s["ui"], "UI_mapSpeedLimitUnits": 0}))
    if s["base"] is not None and self.n % 40 == 1:
      self.sign_counter = (self.sign_counter + 1) % 16
      chassis.append(PACKER.make_can_msg("UI_driverAssistRoadSign", self.chassis.bus,
                                         {"UI_roadSign": 3, "UI_roadSignCounter": self.sign_counter, "UI_baseMapSpeedLimitMPS": s["base"] * MPH}))
    if s["fused"] is not None and self.n % 10 == 1:
      cam.append(PACKER.make_can_msg("AutopilotStatus", self.cam.bus, {"DAS_fusedSpeedLimit": s["fused"], "DAS_visionOnlySpeedLimit": s["vision"]}))
    self.t += 10_000_000
    self.chassis.update([(self.t, chassis)])
    self.cam.update([(self.t, cam)])
    return mph(self.state.update(self.parsers).bogpilot.dashboardSpeedLimit)

  def run(self, events, until_s):
    """events: [(t_s, {signal: value})]. Changes apply on the first step at or after t_s (a new frame is sent then
    for the changed messages). Returns [(t_s, dashboard mph)]."""
    out, ev, step = [], sorted(events, key=lambda e: e[0]), 0
    while step * 0.01 < until_s - 1e-9:
      t = step * 0.01
      while ev and ev[0][0] <= t + 1e-9:
        changes = ev.pop(0)[1]
        self.s.update(changes)
        self.n = 0   # send every message on this step so the change lands now
      out.append((t, self.frame()))
      step += 1
    return out


def between(out, a, b):
  return [v for t, v in out if a <= t < b]


# ---- logged sequences ----

def _settle(car, fused, vision, ui, base, seconds=3.0):
  return car.run([(0.0, dict(fused=fused, vision=vision, ui=ui, base=base))], seconds)


@pytest.mark.parametrize("fingerprint", [CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX])
def test_logged_1541_ramp_15_stays_15_never_55(fingerprint):
  """3:38:50-3:41:37 PM: camera 15 / fused 15, GTW map 55, base map 0 (held 15, already guarded). At +6.40 s the camera
  drops its reading, at +6.53 s fused jumps to the map's 55, at +6.97 s the base map turns valid at 44.7 mph, at
  +11.61 s the map goes to 45 and fused follows at +11.85 s. main published 55 from +6.53 s (SLC 55 + 7)."""
  car = Replay(fingerprint)
  _settle(car, fused=15, vision=15, ui=15, base=0.0)
  out = car.run([(0.0, dict(ui=55)),                      # 3:38:55.53 map-only 55, camera 15 (guarded on main too)
                 (6.40, dict(vision=0)),
                 (6.53, dict(fused=55)),
                 (6.97, dict(base=44.7)),
                 (11.61, dict(ui=45)),
                 (11.85, dict(fused=45))], 14.0)
  assert max(between(out, 0.0, 11.85)) == pytest.approx(15.0, abs=1e-3)
  assert 55.0 not in [round(v) for _, v in out]
  assert out[-1][1] == pytest.approx(45.0, abs=1e-3)       # the base map agrees with 45: accepted
  # The engage-set path (pull at limit + offset) gets the same filtered limit on every step.
  if car.limit_seen:
    assert max(mph(x) for x in car.limit_seen[:-250]) <= 15.0 + 1e-3


def test_logged_1601_residential_25_stays_25_never_55():
  """4:01:00-4:01:40 PM (the reported mark): fused 25 with the camera reading nothing, base map 24.6 then 0 at +2.70 s,
  GTW map 25 -> 55 at +4.19 s on a residential street, fused 55 at +4.43 s. main published 55 (SLC 55 + 7, the driver
  pulled at +4.78 s and engaged at 62)."""
  car = Replay()
  _settle(car, fused=25, vision=25, ui=25, base=24.6)
  out = car.run([(0.89, dict(vision=0)),
                 (2.70, dict(base=0.0)),
                 (4.19, dict(ui=55)),
                 (4.43, dict(fused=55))], 40.0)
  assert max(v for _, v in out) == pytest.approx(25.0, abs=1e-3)
  assert out[-1][1] == pytest.approx(25.0, abs=1e-3)
  assert car.limit_seen and max(mph(x) for x in car.limit_seen) <= 25.0 + 1e-3


@pytest.mark.parametrize("held,cam,ui_from,ui_to", [
  (25, 25, 15, 70),   # 3:19:56 PM: map 15 -> 70, camera 25
  (25, 25, 35, 55),   # 3:25:41 PM: map 35 -> 55, camera 25
  (15, 15, 15, 55),   # 3:38:55 PM: map 15 -> 55, camera 15
])
def test_logged_cases_guarded_on_main_stay_guarded(held, cam, ui_from, ui_to):
  car = Replay()
  _settle(car, fused=held, vision=cam, ui=ui_from, base=0.0)
  out = car.run([(0.0, dict(ui=ui_to))], 4.0)
  assert max(v for _, v in out) == pytest.approx(float(held), abs=1e-3)


# ---- rules ----

def test_real_sign_rise_with_the_camera_reading_is_accepted():
  car = Replay()
  _settle(car, fused=25, vision=0, ui=25, base=0.0)
  out = car.run([(0.0, dict(fused=45, vision=45, ui=45))], 2.0)
  assert out[-1][1] == pytest.approx(45.0, abs=1e-3)
  assert between(out, 0.2, 2.0) and min(between(out, 0.2, 2.0)) == pytest.approx(45.0, abs=1e-3)


def test_rise_the_base_map_confirms_is_accepted_after_one_second():
  car = Replay()
  _settle(car, fused=25, vision=0, ui=25, base=0.0)
  out = car.run([(0.0, dict(base=44.7)), (0.2, dict(fused=45, ui=45))], 3.0)
  assert max(between(out, 0.0, sl.BASE_MAP_VALID_S - 0.05)) == pytest.approx(25.0, abs=1e-3)
  assert out[-1][1] == pytest.approx(45.0, abs=1e-3)
  t45 = next(t for t, v in out if v > 40.0)
  assert sl.BASE_MAP_VALID_S - 0.01 <= t45 <= sl.BASE_MAP_VALID_S + 0.45   # first base-map frame after 1 s


def test_base_map_value_change_restarts_the_one_second():
  car = Replay()
  _settle(car, fused=45, vision=0, ui=45, base=44.7)
  out = car.run([(0.0, dict(base=69.9)), (0.1, dict(fused=70, ui=70))], 3.0)
  assert max(between(out, 0.0, 0.95)) == pytest.approx(45.0, abs=1e-3)
  assert out[-1][1] == pytest.approx(70.0, abs=1e-3)


def test_drop_is_taken_at_once():
  car = Replay()
  _settle(car, fused=45, vision=0, ui=45, base=44.7)
  out = car.run([(0.0, dict(fused=25, ui=25, base=0.0))], 1.0)
  assert out[1][1] == pytest.approx(25.0, abs=1e-3)   # first step after the frame
  assert max(between(out, 0.01, 1.0)) == pytest.approx(25.0, abs=1e-3)


def test_function_fused_echo_with_no_camera_is_a_guess():
  for vision in (None, 0, 155):
    for base in (0.0, None, 24.6 * MPH):
      out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=vision, base_map_ms=base, hold_ms=25 * MPH)
      assert mph(out) == pytest.approx(25.0, abs=1e-3), (vision, base)
      # a lower value always wins
      out = dashboard_speed_limit_ms(15, 4, 15, 0, vision_phys=vision, base_map_ms=base, hold_ms=25 * MPH)
      assert mph(out) == pytest.approx(15.0, abs=1e-3), (vision, base)
  # base map agrees (within 10 mph): accepted
  assert mph(dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=0, base_map_ms=49 * MPH, hold_ms=25 * MPH)) == pytest.approx(55.0)
  # metric: 15 km/h tolerance
  assert dashboard_speed_limit_ms(80, None, None, 1, vision_phys=0, base_map_ms=70 * sl.CV.KPH_TO_MS, hold_ms=50 * sl.CV.KPH_TO_MS) == \
    pytest.approx(80 * sl.CV.KPH_TO_MS)
  assert dashboard_speed_limit_ms(80, None, None, 1, vision_phys=0, base_map_ms=60 * sl.CV.KPH_TO_MS, hold_ms=50 * sl.CV.KPH_TO_MS) == \
    pytest.approx(50 * sl.CV.KPH_TO_MS)


def test_function_nothing_held_returns_the_candidate():
  out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=0, base_map_ms=0.0, hold_ms=0.0)
  assert mph(out) == pytest.approx(55.0, abs=1e-3)


def test_car_without_base_map_frames_keeps_the_old_result():
  car = Replay()
  out = _settle(car, fused=25, vision=0, ui=25, base=None)
  out += car.run([(0.0, dict(fused=55, ui=55))], 1.0)
  assert out[-1][1] == pytest.approx(55.0, abs=1e-3)
  assert car.state.base_map_guard_args(car.chassis, car.cam) == {}


def test_spy_sees_the_engage_set_path():
  car = Replay()
  _settle(car, fused=25, vision=25, ui=25, base=24.6, seconds=0.5)
  assert len(car.limit_seen) == 50
