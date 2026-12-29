"""The 20 Hz limiter for BogPilot's informational alert dispatchers (selfdrived/alert_rate.py).

Every scenario is run twice on the same per-frame inputs at 100 Hz: once through the unlimited dispatchers (the
behaviour before the limiter) and once through RatedDriverAlerts / RatedOptionalAlerts, each against a real
AlertManager with the real Alert classes. The alert that AlertManager would publish is recorded on every frame, and the
two timelines must show the same alerts in the same order, with every onset and clear inside the stated bound.
"""
from dataclasses import dataclass
from types import SimpleNamespace
import os
import tempfile
import unittest

import openpilot.selfdrive.ui.tests.test_phase2_alerts as green_tests
import openpilot.selfdrive.ui.tests.test_phase2_driver_alerts as driver_tests
from openpilot.selfdrive.selfdrived.alert_rate import ALERT_STRIDE, RatedDriverAlerts, RatedOptionalAlerts
from openpilot.selfdrive.ui.bogpilot import phase2_alerts as green
from openpilot.selfdrive.ui.bogpilot import phase2_driver_alerts as drv

FRAMES = 700


class LatchingPlanSM(driver_tests.FakePlanSM):
  """SubMaster semantics: a message published between two polls is reported by the next update()."""

  def __init__(self):
    super().__init__()
    self.pending = False

  def publish(self, t, **kw):
    for k, v in kw.items():
      setattr(self.plan, k, v)
    self.recv_time["bogpilotPlan"] = t
    self.pending = True

  def update(self, timeout=0):
    self.updated["bogpilotPlan"] = self.pending
    self.pending = False


def edges(timeline):
  out, prev = [], None
  for frame, text in timeline:
    if text != prev:
      out.append((frame, text))
      prev = text
  return out


class DriverRig:
  def __init__(self, test, rated, settings=None):
    self.test = test
    self.ns, _, self.log, self.car = green_tests.TestPhase2Alerts._load_alert_and_sound_namespaces(None)
    self.api = SimpleNamespace(**self.ns)
    self.am = self.ns["AlertManager"]()
    self.sm = LatchingPlanSM()
    self.rt = drv.DriverAlertRuntime(None, driver_tests.FakeStore(), self.sm)
    self.rt.injected_settings = settings
    self.rate = RatedDriverAlerts() if rated else None
    self.timeline = []

  def step(self, frame, cs, warning_ok=True, blocked=False, not_running=False, startup=False, no_lane=None, plan=None,
           error_log=None):
    t = frame * 0.01
    if plan is not None:
      self.sm.publish(t, **plan)
    if self.rate is None:
      ok = drv.dispatch_driver_alerts(self.rt, self.am, frame, cs, t, warning_ok, False, blocked, event_api=self.api,
                                      not_running=not_running, startup=startup, no_lane=no_lane, error_log=error_log)
    else:
      ok = self.rate.dispatch(self.rt, self.am, frame, cs, lambda: t, warning_ok, False, blocked, not_running, startup,
                              no_lane, event_api=self.api)
    self.test.assertTrue(ok)
    self.am.process_alerts(frame, set() if warning_ok else {self.ns["ET"].WARNING})
    a = self.am.current_alert
    self.timeline.append((frame, getattr(a, "alert_text_1", "") or ""))


@dataclass
class Scenario:
  name: str
  inputs: callable          # frame -> kwargs for DriverRig.step (cs required)
  onset: int                # frames an alert may appear later than before
  clear: int                # frames an alert may be withdrawn later than before
  settings: object = None
  expect: tuple = ()        # alert texts that must appear, in order (proves the scenario exercises the alert)


def cs(**kw):
  return driver_tests.cs(**kw)


def forced_stop(frame):
  # planner forces a stop from frame 100 to 450 while moving; the driver presses the gas at 250
  moving = dict(v_ego=8.)
  if 100 <= frame < 450:
    return dict(cs=cs(gas=frame >= 250, **moving), plan=dict(forcingStop=True, forcingStopLength=40.) if frame % 5 == 0 else None)
  return dict(cs=cs(**moving), plan=dict(forcingStop=False, forcingStopLength=0.) if frame % 5 == 0 else None)


