"""Forced-stop alerts: "Stopping in ..." countdown and "Holding at a forced stop".

Detector rules, wording and rounding, alert style (status, priority, sound), the pedal/accel release, and the full chain
from the real stopping runtime (ForceStops toggle group) to the alert requests. Real Alert/AlertManager source is
executed through the same AST loader the other driver-alert tests use. Not a process, audio-device or render test.
"""
from dataclasses import replace
import importlib.util
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest

import openpilot.selfdrive.ui.tests.test_phase2_driver_alerts as base
import openpilot.selfdrive.ui.tests.test_phase2_alerts as green_tests

m = base.m
inp, cs, FakePlanSM, FakeStore = base.inp, base.cs, base.FakePlanSM, base.FakeStore

BANNER_PATH = Path(m.__file__).parents[1] / "onroad" / "bogpilot" / "alert_banner_logic.py"
_spec = importlib.util.spec_from_file_location("alert_banner_logic_fs", BANNER_PATH)
L = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = L
_spec.loader.exec_module(L)

FT = 3.28084


def forced(t, v, length=60., **kw):
  return inp(t, plan_valid=True, forcing_stop=True, forcing_length=length, v_ego=v, **kw)


class TestDistanceText(unittest.TestCase):
  def test_feet_steps(self):
    for metres, text in ((200 / FT, "Stopping in 200 ft"), (183 / FT, "Stopping in 180 ft"), (151 / FT, "Stopping in 150 ft"),
                         (148 / FT, "Stopping in 150 ft"), (100 / FT, "Stopping in 100 ft"), (47 / FT, "Stopping in 45 ft"),
                         (31 / FT, "Stopping in 30 ft"), (29 / FT, "Stopping in 29 ft"), (12 / FT, "Stopping in 12 ft"),
                         (2 / FT, "Stopping in 2 ft"), (1.4 / FT, "Stopping now"), (0., "Stopping now")):
      self.assertEqual(m.stopping_distance_text(metres, False), text, metres)

  def test_metre_steps(self):
    for metres, text in ((250., "Stopping in 250 m"), (104., "Stopping in 100 m"), (99., "Stopping in 100 m"),
                         (47., "Stopping in 45 m"), (20., "Stopping in 20 m"), (17.4, "Stopping in 17 m"),
                         (3.2, "Stopping in 3 m"), (0.6, "Stopping in 1 m"), (0.4, "Stopping now")):
      self.assertEqual(m.stopping_distance_text(metres, True), text, metres)

  def test_countdown_never_increases_as_distance_falls_and_is_ascii(self):
    for metric in (False, True):
      last = None
      for i in range(4000, 0, -1):
        text = m.stopping_distance_text(i / 10., metric)
        self.assertTrue(text.isascii())
        if text == "Stopping now":
          continue
        n = int(text.split()[2])
        if last is not None:
          self.assertLessEqual(n, last, (metric, i))
        last = n


