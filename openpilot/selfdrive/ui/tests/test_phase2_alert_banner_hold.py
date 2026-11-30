"""Green Light / Lead Departed banner minimum show time, with the current Alert/AlertManager source classes.

A shown banner keeps its 3 s AlertManager duration. During its first 1.0 s, losing eligibility (moving off,
forward-gear change, canValid or data freshness) does not remove it; after that it is removed as before.
Toggle off, Park/Reverse or a stock text alert remove it at once at any time.
"""
import ast
from collections import defaultdict
from dataclasses import dataclass
from enum import IntEnum
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

MODULE_PATH = Path(__file__).parents[1] / "bogpilot" / "phase2_alerts.py"
spec = importlib.util.spec_from_file_location("phase2_alerts_hold", MODULE_PATH)
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)

TEXT = {"GreenLightAlert": "Light turned green", "LeadDepartingAlert": "Lead departed"}


class FakeStore:
  def __init__(self, values=None):
    self.values = values or {}
  def get_bool(self, key, default=False):
    return self.values.get(key, default)


def load_alert_namespace():
  from openpilot.cereal import log
  from opendbc.car.structs import car
  root = MODULE_PATH.parents[3]
  ns = dict(IntEnum=IntEnum, DT_CTRL=.01, log=log, car=car, dataclass=dataclass, defaultdict=defaultdict)
  events = ast.parse((root / "selfdrive/selfdrived/events.py").read_text())
  nodes = [n for n in events.body if isinstance(n, ast.ClassDef) and n.name in {"Priority", "ET", "Alert"}]
  for name, val in dict(AlertStatus=log.SelfdriveState.AlertStatus, AlertSize=log.SelfdriveState.AlertSize,
                        VisualAlert=car.CarControl.HUDControl.VisualAlert, AudibleAlert=log.SelfdriveState.AudibleAlert).items():
    ns[name] = val
  exec(compile(ast.Module(body=nodes, type_ignores=[]), "current_events_classes", "exec"), ns)
  ns["EmptyAlert"] = ns["Alert"]("", "", ns["AlertStatus"].normal, ns["AlertSize"].none,
                                 ns["Priority"].LOWEST, ns["VisualAlert"].none, ns["AudibleAlert"].none, 0.)
  amtree = ast.parse((root / "selfdrive/selfdrived/alertmanager.py").read_text())
  nodes = [n for n in amtree.body if isinstance(n, ast.ClassDef) and n.name in {"AlertEntry", "AlertManager"}]
  exec(compile(ast.Module(body=nodes, type_ignores=[]), "current_alertmanager_classes", "exec"), ns)
  return ns


