"""Tests for the boot-time missing Wi-Fi check (wifi_boot_check) and its Wi-Fi settings message."""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from openpilot.system.ui.lib import wifi_boot_check as wbc
from openpilot.system.ui.lib.wifi_boot_check import (ALERT_KEY, DISABLED, FOUND, MISSING, MISSING_MESSAGE,
                                                    RECOVERING, WAITING, WifiBootCheck)

ROOT = Path(__file__).resolve().parents[5]


class FakeClock:
  def __init__(self):
    self.t = 1000.0

  def __call__(self):
    return self.t


class Recorder:
  def __init__(self, recover_result=True, offroad=True, alert_set=False):
    self.recover_calls = 0
    self.recover_result = recover_result
    self.offroad = offroad
    self.alerts: list[bool] = []
    self.alert_set = alert_set
    self.alert_reads = 0

  def recover(self):
    self.recover_calls += 1
    return self.recover_result

  def set_alert(self, show):
    self.alerts.append(show)
    self.alert_set = show

  def alert_is_set(self):
    self.alert_reads += 1
    return self.alert_set

  def is_offroad(self):
    return self.offroad


def make(rec: Recorder, clock: FakeClock, enabled=True, grace=30.0):
  return WifiBootCheck(enabled=enabled, clock=clock, grace=grace, recover=rec.recover, set_alert=rec.set_alert,
                       alert_is_set=rec.alert_is_set, is_offroad=rec.is_offroad)


def poll_missing(check, clock, seconds, step=1.0):
  end = clock.t + seconds
  while clock.t < end:
    check.on_missing()
    clock.t += step


class TestWifiBootCheck(unittest.TestCase):
  def test_normal_boot_device_within_grace_no_action(self):
    clock, rec = FakeClock(), Recorder()
    check = make(rec, clock)
    poll_missing(check, clock, 7)  # cold boot: wlan0 around t+7 s
    check.on_found()
    self.assertEqual(check.state, FOUND)
    self.assertEqual(rec.recover_calls, 0)
    self.assertEqual(rec.alerts, [])
    self.assertFalse(check.missing)

  def test_normal_boot_device_immediately_only_one_stale_read(self):
    clock, rec = FakeClock(), Recorder()
    check = make(rec, clock)
    check.on_found()
    check.on_found()
    self.assertEqual(rec.alert_reads, 1)
    self.assertEqual(rec.alerts, [])

  def test_just_before_grace_no_action(self):
    clock, rec = FakeClock(), Recorder()
    check = make(rec, clock)
    poll_missing(check, clock, 29)
    self.assertEqual(check.state, WAITING)
    self.assertEqual(rec.recover_calls, 0)
    check.on_found()
    self.assertEqual(rec.alerts, [])

  def test_timeout_one_recovery_then_alert(self):
    clock, rec = FakeClock(), Recorder(recover_result=True)
    check = make(rec, clock)
    poll_missing(check, clock, 31)
    self.assertEqual(rec.recover_calls, 1)
    self.assertEqual(check.state, RECOVERING)
    self.assertEqual(rec.alerts, [])
    poll_missing(check, clock, 29)
    self.assertEqual(check.state, RECOVERING)
    self.assertEqual(rec.alerts, [])
    poll_missing(check, clock, 2)
    self.assertEqual(check.state, MISSING)
    self.assertEqual(rec.alerts, [True])
    self.assertTrue(check.missing)
    # stays missing, alert not re-written every second, recovery never repeated
    poll_missing(check, clock, 120)
    self.assertEqual(rec.alerts, [True])
    self.assertEqual(rec.recover_calls, 1)

  def test_recovery_succeeds_within_second_grace_no_alert(self):
    clock, rec = FakeClock(), Recorder(recover_result=True)
    check = make(rec, clock)
    poll_missing(check, clock, 40)
    self.assertEqual(check.state, RECOVERING)
    check.on_found()
    self.assertEqual(check.state, FOUND)
    self.assertEqual(rec.alerts, [])

  def test_recovery_not_permitted_alerts_right_away(self):
    clock, rec = FakeClock(), Recorder(recover_result=False)
    check = make(rec, clock)
    poll_missing(check, clock, 31)
    self.assertEqual(rec.recover_calls, 1)
    self.assertEqual(check.state, MISSING)
    self.assertEqual(rec.alerts, [True])

  def test_onroad_skips_recovery_and_alerts(self):
    clock, rec = FakeClock(), Recorder(offroad=False)
    check = make(rec, clock)
    poll_missing(check, clock, 31)
    self.assertEqual(rec.recover_calls, 0)
    self.assertEqual(rec.alerts, [True])

  def test_alert_cleared_when_device_appears_after_alert(self):
    clock, rec = FakeClock(), Recorder(recover_result=True)
    check = make(rec, clock)
    poll_missing(check, clock, 61)
    self.assertEqual(rec.alerts, [True])
    check.on_found()
    self.assertEqual(rec.alerts, [True, False])
    self.assertEqual(check.state, FOUND)
    self.assertFalse(check.missing)

  def test_stale_alert_cleared_on_next_boot_when_device_present(self):
    clock, rec = FakeClock(), Recorder(alert_set=True)
    check = make(rec, clock)
    check.on_found()
    self.assertEqual(rec.alerts, [False])

  def test_pc_never_recovers_or_alerts(self):
    clock, rec = FakeClock(), Recorder(alert_set=True)
    check = make(rec, clock, enabled=False)
    self.assertEqual(check.state, DISABLED)
    poll_missing(check, clock, 600)
    check.on_found()
    self.assertEqual(check.state, DISABLED)
    self.assertEqual(rec.recover_calls, 0)
    self.assertEqual(rec.alerts, [])
    self.assertEqual(rec.alert_reads, 0)
    self.assertFalse(check.missing)

  def test_default_enabled_follows_comma_hardware(self):
    with mock.patch.object(wbc, "is_comma_hardware", return_value=False):
      self.assertEqual(WifiBootCheck().state, DISABLED)
    with mock.patch.object(wbc, "is_comma_hardware", return_value=True):
      self.assertEqual(WifiBootCheck().state, WAITING)

  def test_params_failures_never_raise(self):
    clock = FakeClock()
    boom = mock.Mock(side_effect=RuntimeError("params unavailable"))
    check = WifiBootCheck(enabled=True, clock=clock, recover=boom, set_alert=boom, alert_is_set=boom, is_offroad=boom)
    poll_missing(check, clock, 120)
    self.assertEqual(check.state, MISSING)
    check.on_found()
    self.assertEqual(check.state, FOUND)

  def test_alert_set_failure_then_found_still_tries_clear(self):
    clock, rec = FakeClock(), Recorder(recover_result=False)
    failing = mock.Mock(side_effect=[RuntimeError("nope"), None])
    check = WifiBootCheck(enabled=True, clock=clock, recover=rec.recover, set_alert=failing,
                          alert_is_set=lambda: True, is_offroad=rec.is_offroad)
    poll_missing(check, clock, 31)
    self.assertEqual(check.state, MISSING)
    check.on_found()
    self.assertEqual(failing.call_args_list[-1], mock.call(False))


