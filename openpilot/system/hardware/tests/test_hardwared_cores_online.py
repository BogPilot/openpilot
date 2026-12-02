"""The big CPU cluster is online before hardwared goes onroad.

camerad pins itself to core 6 when it starts onroad and aborts if that fails; modeld uses core 7. The power save step that
takes cores 4-7 offline and back online is a sysfs write hardwared makes inline, before it decides to go onroad, so a
slow or hung speaker amplifier (whose half of power save runs on the power save thread) can never leave the cores offline
when deviceState says started. These run the real hardware_thread with fake messaging (see test_hardwared_loop_rate.py).
"""
import threading
import time

import openpilot.common.hardware.comma.hardware as comma_hw
import openpilot.system.hardware.hardwared as hwd
from openpilot.system.hardware.tests.test_audio_amp_fault import FakeAmp, comma
from openpilot.system.hardware.tests.test_hardwared_loop_rate import FakeSM, Harness, OneHang, zones


class Cores:
  """Fake big cluster: online unless the last CPU power save write took it offline. Records each write and its thread."""

  def __init__(self):
    self.online = False          # offline at the start: the worst case for the first onroad transition
    self.writes = []
    self.lock = threading.Lock()

  def set_cpu_power_save(self, enabled):
    with self.lock:
      self.online = not enabled
      self.writes.append((time.monotonic(), bool(enabled), threading.current_thread()))


def ignition_after(monkeypatch, h, on_at_s):
  """pandaStates with ignition off until on_at_s after the thread starts, then on."""
  def make_sm(services, poll=None):
    sm = FakeSM(services, poll)
    t0 = time.monotonic()
    real_update = sm.update

    def update(timeout=None):
      real_update(timeout)
      sm.data['pandaStates'][0].ignitionLine = time.monotonic() - t0 >= on_at_s
    sm.data['pandaStates'][0].ignitionLine = False
    sm.update = update
    h.sm = sm
    return sm
  monkeypatch.setattr(hwd.messaging, "SubMaster", make_sm)


def watch_started(monkeypatch, h, cores):
  """Record the core state at the moment each deviceState is published (in the hardwared thread)."""
  seen = []
  real = hwd.messaging.PubMaster

  def make_pm(services):
    pm = real(services)
    send = pm.send

    def checked(service, msg):
      if service == "deviceState":
        seen.append((msg.deviceState.started, cores.online))
      send(service, msg)
    pm.send = checked
    return pm
  monkeypatch.setattr(hwd.messaging, "PubMaster", make_pm)
  h.pm_make = make_pm
  return seen


def setup(monkeypatch, amp_init=lambda: True, amp_save=lambda on: True, on_at_s=1.5):
  h = Harness(monkeypatch, zones(45.0))
  cores = Cores()
  H = hwd.HARDWARE
  monkeypatch.setattr(H, "get_screen_brightness", lambda: 0)       # screen off with ignition off: power save on
  monkeypatch.setattr(H, "set_cpu_power_save", cores.set_cpu_power_save)
  monkeypatch.setattr(H, "init_amplifier", amp_init)
  monkeypatch.setattr(H, "set_amp_power_save", amp_save)
  ignition_after(monkeypatch, h, on_at_s)
  seen = watch_started(monkeypatch, h, cores)
  return h, cores, seen


def check(h, cores, seen):
  started = [online for st, online in seen if st]
  assert started, "never went onroad"
  assert all(started), "deviceState said started while the big cluster was offline"
  # power save on was really applied first (cores offline), then the cores came back synchronously, on the loop's thread
  assert any(en for _, en, _ in cores.writes), cores.writes
  assert all(th is h.thread for _, _, th in cores.writes), "CPU power save step ran off the hardwared thread"
  assert cores.writes[-1][1] is False


def test_onroad_waits_for_the_cores_while_the_amplifier_power_save_step_hangs(monkeypatch):
  # the amplifier's power save step (on the power save thread) hangs 12 s on every change: the power save on step is still
  # pending when ignition comes on. The cores must still be online before started.
  hang = OneHang(12.0)
  hang.arm()
  h, cores, seen = setup(monkeypatch, amp_save=lambda on: hang())
  h.run(5.0)
  hang.release.set()
  check(h, cores, seen)


def test_onroad_waits_for_the_cores_while_the_amplifier_setup_hangs(monkeypatch):
  # the amplifier setup at start hangs: the worker hasn't even reached the first power save request
  hang = OneHang(12.0)
  hang.arm()
  h, cores, seen = setup(monkeypatch, amp_init=hang)
  h.run(5.0)
  hang.release.set()
  check(h, cores, seen)


def test_ignition_on_from_the_first_loop(monkeypatch):
  h, cores, seen = setup(monkeypatch, on_at_s=0.0)
  h.run(3.5)
  check_first = [online for st, online in seen if st]
  assert check_first and all(check_first)
  assert cores.writes and cores.writes[-1][1] is False and all(th is h.thread for _, _, th in cores.writes)


def test_no_onroad_while_the_cpu_step_fails_then_onroad_once_it_works(monkeypatch):
  h, cores, seen = setup(monkeypatch, on_at_s=0.0)
  fails = {"n": 6}

  def flaky(enabled):
    if not enabled and fails["n"] > 0:
      fails["n"] -= 1
      raise OSError("write failed")
    cores.set_cpu_power_save(enabled)
  monkeypatch.setattr(hwd.HARDWARE, "set_cpu_power_save", flaky)
  h.run(6.0)
  assert fails["n"] == 0                      # retried on the next loops, not given up
  started = [online for st, online in seen if st]
  assert started and all(started)
  first_started = next(i for i, (st, _) in enumerate(seen) if st)
  assert first_started >= 3                   # held offroad while the write failed (6 tries at 2 Hz)


def test_comma_power_save_halves(monkeypatch):
  writes = []
  monkeypatch.setattr(comma_hw, "sudo_write", lambda val, path: writes.append((path, val)))
  amp = FakeAmp(shutdown=True, config=True)
  hw = comma(monkeypatch, amp)
  monkeypatch.setattr(comma_hw, "sudo_write", lambda val, path: writes.append((path, val)))
  # the CPU half: cores and governors, no amplifier I2C
  hw.set_cpu_power_save(False)
  assert amp.calls == []
  assert [v for p, v in writes if p.endswith("/online")] == ["1"] * 4
  assert ("/sys/devices/system/cpu/cpufreq/policy4/scaling_governor", "performance") in writes
  writes.clear()
  hw.set_cpu_power_save(True)
  assert [v for p, v in writes if p.endswith("/online")] == ["0"] * 4
  # the amplifier half: no sysfs writes
  writes.clear()
  assert hw.set_amp_power_save(False) is True
  assert writes == [] and amp.calls == [("shutdown", False), ("config",)]
  # set_power_save is still both, stock order (amplifier first), with the amplifier result
  amp.calls.clear()
  assert hw.set_power_save(False) is True
  assert amp.calls == [("shutdown", False), ("config",)] and [v for p, v in writes if p.endswith("/online")] == ["1"] * 4
  # initialize_hardware_except_amp never touches the amplifier
  amp.calls.clear()
  hw.initialize_hardware_except_amp()
  assert amp.calls == []