class TestHoldDetector(unittest.TestCase):
  def test_moving_shows_countdown_then_hold_after_half_a_second_stopped(self):
    d = m.DriverAlerts()
    self.assertEqual(d.update(forced(0., 8., 40.)), (("StoppingIn", 40.),))
    self.assertEqual(d.update(forced(.5, .05, 1.)), (("StoppingIn", 1.),))          # just stopped: not yet
    self.assertEqual(d.update(forced(.99, .0, 0.)), (("StoppingIn", 0.),))          # 0.49 s still
    self.assertEqual(d.update(forced(1.0, .0, 0.)), (("HoldingForcedStop", None),))
    self.assertEqual(d.update(forced(30., .0, 0.)), (("HoldingForcedStop", None),))

  def test_ap1_never_sets_standstill_so_wheel_speed_alone_holds(self):
    d = m.DriverAlerts()
    for t in (0., .3, .6):
      out = d.update(forced(t, 0., 0., standstill=False))
    self.assertEqual(out, (("HoldingForcedStop", None),))

  def test_standstill_flag_also_counts(self):
    d = m.DriverAlerts()
    for t in (0., .6):
      out = d.update(forced(t, .3, 0., standstill=True))
    self.assertEqual(out, (("HoldingForcedStop", None),))

  def test_hold_hysteresis_creep_does_not_flicker_but_real_motion_returns_to_countdown(self):
    d = m.DriverAlerts()
    d.update(forced(0., 0., 0.))
    self.assertEqual(d.update(forced(.6, 0., 0.)), (("HoldingForcedStop", None),))
    self.assertEqual(d.update(forced(.7, .3, 0.)), (("HoldingForcedStop", None),))   # creep below 0.5 m/s: stays
    self.assertEqual(d.update(forced(.8, .6, 2.)), (("StoppingIn", 2.),))           # clearly moving
    self.assertEqual(d.update(forced(.9, 0., 0.)), (("StoppingIn", 0.),))           # needs 0.5 s again
    self.assertEqual(d.update(forced(1.5, 0., 0.)), (("HoldingForcedStop", None),))

  def test_release_by_gas_or_accel_button_clears_the_same_frame(self):
    for kw in ({"gas_pressed": True}, {"accel_pressed": True}):
      d = m.DriverAlerts()
      d.update(forced(0., 0., 0.))
      self.assertEqual(d.update(forced(.6, 0., 0.)), (("HoldingForcedStop", None),))
      self.assertEqual(d.update(forced(.61, 0., 0., **kw)), ())
      self.assertEqual(d.update(forced(.62, 0., 0., **kw)), ())
      # the planner release (forcingStop false) keeps it cleared once the pedal is up
      self.assertEqual(d.update(inp(.7, plan_valid=True, forcing_stop=False, v_ego=0.)), ())
      # a new forced stop starts from the countdown again, hold needs its half second
      self.assertEqual(d.update(forced(5., 0., 0.)), (("StoppingIn", 0.),))
      # pedal during the approach also silences the countdown immediately
      self.assertEqual(d.update(forced(5.1, 6., 20., **kw)), ())

  def test_not_engaged_stale_plan_or_bad_values_never_alert(self):
    d = m.DriverAlerts()
    d.update(forced(0., 0., 0.))
    d.update(forced(.6, 0., 0.))
    self.assertEqual(d.update(replace(forced(.7, 0., 0.), warning_ok=False)), ())
    self.assertEqual(d.update(replace(forced(.8, 0., 0.), plan_valid=False)), ())
    for bad in (math.nan, math.inf, -1.):
      self.assertEqual(d.update(forced(.9, 0., bad)), ())
    self.assertEqual(d.update(forced(1.0, math.nan, 5.)), ())
    # the hold does not survive an interruption
    self.assertEqual(d.update(forced(1.1, 0., 0.)), (("StoppingIn", 0.),))

  def test_no_forced_stop_means_no_alert_at_standstill(self):
    d = m.DriverAlerts()
    for t in (0., .6, 5.):
      self.assertEqual(d.update(inp(t, plan_valid=True, forcing_stop=False, forcing_length=0., v_ego=0., standstill=True)), ())

  def test_nan_time_resets_state(self):
    d = m.DriverAlerts()
    d.update(forced(0., 0., 0.))
    d.update(forced(.6, 0., 0.))
    self.assertTrue(d.holding)
    self.assertEqual(d.update(forced(math.nan, 0., 0.)), ())
    self.assertFalse(d.holding)
    self.assertIsNone(d.still_since)


