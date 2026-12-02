"""Speaker amplifier setup failure tracking: PowerSaveWorker episodes, the HardwareComma results and hardwared's deviceState flags.

A fake clock drives the worker (no sleeping); the hardwared cases run the real hardware_thread with short stand-in times.
"""
import queue
import subprocess
import threading
import time

import pytest

from openpilot.common.hardware.base import HardwareBase
import openpilot.common.hardware.comma.hardware as comma_hw
from openpilot.common.hardware.comma.hardware import HardwareComma
import openpilot.system.hardware.bg_reads as bg
from openpilot.system.hardware.bg_reads import PowerSaveWorker
import openpilot.system.hardware.hardwared as hwd
from openpilot.system.hardware.tests.test_hardwared_loop_rate import Harness, OneHang, rate_and_gap, zones


class Clock:
  def __init__(self):
    self.t = 1000.0

  def __call__(self):
    return self.t


class Calls:
  """A callable returning scripted results (the last one repeats), counting calls."""

  def __init__(self, *results):
    self.results = list(results)
    self.n = 0

  def __call__(self, *a):
    r = self.results[min(self.n, len(self.results) - 1)]
    self.n += 1
    if isinstance(r, Exception):
      raise r
    return r


def make(init=False, save=False, amp=False):
  clock = Clock()
  init, save, amp = (Calls(*r) if isinstance(r, list) else Calls(r) for r in (init, save, amp))
  w = PowerSaveWorker(init, save, amp_fn=amp, clock=clock)
  t0 = clock.t
  w.run_init()
  w.request(False)
  w.run_pending()
  return w, clock, t0, init, save, amp


def test_constants_are_the_agreed_times():
  assert bg.AMP_FAULT_S == 120.0
  assert bg.AMP_ESCALATE_S == 300.0
  assert bg.AMP_RETRY_AT_S == (30.0, 90.0, 300.0)


def test_fault_level_119_vs_120_and_escalation_at_300():
  w, clock, t0, *_ = make()
  for dt, level in ((0, 0), (1, 0), (119.0, 0), (119.9, 0), (120.0, 1), (200.0, 1), (299.9, 1), (300.0, 2), (3000.0, 2)):
    clock.t = t0 + dt
    assert w.fault_level() == level, dt


def test_retries_at_30_90_300_then_stop():
  w, clock, t0, init, save, amp = make()
  timeline = ((29.9, False, 0), (30.0, True, 1), (30.0, False, 1), (89.9, False, 1), (90.0, True, 2), (299.9, False, 2),
              (300.0, True, 3), (300.0, False, 3), (5000.0, False, 3), (50000.0, False, 3))
  for dt, ran, n in timeline:
    clock.t = t0 + dt
    assert w.run_retry() is ran, dt
    assert amp.n == n, dt
  assert init.n == 1 and save.n == 1


def test_a_late_worker_catches_up_one_try_per_call():
  w, clock, t0, init, save, amp = make()
  clock.t = t0 + 400
  assert [w.run_retry() for _ in range(5)] == [True, True, True, False, False]
  assert amp.n == 3


def test_success_on_a_retry_clears_at_once_and_stops_retrying():
  w, clock, t0, init, save, amp = make(amp=[False, True])
  clock.t = t0 + 30
  assert w.run_retry()                  # fails
  clock.t = t0 + 125
  assert w.fault_level() == 1
  assert w.run_retry()                  # the 90 s one, succeeds
  assert w.fault_level() == 0
  clock.t = t0 + 10000
  assert w.fault_level() == 0 and not w.run_retry() and amp.n == 2


def test_success_of_the_first_enable_never_raises_the_flag():
  w, clock, t0, init, save, amp = make(init=False, save=True)   # init failed, the first power save enable then set it up
  clock.t = t0 + 10000
  assert w.fault_level() == 0 and not w.run_retry() and amp.n == 0


def test_init_success_and_none_results_are_success():
  for r in (True, None):
    w, clock, t0, *_, amp = make(init=r, save=r)
    clock.t = t0 + 10000
    assert w.fault_level() == 0 and not w.run_retry() and amp.n == 0, r