def forced_stop_accel_button(frame):
  r = forced_stop(frame)
  r["cs"] = cs(accel=frame >= 250, v_ego=8.)
  return r


def follow_distance(frame):
  return dict(cs=cs(follow=1.45 if frame < 120 else 1.75))


def traffic_mode(frame):
  return dict(cs=cs(traffic=frame >= 153))


def speed_limit_changed(frame):
  on = 140 <= frame < 440
  return dict(cs=cs(), plan=dict(speedLimitChanged=on) if frame % 5 == 0 else None)


def loud_blindspot(frame):
  return dict(cs=cs(), blocked=200 <= frame < 261)


def turning(frame):
  c = cs(v_ego=5.)
  c.leftBlinker = 300 <= frame < 500
  c.rightBlinker = False
  return dict(cs=c)


def no_lane(frame):
  on = 210 <= frame < 330
  return dict(cs=cs(), no_lane=(True, 2.0 + frame * 1e-3, True) if on else None)


def crash_core_process(frame):
  return dict(cs=cs(), not_running=400 <= frame < 421)


def crash_error_log(frame):
  return dict(cs=cs(), error_log=frame >= 333)


def startup(frame):
  return dict(cs=cs(), startup=frame == 10)


def disengage_during_forced_stop(frame):
  r = forced_stop(frame)
  r["warning_ok"] = frame < 300
  r["cs"] = cs(v_ego=8.)
  return r


LANE = SimpleNamespace(turn_desires=True, minimum_speed=9., minimum_width=3.2)
SCENARIOS = (
  Scenario("forced stop, gas pressed", forced_stop, ALERT_STRIDE - 1, 0, expect=("Stopping in 130 ft",)),
  Scenario("forced stop, accel button pressed", forced_stop_accel_button, ALERT_STRIDE - 1, 0, expect=("Stopping in 130 ft",)),
  Scenario("follow distance", follow_distance, ALERT_STRIDE - 1, ALERT_STRIDE - 1, expect=("Follow distance: 1.75 s",)),
  Scenario("traffic mode on", traffic_mode, ALERT_STRIDE - 1, ALERT_STRIDE - 1, expect=("Traffic Mode enabled",)),
  Scenario("speed limit changed", speed_limit_changed, ALERT_STRIDE - 1, ALERT_STRIDE - 1, expect=("Speed limit changed",)),
  Scenario("loud blind spot", loud_blindspot, 0, 0, expect=("Car Detected in Blindspot",)),
  Scenario("turning left", turning, ALERT_STRIDE - 1, ALERT_STRIDE - 1, settings=LANE, expect=("Turning left",)),
  Scenario("no lane available", no_lane, 0, 0, settings=LANE, expect=("No lane available",)),
  Scenario("core process down", crash_core_process, 0, 0, expect=("openpilot crashed",)),
  Scenario("startup message", startup, 0, 0, expect=("Your m\u221ev",)),
  Scenario("disengage during forced stop", disengage_during_forced_stop, ALERT_STRIDE - 1, 0, expect=("Stopping in 130 ft",)),
)