class TestAlertStyle(unittest.TestCase):
  def setUp(self):
    self.ns, self.sndns, self.log, self.car = green_tests.TestPhase2Alerts._load_alert_and_sound_namespaces(None)
    self.api = type("Api", (), self.ns)
    self.AudibleAlert = self.log.SelfdriveState.AudibleAlert

  def test_stopping_in_style(self):
    for metric, text in ((False, "Stopping in 150 ft"), (True, "Stopping in 45 m")):
      a = m.make_alert("StoppingIn", 45.72 if not metric else 45., metric, self.api)
      self.assertEqual(a.alert_text_1, text)
      self.assertEqual(a.alert_text_2, "Press the accelerator pedal or 'Resume' button to override")
      self.assertEqual(a.alert_status, self.ns["AlertStatus"].userPrompt)
      self.assertEqual(a.alert_size, self.ns["AlertSize"].mid)
      self.assertEqual(a.priority, self.ns["Priority"].LOWER)
      self.assertEqual(a.audible_alert, self.AudibleAlert.prompt)
      self.assertEqual(a.alert_type, "bogpilotStoppingIn/warning")
      self.assertEqual(a.event_type, "warning")
      self.assertEqual(a.duration, 10)       # 0.1 s: a release clears within a frame or two

  def test_hold_style_is_silent_and_dark(self):
    a = m.make_alert("HoldingForcedStop", None, False, self.api)
    self.assertEqual(a.alert_text_1, "Holding at a forced stop")
    self.assertEqual(a.alert_text_2, "Press the accelerator pedal or 'Resume' button to go")
    self.assertEqual(a.alert_status, self.ns["AlertStatus"].normal)
    self.assertEqual(a.alert_size, self.ns["AlertSize"].mid)
    self.assertEqual(a.priority, self.ns["Priority"].LOWER)
    self.assertEqual(a.audible_alert, self.AudibleAlert.none)
    self.assertEqual(a.alert_type, "bogpilotHoldingForcedStop/warning")
    self.assertEqual(a.duration, 10)

  def test_priority_is_below_every_stock_safety_alert_priority(self):
    P = self.ns["Priority"]
    a, b = m.make_alert("StoppingIn", 10., False, self.api), m.make_alert("HoldingForcedStop", None, False, self.api)
    self.assertLess(a.priority, P.LOW)
    self.assertLess(b.priority, P.LOW)
    self.assertGreater(a.priority, P.LOWEST)       # still above the Green Light / Lead Departed / turning cues

  def test_banner_colours_come_from_the_existing_redesign_banner(self):
    stop = m.make_alert("StoppingIn", 10., False, self.api)
    hold = m.make_alert("HoldingForcedStop", None, False, self.api)
    c3x = (30.0, 30.0, 2100.0, 1020.0)
    ps = L.plan_alert(L.AlertIn(stop.alert_text_1, stop.alert_text_2, int(stop.alert_size), int(stop.alert_status), stop.alert_type),
                      c3x, started=True, redesign=True)
    ph = L.plan_alert(L.AlertIn(hold.alert_text_1, hold.alert_text_2, int(hold.alert_size), int(hold.alert_status), hold.alert_type),
                      c3x, started=True, redesign=True)
    self.assertEqual((ps.mode, ph.mode), (L.MODE_BANNER, L.MODE_BANNER))
    self.assertTrue(ps.use_native_fill)           # prompt status keeps the stock orange (#DA6F25)
    self.assertFalse(ph.use_native_fill)          # normal status uses the dark BogPilot panel
    self.assertEqual(L.NORMAL_BANNER_FILL, (14, 17, 22, 215))

  def test_texts_fit_the_banner_font_atlas(self):
    for a in (m.make_alert("StoppingIn", 300., False, self.api), m.make_alert("HoldingForcedStop", None, False, self.api)):
      self.assertTrue((a.alert_text_1 + a.alert_text_2).isascii())
      self.assertLess(len(a.alert_text_1), 30)