def test_exception_counts_as_failure_and_worker_survives():
  w, clock, t0, init, save, amp = make(init=RuntimeError("i2c"), save=OSError("i2c"), amp=OSError("i2c"))
  assert w.applied is False and w.initialized
  clock.t = t0 + 130
  assert w.fault_level() == 1
  clock.t = t0 + 30 + 100
  assert w.run_retry() and w.run_retry()


def test_power_save_failure_is_ignored_and_closes_the_episode():
  w, clock, t0, init, save, amp = make(init=True, save=True)
  w.request(True)                        # ignition off: amplifier off by design, the step fails
  save.results = [False]
  assert w.run_pending()
  clock.t += 100000
  assert w.fault_level() == 0 and not w.run_retry() and amp.n == 0


def test_power_save_closes_a_failing_episode():
  w, clock, t0, init, save, amp = make()
  clock.t = t0 + 310
  assert w.fault_level() == 2
  w.request(True)
  w.run_pending()
  assert w.fault_level() == 0 and not w.run_retry()


def test_ignition_on_after_a_power_save_starts_a_new_episode():
  w, clock, t0, init, save, amp = make(init=True, save=True)
  w.request(True)
  w.run_pending()
  clock.t += 5000
  w.request(False)
  save.results = [False]                 # the ignition-on enable fails
  t1 = clock.t
  w.run_pending()
  for dt, level in ((100, 0), (119.9, 0), (120.0, 1), (299.9, 1), (300.0, 2)):
    clock.t = t1 + dt
    assert w.fault_level() == level, dt
  clock.t = t1 + 29.9
  assert not w.run_retry()
  clock.t = t1 + 30
  assert w.run_retry() and amp.n == 1
  # an ignition-on enable that works leaves nothing raised
  w.request(True)
  w.run_pending()
  w.request(False)
  save.results = [True]
  w.run_pending()
  clock.t += 1000
  assert w.fault_level() == 0


def test_no_init_and_no_amp_function_never_retries():
  clock = Clock()
  w = PowerSaveWorker(None, Calls(None), clock=clock)      # nothing to set up and the enable works: never a fault
  w.request(False)
  w.run_pending()
  clock.t += 10000
  assert w.fault_level() == 0 and not w.run_retry()
  clock = Clock()
  w = PowerSaveWorker(None, Calls(False), clock=clock)     # a failed enable is still a fault, but there is nothing to retry with
  w.request(False)
  w.run_pending()
  clock.t += 10000
  assert w.fault_level() == 2 and not w.run_retry()


def test_reading_the_level_never_touches_the_hardware():
  w, clock, t0, init, save, amp = make()
  clock.t = t0 + 500
  counts = (init.n, save.n, amp.n)
  for _ in range(100):
    w.fault_level()
  assert (init.n, save.n, amp.n) == counts


def test_level_is_readable_while_a_setup_attempt_hangs():
  clock = Clock()
  gate = threading.Event()
  started = threading.Event()

  def init():
    started.set()
    gate.wait(20)
    return False
  w = PowerSaveWorker(init, Calls(False), amp_fn=Calls(False), clock=clock)
  end = threading.Event()
  w.start(end)
  assert started.wait(5)
  clock.t += 130
  t = time.monotonic()
  assert w.fault_level() == 1
  clock.t += 200
  assert w.fault_level() == 2
  assert time.monotonic() - t < 0.5
  gate.set()
  end.set()


# --- HardwareComma return values -----------------------------------------------------------------------------------------

class FakeAmp:
  def __init__(self, shutdown=True, config=True):
    self.shutdown, self.config, self.calls = shutdown, config, []

  def set_global_shutdown(self, amp_disabled):
    self.calls.append(("shutdown", amp_disabled))
    return self.shutdown

  def initialize_configuration(self):
    self.calls.append(("config",))
    return self.config