class TestDriverAlertRate(unittest.TestCase):
  def run_driver(self, scenario, rated):
    rig = DriverRig(self, rated, scenario.settings)
    for frame in range(FRAMES):
      rig.step(frame, **scenario.inputs(frame))
    return rig.timeline

  def test_same_alerts_in_the_same_order_with_bounded_timing(self):
    for sc in SCENARIOS:
      with self.subTest(sc.name):
        old, new = edges(self.run_driver(sc, False)), edges(self.run_driver(sc, True))
        shown = tuple(t for _, t in old if t)
        for text in sc.expect:
          self.assertTrue(any(t.startswith(text.split(" ")[0]) for t in shown), f"{sc.name}: scenario never showed {text!r}: {shown}")
        self.assertEqual([t for _, t in old], [t for _, t in new], f"{sc.name}: alert sequence changed")
        for (f_old, text), (f_new, _) in zip(old, new):
          self.assertGreaterEqual(f_new, f_old, f"{sc.name}: {text!r} moved earlier")
          bound = sc.onset if text else sc.clear
          self.assertLessEqual(f_new - f_old, bound, f"{sc.name}: {text!r} moved {f_new - f_old} frames")

  def test_error_log_crash_alert_appears_within_one_evaluation(self):
    with tempfile.TemporaryDirectory() as d:
      os.environ["BOGPILOT_ERROR_LOGS"] = d
      self.addCleanup(os.environ.pop, "BOGPILOT_ERROR_LOGS", None)
      timelines = {}
      for rated in (False, True):
        rig = DriverRig(self, rated)
        path = os.path.join(d, "error.txt")
        if os.path.exists(path):
          os.remove(path)
        for frame in range(500):
          if frame == 333:
            open(path, "w").write("x")
          rig.step(frame, cs=cs())
        timelines[rated] = edges(rig.timeline)
      old, new = timelines[False], timelines[True]
      self.assertEqual([t for _, t in old], [t for _, t in new])
      self.assertIn("openpilot crashed", [t for _, t in old])
      for (f_old, _), (f_new, _) in zip(old, new):
        self.assertTrue(0 <= f_new - f_old <= ALERT_STRIDE - 1)

  def test_one_shot_alerts_are_not_held_and_end_on_their_own_duration(self):
    counts = []
    for rated in (False, True):
      rig = DriverRig(self, rated)
      for frame in range(FRAMES):
        rig.step(frame, **traffic_mode(frame))
      counts.append(len([f for f, t in rig.timeline if t == "Traffic Mode enabled"]))
    self.assertGreaterEqual(counts[0], 300)
    self.assertEqual(counts[0], counts[1])           # shown for its own 3 s, never extended by the held re-add

  def test_stock_alert_never_loses_a_tie_to_a_held_driver_alert(self):
    # A Turning left banner (LOWEST) is up; a stock LOWEST alert starts in between two evaluations and must win at once.
    for rated in (False, True):
      rig = DriverRig(self, rated, LANE)
      stock = rig.ns["Alert"]("Stock", "", rig.ns["AlertStatus"].normal, rig.ns["AlertSize"].small, rig.ns["Priority"].LOWEST,
                              rig.ns["VisualAlert"].none, rig.ns["AudibleAlert"].none, 3.)
      stock.alert_type, stock.event_type = "stockLowest/permanent", rig.ns["ET"].PERMANENT
      for frame in range(400):
        c = cs(v_ego=5.)
        c.leftBlinker, c.rightBlinker = True, False
        if frame == 203:                            # one frame after an evaluation (frame % 5 == 2), inside the gap
          rig.am.add_many(frame, [stock])
        elif frame > 203:
          rig.am.add_many(frame, [stock])
        rig.step(frame, cs=c)
        if frame >= 203:
          self.assertEqual(rig.timeline[-1][1], "Stock", f"rated={rated} frame={frame}")


class OptionalRig:
  def __init__(self, test, rated):
    self.test = test
    self.ns, _, self.log, self.car = green_tests.TestPhase2Alerts._load_alert_and_sound_namespaces(None)
    self.api = SimpleNamespace(**self.ns)
    self.am = self.ns["AlertManager"]()
    self.store = green_tests.FakeStore()
    self.rate = RatedOptionalAlerts() if rated else None
    self.runtime = green.Phase2AlertRuntime(self.store)
    self.timeline = []
    model = self.log.ModelDataV2.new_message()
    model.position.x = [0., 100.]
    model.velocity.x = [5., 5.]
    model.velocity.t = [0., 10.]
    radar = self.log.RadarState.new_message()

    class SM(dict):
      def all_checks(self, services):
        return True
    self.sm = SM(modelV2=model, radarState=radar)
    self.sm.updated = {"modelV2": False}
    self.sm.recv_time = {"modelV2": 0., "radarState": 0.}
    self.model = model

  def step(self, frame, cs_kwargs):
    t = frame * 0.01
    model_frame = frame % 5 == 1                      # modelV2 at 20 Hz, out of phase with the limiter's own frames
    self.sm.updated = {"modelV2": model_frame}
    if model_frame:
      self.sm.recv_time = {"modelV2": t, "radarState": t}
    cs = self.car.CarState.new_message(canValid=True, **cs_kwargs)
    if self.rate is None:
      ok = green.dispatch_optional_alerts(self.runtime, self.am, frame, cs, self.sm, t, event_api=self.api)
    else:
      ok = self.rate.dispatch(self.runtime, self.am, frame, cs, self.sm, lambda: t, event_api=self.api)
    self.test.assertTrue(ok)
    self.am.process_alerts(frame, set())
    self.timeline.append((frame, getattr(self.am.current_alert, "alert_text_1", "") or ""))


