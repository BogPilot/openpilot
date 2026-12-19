"""Offroad big-core CPU boost during BogPilot log scrubbing.

hardwared remains the sole owner of HARDWARE.set_cpu_power_save. While offroad with the screen asleep,
hardwared holds CPU power-save off (big cores online) only when uploaderd's /dev/shm status file is
fresh (<30 s), indicates active scrubbing, and thermals are cool (ThermalStatus.ok). The screen and
speaker amplifier stay in power-save the whole time. Any missing/corrupt/stale file, idle/done state,
or warm thermal band fails closed back to CPU power-save on.
"""
import json
import os
import threading
import time

import openpilot.system.hardware.hardwared as hwd
from openpilot.system.hardware.tests.test_hardwared_cores_online import Cores, ignition_after
from openpilot.system.hardware.tests.test_hardwared_loop_rate import Harness, zones


def _write_status(path, payload, age_s=0.0):
  path.write_text(json.dumps(payload), encoding="utf-8")
  if age_s:
    t = time.time() - age_s
    os.utime(path, (t, t))


def test_should_cpu_power_save_active_fresh_green(tmp_path):
  st = tmp_path / "status.json"
  _write_status(st, {"state": "scrubbing", "scrubbing_active": True})
  assert hwd.should_cpu_power_save(True, hwd.ThermalStatus.ok, status_path=str(st)) is False


def test_should_cpu_power_save_active_via_state_or_prep_worker_fallback(tmp_path):
  st = tmp_path / "status.json"
  _write_status(st, {"state": "scrubbing"})
  assert hwd.should_cpu_power_save(True, hwd.ThermalStatus.ok, status_path=str(st)) is False

  _write_status(st, {"state": "uploading", "workers": {"prep": [{"worker": 1, "step": "Preparing"}]}})
  assert hwd.should_cpu_power_save(True, hwd.ThermalStatus.ok, status_path=str(st)) is False


def test_should_cpu_power_save_stale_mtime_fails_closed(tmp_path):
  st = tmp_path / "status.json"
  _write_status(st, {"state": "scrubbing", "scrubbing_active": True}, age_s=31.0)
  assert hwd.should_cpu_power_save(True, hwd.ThermalStatus.ok, status_path=str(st)) is True


def test_should_cpu_power_save_warm_thermals_fail_closed(tmp_path):
  st = tmp_path / "status.json"
  _write_status(st, {"state": "scrubbing", "scrubbing_active": True})
  for warm in (hwd.ThermalStatus.warmDEPRECATED, hwd.ThermalStatus.overheated, hwd.ThermalStatus.critical):
    assert hwd.should_cpu_power_save(True, warm, status_path=str(st)) is True


def test_should_cpu_power_save_non_scrub_or_invalid_status_fails_closed(tmp_path):
  missing = tmp_path / "does_not_exist.json"
  assert hwd.should_cpu_power_save(True, hwd.ThermalStatus.ok, status_path=str(missing)) is True

  st = tmp_path / "status.json"
  for doc in (
    {"state": "idle", "scrubbing_active": False},
    {"state": "done", "scrubbing_active": False},
    {"state": "uploading", "scrubbing_active": False, "workers": {"prep": [{"worker": 1, "step": "Idle"}]}},
    {"state": "scrubbing", "scrubbing_active": False},
    {"state": "uploading"},
    ["not", "a", "dict"],
  ):
    _write_status(st, doc)
    assert hwd.should_cpu_power_save(True, hwd.ThermalStatus.ok, status_path=str(st)) is True

  st.write_text("{corrupt json", encoding="utf-8")
  assert hwd.should_cpu_power_save(True, hwd.ThermalStatus.ok, status_path=str(st)) is True

  st.write_text("", encoding="utf-8")
  assert hwd.should_cpu_power_save(True, hwd.ThermalStatus.ok, status_path=str(st)) is True


def test_should_cpu_power_save_false_when_not_pwrsave(tmp_path):
  missing = tmp_path / "missing.json"
  assert hwd.should_cpu_power_save(False, hwd.ThermalStatus.critical, status_path=str(missing)) is False


def test_hardwared_boosts_cpu_only_and_restores_offroad(tmp_path, monkeypatch):
  st = tmp_path / "bogpilot_upload_status.json"
  monkeypatch.setenv("BOGPILOT_UPLOAD_STATUS", str(st))

  h = Harness(monkeypatch, zones(45.0))
  cores = Cores()
  amp_calls = []
  amp_lock = threading.Lock()

  def amp_save(enabled):
    with amp_lock:
      amp_calls.append(bool(enabled))
    return True

  H = hwd.HARDWARE
  monkeypatch.setattr(H, "get_screen_brightness", lambda: 0)
  monkeypatch.setattr(H, "set_cpu_power_save", cores.set_cpu_power_save)
  monkeypatch.setattr(H, "init_amplifier", lambda: True)
  monkeypatch.setattr(H, "set_amp_power_save", amp_save)
  ignition_after(monkeypatch, h, 999.0)   # stays offroad for the whole test

  def wait_for(pred, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
      if pred():
        return True
      time.sleep(0.05)
    return pred()

  t = h.thread
  t.start()
  try:
    # 1. Idle offroad: CPU power-save ON (big cores offline), amp power-save ON
    assert wait_for(lambda: bool(cores.writes) and not cores.online), cores.writes
    assert wait_for(lambda: amp_calls == [True]), amp_calls

    # 2. Active fresh scrub: CPU power-save OFF (big cores online), amp stays asleep
    _write_status(st, {"state": "scrubbing", "scrubbing_active": True})
    assert wait_for(lambda: cores.online), cores.writes
    with amp_lock:
      assert amp_calls == [True], f"amp power-save should stay asleep during scrub: {amp_calls}"

    # 3. Scrub finishes: CPU power-save restored ON (big cores offline)
    _write_status(st, {"state": "done", "scrubbing_active": False})
    assert wait_for(lambda: not cores.online), cores.writes
    with amp_lock:
      assert amp_calls == [True], amp_calls
  finally:
    h.end.set()
    t.join(timeout=5.0)