class TestRuntimeAndDispatch(unittest.TestCase):
  def setUp(self):
    self.ns, self.sndns, self.log, self.car = green_tests.TestPhase2Alerts._load_alert_and_sound_namespaces(None)
    self.api = type("Api", (), self.ns)

  def dispatch(self, rt, am, frame, now, car_state, metric=False, warning_ok=True):
    self.assertTrue(m.dispatch_driver_alerts(rt, am, frame, car_state, now, warning_ok, metric, event_api=self.api))
    am.process_alerts(frame, set() if warning_ok else {self.ns["ET"].WARNING})

  def test_countdown_to_hold_to_pedal_release_through_the_alert_manager(self):
    sm = FakePlanSM()
    rt = m.DriverAlertRuntime(None, FakeStore(), sm)
    am = self.ns["AlertManager"]()
    frame, t = 100, 1.0
    sm.publish(t, forcingStop=True, forcingStopLength=60.)
    self.dispatch(rt, am, frame, t, cs(v_ego=12.))
    self.assertEqual(am.current_alert.alert_text_1, "Stopping in 200 ft")
    start = am.alerts["bogpilotStoppingIn/warning"].start_frame
    for v, length in ((9., 40.), (5., 20.), (2., 6.), (0.2, 1.0)):
      frame, t = frame + 1, t + .05
      sm.publish(t, forcingStop=True, forcingStopLength=length)
      self.dispatch(rt, am, frame, t, cs(v_ego=v))
      self.assertEqual(am.current_alert.alert_type, "bogpilotStoppingIn/warning")
      self.assertEqual(am.alerts["bogpilotStoppingIn/warning"].start_frame, start)   # one alert, one chime
    for _ in range(30):
      frame, t = frame + 1, t + .05
      sm.publish(t, forcingStop=True, forcingStopLength=0.)
      self.dispatch(rt, am, frame, t, cs(v_ego=0.))
    self.assertEqual(am.current_alert.alert_text_1, "Holding at a forced stop")
    # gas pressed: gone in the very next frame, before any new plan message
    frame, t = frame + 1, t + .01
    self.dispatch(rt, am, frame, t, cs(v_ego=0., gas=True))
    frame, t = frame + 1, t + .01             # one selfdrived frame (10 ms) for the entry's own end frame
    self.dispatch(rt, am, frame, t, cs(v_ego=0., gas=True))
    self.assertEqual(am.current_alert.alert_text_1, "")
    # accel button on a fresh hold
    for _ in range(30):
      frame, t = frame + 1, t + .05
      sm.publish(t, forcingStop=True, forcingStopLength=0.)
      self.dispatch(rt, am, frame, t, cs(v_ego=0.))
    self.assertEqual(am.current_alert.alert_text_1, "Holding at a forced stop")
    frame, t = frame + 1, t + .01
    self.dispatch(rt, am, frame, t, cs(v_ego=0., accel=True))
    frame, t = frame + 1, t + .01
    self.dispatch(rt, am, frame, t, cs(v_ego=0., accel=True))
    self.assertEqual(am.current_alert.alert_text_1, "")
    # planner releases: cleared
    frame, t = frame + 1, t + .05
    sm.publish(t, forcingStop=False, forcingStopLength=0.)
    self.dispatch(rt, am, frame, t, cs(v_ego=0.))
    frame, t = frame + 1, t + .01
    self.dispatch(rt, am, frame, t, cs(v_ego=0.))
    self.assertEqual(am.current_alert.alert_text_1, "")

  def test_disengaging_clears_the_hold(self):
    sm = FakePlanSM()
    rt = m.DriverAlertRuntime(None, FakeStore(), sm)
    am = self.ns["AlertManager"]()
    for i in range(14):
      sm.publish(1.0 + i * .05, forcingStop=True, forcingStopLength=0.)
      self.dispatch(rt, am, 100 + i, 1.0 + i * .05, cs(v_ego=0.))
    self.assertEqual(am.current_alert.alert_text_1, "Holding at a forced stop")
    sm.publish(2.0, forcingStop=True, forcingStopLength=0.)
    self.dispatch(rt, am, 200, 2.0, cs(v_ego=0.), warning_ok=False)
    self.assertEqual(am.current_alert.alert_text_1, "")

  def test_stock_alert_in_front_is_never_replaced(self):
    sm = FakePlanSM()
    rt = m.DriverAlertRuntime(None, FakeStore(), sm)
    am = self.ns["AlertManager"]()
    stock = self.ns["Alert"]("Pay Attention", "", self.ns["AlertStatus"].userPrompt, self.ns["AlertSize"].small,
                             self.ns["Priority"].LOW, self.ns["VisualAlert"].none, self.ns["AudibleAlert"].none, 3.)
    stock.alert_type, stock.event_type = "preDriverDistracted/warning", "warning"
    for i in range(14):
      sm.publish(1.0 + i * .05, forcingStop=True, forcingStopLength=0.)
      am.add_many(100 + i, [stock])
      self.dispatch(rt, am, 100 + i, 1.0 + i * .05, cs(v_ego=0.))
      self.assertEqual(am.current_alert.alert_type, "preDriverDistracted/warning")