class TestRestartWifiService(unittest.TestCase):
  def setUp(self):
    import tempfile
    self.dir = tempfile.mkdtemp()
    self.marker = os.path.join(self.dir, "marker")

  def test_restart_once_per_boot(self):
    ok = mock.Mock(returncode=0, stdout="loaded\n", stderr="")
    with mock.patch.object(wbc.subprocess, "run", return_value=ok) as run:
      self.assertTrue(wbc.restart_wifi_service(self.marker))
      self.assertFalse(wbc.restart_wifi_service(self.marker))
    cmds = [c.args[0] for c in run.call_args_list]
    self.assertEqual(cmds[-1], ["sudo", "-n", "systemctl", "restart", "wifi.service"])
    self.assertEqual(sum(1 for c in cmds if "restart" in c), 1)
    for c in run.call_args_list:
      self.assertIn("timeout", c.kwargs)

  def test_sudo_not_permitted_skips_restart(self):
    denied = mock.Mock(returncode=1, stdout="", stderr="sudo: a password is required")
    with mock.patch.object(wbc.subprocess, "run", return_value=denied) as run:
      self.assertFalse(wbc.restart_wifi_service(self.marker))
    self.assertEqual(run.call_count, 1)

  def test_service_not_loaded_skips_restart(self):
    missing = mock.Mock(returncode=0, stdout="not-found\n", stderr="")
    with mock.patch.object(wbc.subprocess, "run", return_value=missing) as run:
      self.assertFalse(wbc.restart_wifi_service(self.marker))
    self.assertEqual(run.call_count, 1)

  def test_timeout_is_swallowed(self):
    import subprocess
    with mock.patch.object(wbc.subprocess, "run", side_effect=subprocess.TimeoutExpired("sudo", 20)):
      self.assertFalse(wbc.restart_wifi_service(self.marker))