def comma(monkeypatch, amp):
  hw = HardwareComma.__new__(HardwareComma)
  hw.__dict__["amplifier"] = amp
  for name in ("sudo_write", "affine_irq", "gpio_init", "gpio_set"):
    monkeypatch.setattr(comma_hw, name, lambda *a, **k: None)
  monkeypatch.setattr(comma_hw.subprocess, "run", lambda *a, **k: None)
  monkeypatch.setattr(comma_hw.subprocess, "call", lambda *a, **k: 0)

  def no_pgrep(*a, **k):
    raise subprocess.CalledProcessError(1, "pgrep")
  monkeypatch.setattr(comma_hw.subprocess, "check_output", no_pgrep)
  return hw


def test_base_hardware_has_no_amplifier_to_fail():
  assert HardwareBase.init_amplifier(object()) is True


def test_init_amplifier_result(monkeypatch):
  assert comma(monkeypatch, None).init_amplifier() is True
  assert comma(monkeypatch, FakeAmp(config=True)).init_amplifier() is True
  assert comma(monkeypatch, FakeAmp(config=False)).init_amplifier() is False


def test_initialize_hardware_returns_the_amplifier_result(monkeypatch):
  assert comma(monkeypatch, FakeAmp(config=True)).initialize_hardware() is True
  assert comma(monkeypatch, FakeAmp(config=False)).initialize_hardware() is False
  assert comma(monkeypatch, None).initialize_hardware() is True


def test_set_power_save_enable_result_is_the_full_configuration(monkeypatch):
  amp = FakeAmp(shutdown=True, config=True)
  assert comma(monkeypatch, amp).set_power_save(False) is True
  assert amp.calls == [("shutdown", False), ("config",)]
  assert comma(monkeypatch, FakeAmp(shutdown=True, config=False)).set_power_save(False) is False
  assert comma(monkeypatch, FakeAmp(shutdown=False, config=True)).set_power_save(False) is True   # the full configuration decides
  assert comma(monkeypatch, None).set_power_save(False) is True


def test_set_power_save_disable_reports_the_shutdown_step_only(monkeypatch):
  amp = FakeAmp(shutdown=False, config=True)
  assert comma(monkeypatch, amp).set_power_save(True) is False
  assert amp.calls == [("shutdown", True)]
  assert comma(monkeypatch, FakeAmp(shutdown=True)).set_power_save(True) is True


# --- hardwared: the real loop, short stand-in times -----------------------------------------------------------------------

class FlagPM:
  def __init__(self, services):
    self.sent = []

  def send(self, service, msg):
    ds = msg.deviceState
    self.sent.append({"t": time.monotonic(), "fault": ds.audioAmpFault, "esc": ds.audioAmpFaultEscalated, "started": ds.started})


def shorten(monkeypatch, fault=1.0, esc=2.5, retries=(0.3, 0.6, 1.0)):
  monkeypatch.setattr(bg, "AMP_FAULT_S", fault)
  monkeypatch.setattr(bg, "AMP_ESCALATE_S", esc)
  monkeypatch.setattr(bg, "AMP_RETRY_AT_S", retries)


def first(msgs, key, t0):
  return next((m["t"] - t0 for m in msgs if m[key]), None)


def use_flag_pm(monkeypatch, h):
  def make_pm(services):
    h.pm = FlagPM(services)
    return h.pm
  monkeypatch.setattr(hwd.messaging, "PubMaster", make_pm)


def hang_the_amp(monkeypatch, h, init_calls, amp_hang):
  use_flag_pm(monkeypatch, h)
  monkeypatch.setattr(hwd.HARDWARE, "set_amp_power_save", lambda on: False)
  first = {"done": False}

  def init_amp():
    if not first["done"]:            # the first call is the setup at start (fails at once); later ones are the retries
      first["done"] = True
      return False
    init_calls.append(time.monotonic())
    amp_hang()
    return False
  monkeypatch.setattr(hwd.HARDWARE, "init_amplifier", init_amp)