class TestOptionalAlertRate(unittest.TestCase):
  def run_green(self, rated):
    rig = OptionalRig(self, rated)
    for frame in range(1000):
      # stopped for a light from frame 100 (the stop evidence needs ~1 s), the model releases at frame 400, the car rolls at 600
      stopped = 100 <= frame < 600
      rig.model.position.x = [0., 100. if frame >= 400 else 5.]
      rig.model.velocity.x = [0. if not frame >= 400 else 5., 0. if frame < 400 else 5.]
      rig.step(frame, dict(standstill=stopped, gearShifter="drive", vEgo=0. if stopped else 5.))
    return rig.timeline

  def test_green_light_same_onset_frame_and_bounded_clear(self):
    old, new = edges(self.run_green(False)), edges(self.run_green(True))
    self.assertEqual([t for _, t in old], [t for _, t in new])
    self.assertIn("Light turned green", [t for _, t in old], "scenario never fired Green Light")
    for (f_old, text), (f_new, _) in zip(old, new):
      self.assertGreaterEqual(f_new, f_old)
      # onset is on a modelV2 frame in both, so it does not move; a clear (eligibility lost) may take up to one limiter period
      self.assertLessEqual(f_new - f_old, 0 if text else ALERT_STRIDE - 1)

  def test_limiter_skips_frames_without_model_or_phase(self):
    rig = OptionalRig(self, True)
    calls = []
    real = green.dispatch_optional_alerts
    import openpilot.selfdrive.selfdrived.alert_rate as ar
    ar.dispatch_optional_alerts = lambda *a, **k: calls.append(a[2]) or True
    self.addCleanup(setattr, ar, "dispatch_optional_alerts", real)
    for frame in range(100):
      rig.step(frame, dict(standstill=False, gearShifter="drive", vEgo=5.))
    self.assertEqual(sorted(set(calls)), sorted({f for f in range(100) if f % 5 == 0 or f % 5 == 1}))


class TestLimiterContract(unittest.TestCase):
  def test_failure_disables_like_the_unlimited_dispatcher(self):
    class Boom:
      store = green_tests.FakeStore()

      def update(self, *a, **k):
        raise RuntimeError("boom")
    ns, _, log, car = green_tests.TestPhase2Alerts._load_alert_and_sound_namespaces(None)
    am = ns["AlertManager"]()
    sm = SimpleNamespace(updated={"modelV2": True})
    cs = car.CarState.new_message(canValid=True)
    self.assertFalse(RatedOptionalAlerts().dispatch(Boom(), am, 0, cs, sm, lambda: 0., event_api=SimpleNamespace(**ns)))
    self.assertFalse(RatedDriverAlerts().dispatch(Boom(), am, 0, cs, lambda: 0., True, False, False, False, False, None,
                                                  event_api=SimpleNamespace(**ns)))

  def test_selfdrived_uses_the_limiters_and_keeps_stock_calls_unlimited(self):
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "selfdrived.py").read_text()
    self.assertIn("self.bogpilot_optional_rate = RatedOptionalAlerts()", src)
    self.assertIn("self.bogpilot_driver_rate = RatedDriverAlerts()", src)
    update_alerts = src[src.index("def update_alerts"):src.index("def publish_selfdriveState")]
    # the stock add and process steps and the cruise chime run on every frame, outside the limiter
    self.assertIn("self.AM.add_many(self.sm.frame, alerts)", update_alerts)
    self.assertIn("dispatch_long_only_chime(", update_alerts)
    self.assertIn("self.AM.process_alerts(self.sm.frame, clear_event_types)", update_alerts)
    self.assertNotIn("if self.sm.frame %", update_alerts)


if __name__ == "__main__":
  unittest.main()