class TestAlertDefinition(unittest.TestCase):
  def test_alert_registered_and_text(self):
    alerts = json.loads((ROOT / "openpilot/selfdrive/selfdrived/alerts_offroad.json").read_text())
    self.assertIn(ALERT_KEY, alerts)
    self.assertEqual(alerts[ALERT_KEY]["text"], MISSING_MESSAGE)
    self.assertIn(f'{{"{ALERT_KEY}", {{CLEAR_ON_MANAGER_START, JSON}}}}',
                  (ROOT / "openpilot/common/params_keys.h").read_text())
    for phrase in ("didn't initialize on this boot", "AGNOS update", "10 seconds", "full power cycle"):
      self.assertIn(phrase, MISSING_MESSAGE)


class TestWifiManagerIntegration(unittest.TestCase):
  def _wm(self, sequence):
    from openpilot.system.ui.lib.wifi_manager import WifiManager
    wm = WifiManager.__new__(WifiManager)
    wm._exit = False
    wm._wifi_device = None
    wm._boot_check = None
    wm._scan_thread = mock.Mock(**{"is_alive.return_value": False})
    wm._state_thread = mock.Mock(**{"is_alive.return_value": False})
    wm._router_main = None
    wm._conn_monitor = None
    it = iter(sequence)

    def get_adapter(_t):
      try:
        v = next(it)
      except StopIteration:
        wm._exit = True
        return None
      if v == "stop":
        wm._exit = True
        return None
      return v
    wm._get_adapter = get_adapter
    return wm

  def test_wait_loop_reports_missing_then_clears(self):
    clock, rec = FakeClock(), Recorder(recover_result=True)
    check = make(rec, clock)

    def sleep(_s):
      clock.t += 1.0
    wm = self._wm([None] * 65 + ["/org/freedesktop/NetworkManager/Devices/1"])
    with mock.patch("openpilot.system.ui.lib.wifi_manager.WifiBootCheck", return_value=check), \
         mock.patch("openpilot.system.ui.lib.wifi_manager.time.sleep", side_effect=sleep):
      # missing flag visible while waiting after the alert
      orig = check.on_missing

      def on_missing():
        orig()
        if check.missing:
          self.assertTrue(wm.wifi_hardware_missing)
      check.on_missing = on_missing
      wm._wait_for_wifi_device()
    self.assertEqual(wm._wifi_device, "/org/freedesktop/NetworkManager/Devices/1")
    self.assertEqual(rec.recover_calls, 1)
    self.assertEqual(rec.alerts, [True, False])
    self.assertFalse(wm.wifi_hardware_missing)

  def test_wait_loop_normal_boot(self):
    clock, rec = FakeClock(), Recorder()
    check = make(rec, clock)
    wm = self._wm([None] * 5 + ["/org/freedesktop/NetworkManager/Devices/1"])
    with mock.patch("openpilot.system.ui.lib.wifi_manager.WifiBootCheck", return_value=check), \
         mock.patch("openpilot.system.ui.lib.wifi_manager.time.sleep", side_effect=lambda s: setattr(clock, "t", clock.t + s)):
      wm._wait_for_wifi_device()
    self.assertIsNotNone(wm._wifi_device)
    self.assertEqual(rec.recover_calls, 0)
    self.assertEqual(rec.alerts, [])
    self.assertFalse(wm.wifi_hardware_missing)


class TestWifiSettingsMessage(unittest.TestCase):
  def test_empty_list_shows_missing_message_when_flagged(self):
    src = (ROOT / "openpilot/system/ui/widgets/network.py").read_text()
    self.assertIn("if self._wifi_manager.wifi_hardware_missing:", src)
    self.assertIn("self._draw_centered_lines(rect, tr(self._wifi_manager.wifi_hardware_missing_message))", src)
    self.assertIn('gui_label(rect, tr("Scanning Wi-Fi networks..."), 72, alignment=TextAlignment.CENTER)', src)

  def test_manager_message_matches(self):
    from openpilot.system.ui.lib.wifi_manager import WifiManager
    wm = WifiManager.__new__(WifiManager)
    wm._exit = True
    self.assertEqual(wm.wifi_hardware_missing_message, MISSING_MESSAGE)
    wm._boot_check = None
    wm._wifi_device = None
    self.assertFalse(wm.wifi_hardware_missing)
    wm._boot_check = mock.Mock(missing=True)
    self.assertTrue(wm.wifi_hardware_missing)
    wm._wifi_device = "/org/freedesktop/NetworkManager/Devices/1"
    self.assertFalse(wm.wifi_hardware_missing)


if __name__ == "__main__":
  unittest.main()