def test_hung_amp_flags_rise_on_time_and_device_state_keeps_2hz(monkeypatch):
  shorten(monkeypatch)
  h = Harness(monkeypatch, zones(45.0))
  hang = OneHang(10.0)
  hang.arm()
  calls = []
  hang_the_amp(monkeypatch, h, calls, hang)   # the first retry (0.3 s) hangs the setup thread for 10 s
  h.run(6.0)
  msgs = h.pm.sent
  assert msgs[0]["t"] - h.t0 < 3.0
  rate, gap = rate_and_gap(msgs)
  print(f"AMP_FLAG_HANG n={len(msgs)} rate_hz={rate:.3f} max_gap_s={gap:.3f}")
  assert rate >= 1.9 and gap < 0.6
  f, e = first(msgs, "fault", h.t0), first(msgs, "esc", h.t0)
  assert f is not None and 0.9 <= f <= 3.0, f      # 1.0 s stand-in for 120 s, while the setup thread is hung
  assert e is not None and 2.4 <= e <= 4.0, e
  assert not any(m["fault"] for m in msgs if m["t"] - h.t0 < 0.9) and not any(m["esc"] for m in msgs if m["t"] - h.t0 < 2.4)
  assert not any(m["esc"] and not m["fault"] for m in msgs)
  assert len(calls) == 1                            # the hung try blocks the later ones; nothing piles up
  assert ("Offroad_AudioAmpFailure", True, None) in h.alerts
  assert ("Offroad_AudioAmpFailure", True, " Still not fixed after 5 minutes.") in h.alerts
  hang.release.set()


def test_flags_and_offroad_alert_clear_as_soon_as_a_retry_succeeds(monkeypatch):
  shorten(monkeypatch, fault=0.8, esc=60.0, retries=(1.5, 2.5, 3.5))
  h = Harness(monkeypatch, zones(45.0))
  calls = []
  hang_the_amp(monkeypatch, h, calls, lambda: None)
  results = iter([False, False, True])   # the setup at start, then the 1.5 s retry fails and the 2.5 s one works
  monkeypatch.setattr(hwd.HARDWARE, "init_amplifier", lambda: (calls.append(time.monotonic()), next(results, True))[1])
  h.run(5.0)
  msgs = h.pm.sent
  f = first(msgs, "fault", h.t0)
  assert f is not None and f < 1.8
  assert not msgs[-1]["fault"] and not msgs[-1]["esc"]               # cleared
  assert len(calls) == 3                                              # start, 1.5 s fails, 2.5 s succeeds, no 3.5 s
  states = [a[1] for a in h.alerts if a[0] == "Offroad_AudioAmpFailure"]
  assert True in states and states[-1] is False


def test_working_amp_never_raises_anything(monkeypatch):
  shorten(monkeypatch)
  h = Harness(monkeypatch, zones(45.0))
  use_flag_pm(monkeypatch, h)
  monkeypatch.setattr(hwd.HARDWARE, "init_amplifier", lambda: True)
  monkeypatch.setattr(hwd.HARDWARE, "set_amp_power_save", lambda on: True)
  h.run(3.5)
  assert h.pm.sent and not any(m["fault"] or m["esc"] for m in h.pm.sent)
  assert not [a for a in h.alerts if a[0] == "Offroad_AudioAmpFailure" and a[1]]


def test_a_params_library_without_the_key_never_stops_device_state(monkeypatch):
  shorten(monkeypatch)
  h = Harness(monkeypatch, zones(45.0))
  hang_the_amp(monkeypatch, h, [], lambda: None)

  record = hwd.set_offroad_alert_if_changed

  def boom(name, show, extra_text=None):
    if name == "Offroad_AudioAmpFailure":
      raise RuntimeError("unknown key")
    return record(name, show, extra_text)
  monkeypatch.setattr(hwd, "set_offroad_alert_if_changed", boom)
  h.run(3.5)
  rate, gap = rate_and_gap(h.pm.sent)
  assert rate >= 1.9 and gap < 0.6
  assert first(h.pm.sent, "fault", h.t0) is not None