class TestNoMapDataStartupBanner(unittest.TestCase):
  def _run(self, store_data, has_maps, rated=True, extra_alert_frame=None):
    with tempfile.TemporaryDirectory() as td:
      from pathlib import Path
      from openpilot.system.bogpilot.osm.storage import OsmStorage
      st = OsmStorage(Path(td) / "osm")
      if has_maps:
        st.offline_dir.mkdir(parents=True)
        (st.offline_dir / "tile.bin").write_bytes(b"x")
      class _MapStore(driver_tests.FakeStore):
        def get(self, key, default=""):
          return self.values.get(key, default)
        def get_bool(self, key, default=False):
          v = self.values.get(key, default)
          return v in (True, "1", b"1")
        def toggle_bool(self, key):
          return self.get_bool(key, False)
      rig = DriverRig(self, rated, None)
      rig.rt.store = _MapStore(store_data)
      rig.rt._osm_storage = st
      # 12 seconds (1200 frames at 100 Hz): startup at frame 10 (0.10 s), no-map banner at frame 510 (5.10 s) -> 10.10 s
      for frame in range(1200):
        blocked = (extra_alert_frame is not None and extra_alert_frame <= frame < extra_alert_frame + 50)
        rig.step(frame, cs=cs(), warning_ok=True, blocked=blocked, startup=(frame == 10))
      return rig

  def test_shows_5s_silent_banner_right_after_startup_when_no_maps(self):
    store = {"CurveSpeedController": "1", "CSCMapCurvature": "1", "MapsSelected": ""}
    rig_unrated = self._run(store, has_maps=False, rated=False)
    rig_rated = self._run(store, has_maps=False, rated=True)
    seq_u = [t for _, t in edges(rig_unrated.timeline) if t]
    seq_r = [t for _, t in edges(rig_rated.timeline) if t]
    self.assertEqual(seq_u, ["Your m∞v", drv.NO_MAP_DATA_TOP])
    self.assertEqual(seq_r, seq_u)
    # Alert properties: silent, Priority.LOWEST, 5 s duration, exact wording across two lines
    a = drv.make_alert("NoMapData", event_api=rig_rated.api)
    self.assertEqual(a.alert_text_1, "Curve Speed Controller has no map data,")
    self.assertEqual(a.alert_text_2, "please download under Navigation > Maps")
    self.assertEqual(a.audible_alert, rig_rated.api.AudibleAlert.none)
    self.assertEqual(a.priority, rig_rated.api.Priority.LOWEST)
    self.assertEqual(a.duration, 500)

  def test_hidden_when_maps_downloaded_or_csc_map_off(self):
    # Region selected AND files present -> no banner
    rig_ok = self._run({"CurveSpeedController": "1", "CSCMapCurvature": "1", "MapsSelected": '{"states":["OH"]}'}, has_maps=True)
    self.assertEqual([t for _, t in edges(rig_ok.timeline) if t], ["Your m∞v"])
    # Region selected but NO files on disk -> banner DOES show
    rig_nofiles = self._run({"CurveSpeedController": "1", "CSCMapCurvature": "1", "MapsSelected": '{"states":["OH"]}'}, has_maps=False)
    self.assertEqual([t for _, t in edges(rig_nofiles.timeline) if t], ["Your m∞v", drv.NO_MAP_DATA_TOP])
    # CSCMapCurvature off -> no banner
    rig_mapoff = self._run({"CurveSpeedController": "1", "CSCMapCurvature": "0", "MapsSelected": ""}, has_maps=False)
    self.assertEqual([t for _, t in edges(rig_mapoff.timeline) if t], ["Your m∞v"])
    # CurveSpeedController off -> no banner
    rig_cscoff = self._run({"CurveSpeedController": "0", "CSCMapCurvature": "1", "MapsSelected": ""}, has_maps=False)
    self.assertEqual([t for _, t in edges(rig_cscoff.timeline) if t], ["Your m∞v"])

  def test_never_covers_or_delays_real_driving_alert(self):
    store = {"CurveSpeedController": "1", "CSCMapCurvature": "1", "LoudBlindspotAlert": "1", "MapsSelected": ""}
    rig = self._run(store, has_maps=False, rated=True, extra_alert_frame=550)
    # At frame 550 (midway through the no-map banner), LoudBlindspot immediately takes over
    self.assertEqual(rig.timeline[550][1], "Car Detected in Blindspot")
