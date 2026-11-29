"""A user-fixed AP1 model with no Mobileye frame on bus 2 (CarParams.flags AP1_NO_CAMERA): the dashcam alerts say why."""
from types import SimpleNamespace

from openpilot.selfdrive.selfdrived import events as ev
from opendbc.car.tesla_ap1.values import TeslaAp1Flags


def _cp(flags=0, brand="tesla_ap1"):
  return SimpleNamespace(brand=brand, flags=flags)


def _call(fn, cp):
  return fn(cp, SimpleNamespace(), None, False, 0, 0)


def test_flag_value_matches_opendbc():
  assert ev.AP1_NO_CAMERA_FLAG == int(TeslaAp1Flags.AP1_NO_CAMERA)
  assert ev.AP1_NO_CAMERA_FLAG != ev.PREAP_NO_PEDAL_FLAG


def test_no_camera_alerts_name_the_cause():
  cp = _cp(int(TeslaAp1Flags.AP1_NO_CAMERA))
  for fn in (ev.startup_no_control_alert, ev.dashcam_mode_alert):
    a = _call(fn, cp)
    assert a.alert_text_1 == "AP1 selected but no Autopilot camera found" and a.alert_text_2 == "Choose Pre-AP or Auto"


def test_plain_dashcam_alerts_unchanged():
  for flags, brand in ((0, "tesla_ap1"), (int(TeslaAp1Flags.PREAP_NO_PEDAL), "tesla_ap1"), (2, "tesla"), (0, "toyota")):
    cp = _cp(flags, brand)
    assert _call(ev.startup_no_control_alert, cp).alert_text_1 == "Dashcam mode"
    d = _call(ev.dashcam_mode_alert, cp)
    assert d.alert_text_1 == "Dashcam Mode" and d.alert_text_2 == "" and d.priority == ev.Priority.LOWEST


def test_events_use_the_callbacks():
  assert ev.EVENTS[ev.EventName.startupNoControl][ev.ET.PERMANENT] is ev.startup_no_control_alert
  assert ev.EVENTS[ev.EventName.dashcamMode][ev.ET.PERMANENT] is ev.dashcam_mode_alert
  assert ev.EVENTS[ev.EventName.startupNoControl][ev.ET.NO_ENTRY].alert_text_2 == "Dashcam mode"