class TestBannerMinimumShowTime(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.ns = load_alert_namespace()
    cls.api = SimpleNamespace(**cls.ns)

  def step(self, am, frame, keys=(), **kw):
    m.add_to_alert_manager(am, frame, keys, event_api=self.api, **kw)
    am.process_alerts(frame, set())
    return am.current_alert

  def fire(self, key):
    am = self.ns["AlertManager"]()
    self.assertEqual(self.step(am, 0, (key,), gear="drive").alert_text_1, TEXT[key])
    return am

  def test_alert_definition_unchanged(self):
    for key in m.ACTIVE_ALERT_KEYS:
      a = m.make_alert(key, self.api)
      self.assertEqual(a.duration, 300)
      self.assertEqual(a.priority, self.ns["Priority"].LOWEST)
      self.assertEqual(a.alert_size, self.ns["AlertSize"].small)
    self.assertEqual(m.MIN_SHOW_FRAMES, 100)

  def test_moving_off_at_0p1s_holds_until_1s(self):
    for key in m.ACTIVE_ALERT_KEYS:
      with self.subTest(key=key):
        am = self.fire(key)
        for f in range(1, 10):
          self.assertEqual(self.step(am, f, gear="drive").alert_text_1, TEXT[key])
        for f in range(10, 100):
          self.assertEqual(self.step(am, f, eligible=False, gear="drive").alert_text_1, TEXT[key], f)
        self.assertIs(self.step(am, 100, eligible=False, gear="drive"), self.ns["EmptyAlert"])
        self.assertNotIn(f"bogpilot{key}/permanent", am.alerts)

  def test_other_eligibility_losses_hold(self):
    # canValid / freshness / neutral all arrive as eligible=False with a non-Park/Reverse gear.
    for key in m.ACTIVE_ALERT_KEYS:
      for gear in ("drive", "neutral", "sport", "low", None):
        with self.subTest(key=key, gear=gear):
          am = self.fire(key)
          self.assertEqual(self.step(am, 50, eligible=False, gear=gear).alert_text_1, TEXT[key])
          self.assertEqual(self.step(am, 99, eligible=False, gear=gear).alert_text_1, TEXT[key])
          self.assertIs(self.step(am, 100, eligible=False, gear=gear), self.ns["EmptyAlert"])

  def test_no_movement_keeps_full_3s(self):
    for key in m.ACTIVE_ALERT_KEYS:
      with self.subTest(key=key):
        am = self.fire(key)
        for f in range(1, 291):
          cur = self.step(am, f, gear="drive")
        self.assertEqual(cur.alert_text_1, TEXT[key])
        self.assertEqual(self.step(am, 300, gear="drive").alert_text_1, TEXT[key])
        self.assertIs(self.step(am, 301, gear="drive"), self.ns["EmptyAlert"])

  def test_toggle_off_removes_at_once(self):
    for key in m.ACTIVE_ALERT_KEYS:
      for eligible in (True, False):
        with self.subTest(key=key, eligible=eligible):
          am = self.fire(key)
          others = tuple(k for k in m.ACTIVE_ALERT_KEYS if k != key)
          self.assertIs(self.step(am, 10, enabled_keys=others, eligible=eligible, gear="drive"), self.ns["EmptyAlert"])
          self.assertNotIn(f"bogpilot{key}/permanent", am.alerts)

  def test_park_or_reverse_removes_at_once(self):
    for key in m.ACTIVE_ALERT_KEYS:
      for gear in ("park", "reverse"):
        for eligible in (True, False):
          with self.subTest(key=key, gear=gear, eligible=eligible):
            am = self.fire(key)
            self.assertIs(self.step(am, 10, eligible=eligible, gear=gear), self.ns["EmptyAlert"])
            self.assertNotIn(f"bogpilot{key}/permanent", am.alerts)

  def test_stock_text_alert_removes_at_once(self):
    ns = self.ns
    for key in m.ACTIVE_ALERT_KEYS:
      for eligible in (True, False):
        with self.subTest(key=key, eligible=eligible):
          am = self.fire(key)
          stock = ns["Alert"]("Brake hold", "", ns["AlertStatus"].normal, ns["AlertSize"].small,
                              ns["Priority"].LOWEST, ns["VisualAlert"].none, ns["AudibleAlert"].none, 1.)
          stock.alert_type = "stockText/permanent"
          stock.event_type = ns["ET"].PERMANENT
          am.add_many(10, [stock])
          self.assertIs(self.step(am, 10, eligible=eligible, gear="drive"), stock)
          self.assertNotIn(f"bogpilot{key}/permanent", am.alerts)
          # Never replayed once the stock alert ends inside the first second.
          self.assertIs(self.step(am, 111, eligible=eligible, gear="drive"), ns["EmptyAlert"])


class TestDispatchBannerHold(unittest.TestCase):
  """Through dispatch_optional_alerts with the real producer, so the gear really comes from carState."""
  @classmethod
  def setUpClass(cls):
    cls.ns = load_alert_namespace()
    cls.api = SimpleNamespace(**cls.ns)

  def _sm(self, model, radar):
    class SM(dict):
      def all_checks(self, services):
        return True
    sm = SM(modelV2=model, radarState=radar)
    sm.updated = {"modelV2": True}
    return sm

  def _dispatch(self, runtime, am, cs, sm, frame):
    t = frame / 100.
    sm.recv_time = {"modelV2": t, "radarState": t}
    self.assertTrue(m.dispatch_optional_alerts(runtime, am, frame, cs, sm, t, event_api=self.api))
    am.process_alerts(frame, set())
    return am.current_alert

  def _fire_green(self):
    from openpilot.cereal import log
    from opendbc.car.structs import car
    model = log.ModelDataV2.new_message()
    model.position.x = [0., 20.]
    model.velocity.x = [0., 0.]
    model.velocity.t = [0., 10.]
    radar = log.RadarState.new_message()
    radar.leadOne.present = False
    cs = car.CarState.new_message(standstill=True, gearShifter="drive", canValid=True, vEgo=0.)
    sm = self._sm(model, radar)
    runtime = m.Phase2AlertRuntime(FakeStore())
    am = self.ns["AlertManager"]()
    for i in range(30):
      self._dispatch(runtime, am, cs, sm, i * 5)
    model.position.x = [0., 100.]
    model.velocity.x = [5., 5.]
    for f in (150, 155, 160):
      cur = self._dispatch(runtime, am, cs, sm, f)
    self.assertEqual(cur.alert_text_1, TEXT["GreenLightAlert"])
    return runtime, am, sm, am.alerts["bogpilotGreenLightAlert/permanent"].start_frame

  def _fire_lead(self):
    from openpilot.cereal import log
    from opendbc.car.structs import car
    model = log.ModelDataV2.new_message()
    model.position.x = [0., 100.]
    model.velocity.x = [0., 0.]
    model.velocity.t = [0., 10.]
    radar = log.RadarState.new_message()
    radar.leadOne.present = True
    radar.leadOne.dRel = 10.
    radar.leadOne.radarTrackId = 3
    sm = self._sm(model, radar)
    runtime = m.Phase2AlertRuntime(FakeStore())
    am = self.ns["AlertManager"]()
    cs = car.CarState.new_message(standstill=False, gearShifter="drive", canValid=True, vEgo=5.)
    for i in range(30):
      self._dispatch(runtime, am, cs, sm, i * 5)
    cs = car.CarState.new_message(standstill=True, gearShifter="drive", canValid=True, vEgo=0.)
    self._dispatch(runtime, am, cs, sm, 150)
    radar.leadOne.dRel = 10.8
    radar.leadOne.vLead = 2.
    self._dispatch(runtime, am, cs, sm, 155)
    radar.leadOne.dRel = 11.2
    cur = self._dispatch(runtime, am, cs, sm, 160)
    self.assertEqual(cur.alert_text_1, TEXT["LeadDepartingAlert"])
    return runtime, am, sm, am.alerts["bogpilotLeadDepartingAlert/permanent"].start_frame

  def test_drive_off_after_0p1s_holds_until_1s(self):
    from opendbc.car.structs import car
    for key, fire in (("GreenLightAlert", self._fire_green), ("LeadDepartingAlert", self._fire_lead)):
      with self.subTest(key=key):
        runtime, am, sm, start = fire()
        moving = car.CarState.new_message(standstill=False, gearShifter="drive", canValid=True, vEgo=.14)
        for f in range(start + 10, start + 100):
          self.assertEqual(self._dispatch(runtime, am, moving, sm, f).alert_text_1, TEXT[key], f - start)
        self.assertNotEqual(self._dispatch(runtime, am, moving, sm, start + 100).alert_text_1, TEXT[key])
        self.assertNotIn(f"bogpilot{key}/permanent", am.alerts)

  def test_park_and_reverse_drop_at_once(self):
    from opendbc.car.structs import car
    for key, fire in (("GreenLightAlert", self._fire_green), ("LeadDepartingAlert", self._fire_lead)):
      for gear in ("park", "reverse"):
        with self.subTest(key=key, gear=gear):
          runtime, am, sm, start = fire()
          cs = car.CarState.new_message(standstill=True, gearShifter=gear, canValid=True, vEgo=0.)
          self.assertNotEqual(self._dispatch(runtime, am, cs, sm, start + 10).alert_text_1, TEXT[key])
          self.assertNotIn(f"bogpilot{key}/permanent", am.alerts)

  def test_saved_off_drops_at_once(self):
    from opendbc.car.structs import car
    for key, fire in (("GreenLightAlert", self._fire_green), ("LeadDepartingAlert", self._fire_lead)):
      with self.subTest(key=key):
        runtime, am, sm, start = fire()
        runtime.store = FakeStore({key: False})
        moving = car.CarState.new_message(standstill=False, gearShifter="drive", canValid=True, vEgo=.14)
        self.assertNotEqual(self._dispatch(runtime, am, moving, sm, start + 10).alert_text_1, TEXT[key])
        self.assertNotIn(f"bogpilot{key}/permanent", am.alerts)


if __name__ == "__main__":
  unittest.main()