# ---- toggle group: the planner flag the alerts follow is False unless the whole ForceStops chain is on ---------------------
class UnknownCompiledKeys:
  def all_keys(self):
    return []


class TestToggleGate(unittest.TestCase):
  def setUp(self):
    from opendbc.car.structs import car
    from openpilot.common.bogpilot_store import ParamStore
    self.tmp = tempfile.TemporaryDirectory()
    self.old = os.environ.get("BOGPILOT_PARAMS_DIR")
    os.environ["BOGPILOT_PARAMS_DIR"] = self.tmp.name
    self.store = ParamStore(params=UnknownCompiledKeys())
    cp = car.CarParams.new_message()
    cp.openpilotLongitudinalControl = True
    cp.stopAccel = -2
    cp.brand = "tesla"
    cp.carFingerprint = "TESLA_AP1_MODELS"
    self.cp = cp

  def tearDown(self):
    if self.old is None:
      os.environ.pop("BOGPILOT_PARAMS_DIR", None)
    else:
      os.environ["BOGPILOT_PARAMS_DIR"] = self.old
    self.tmp.cleanup()

  def run_stop(self, v=10., steps=60, length=60.):
    from openpilot.selfdrive.controls.lib.phase3_long_stopping import LongStoppingRuntime, ModelStopInputs
    rt = LongStoppingRuntime(self.store, self.cp)
    det = m.DriverAlerts()
    inputs = ModelStopInputs(True, True, length, 10., True)
    seen = set()
    for i in range(steps):
      r = rt.arbitrate_force_stop(12., model_stop=inputs, longitudinal_active=True, gas_pressed=False, accel_pressed=False,
                                  standstill=False, v_ego=v)
      out = det.update(inp(i * .05, plan_valid=True, forcing_stop=r.forcing_stop, forcing_length=r.tracked_model_length, v_ego=v))
      seen.update(name for name, _ in out)
    return seen

  def test_toggles_off_is_stock_no_alerts(self):
    self.assertEqual(self.run_stop(), set())            # nothing adopted, ForceStops off

  def test_forcestops_group_gates_the_alerts(self):
    from openpilot.selfdrive.ui.bogpilot.phase3_stopping_settings import StoppingSettingsModel, StoppingCapabilities
    ui = StoppingSettingsModel(self.store, self.cp, StoppingCapabilities(force_stop_inputs=True), lambda: True)
    self.assertTrue(ui.change("qol", "ForceStops", True))
    self.assertEqual(self.run_stop(), {"StoppingIn"})
    self.assertEqual(self.run_stop(v=0.), {"StoppingIn", "HoldingForcedStop"})
    self.assertTrue(ui.change("qol", "ForceStops", False))   # the group off again: back to stock
    self.assertEqual(self.run_stop(), set())
    self.assertEqual(self.run_stop(v=0.), set())


if __name__ == "__main__":
  unittest.main()
