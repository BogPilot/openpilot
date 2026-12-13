"""hardwared and a storage stall: the Params lock held for seconds must never hold deviceState.

During an ext4 journal stall a Params writer stuck in fsync holds the Params lock, and every put(block=True) and
remove() waits on it. hardwared posts those writes to its Params writer thread (bg_reads.ParamsWriteWorker); the
temperature alert is only rewritten when its whole-degree text changes (None while off); NetworkMetered only on a change.
"""
import queue
import threading
import time

import pytest

import openpilot.system.hardware.hardwared as hwd
from openpilot.system.hardware.bg_reads import ParamsWriteWorker
from openpilot.system.hardware.tests.test_hardwared_loop_rate import Harness, rate_and_gap, zones

REAL_SET_IF_CHANGED = hwd.set_offroad_alert_if_changed
LOCK_TAKING = ("put", "put_bool", "remove")


class StallingParams:
  """Real Params whose lock-taking writes all wait while the stall is on, like a writer stuck behind the Params lock."""

  calls: list = []
  stall = threading.Event()   # set: writes go through
  writing_at: list = []

  def __init__(self, *a, **k):
    self._p = hwd_real_params(*a, **k)

  def __getattr__(self, name):
    attr = getattr(self._p, name)
    if name not in LOCK_TAKING:
      return attr

    def write(key, *a, **k):
      blocking = bool(k.get("block", False)) or name == "remove"
      StallingParams.calls.append((time.monotonic(), threading.current_thread().name, name, key, a[0] if a else None, blocking))
      if blocking:
        StallingParams.writing_at.append(time.monotonic())
        StallingParams.stall.wait(30.0)
      return attr(key, *a, **k)
    return write


hwd_real_params = hwd.Params


def stall_harness(monkeypatch, temp=45.0, hw_queue=None):
  StallingParams.calls = []
  StallingParams.writing_at = []
  StallingParams.stall = threading.Event()
  h = Harness(monkeypatch, zones(temp))
  monkeypatch.setattr(hwd, "Params", StallingParams)
  hwd.prev_offroad_states.clear()
  alert_writes = []

  def set_offroad_alert(name, show, extra_text=None):
    alert_writes.append((time.monotonic(), threading.current_thread().name, name, show, extra_text))
    p = StallingParams()
    if show:
      p.put(name, {"text": name, "extra": extra_text or ""}, block=True)
    else:
      p.remove(name)

  def record(name, show, extra_text=None):
    h.alerts.append((name, show, extra_text))
    return REAL_SET_IF_CHANGED(name, show, extra_text)
  monkeypatch.setattr(hwd, "set_offroad_alert", set_offroad_alert)
  monkeypatch.setattr(hwd, "set_offroad_alert_if_changed", record)
  h.alert_writes = alert_writes
  if hw_queue is not None:
    h.thread = threading.Thread(target=hwd.hardware_thread, args=(h.end, hw_queue), daemon=True)
  return h


# ---- the Params writer thread on its own ----

def test_post_never_waits_on_a_blocked_write_and_the_latest_post_wins():
  end = threading.Event()
  release = threading.Event()
  done = []
  w = ParamsWriteWorker()
  w.post("A", lambda: (release.wait(10.0), done.append(("A", 1))))
  w.start(end)
  time.sleep(0.1)                       # the writer is now stuck inside A
  t0 = time.monotonic()
  for i in range(200):
    w.post("B", lambda i=i: done.append(("B", i)))
    w.post("A", lambda i=i: done.append(("A", i + 100)))
  assert time.monotonic() - t0 < 0.1, "post waited on the stuck write"
  assert w.pending == ["B", "A"]        # one pending write per key, ordered by the last post
  release.set()
  deadline = time.monotonic() + 3.0
  while w.pending and time.monotonic() < deadline:
    time.sleep(0.01)
  time.sleep(0.05)
  end.set()
  w.thread.join(2.0)
  assert done == [("A", 1), ("B", 199), ("A", 299)]


def test_a_failing_write_is_logged_and_the_writer_keeps_going(monkeypatch):
  logged = []
  monkeypatch.setattr("openpilot.system.hardware.bg_reads.cloudlog.exception", lambda m, *a, **k: logged.append(m))
  w = ParamsWriteWorker()
  done = []
  w.post("bad", lambda: 1 / 0)
  w.post("good", lambda: done.append(1))
  w.flush()
  assert logged == ["hardwared params write failed: bad"] and done == [1]


def test_slow_write_is_logged_by_key(monkeypatch):
  events = []
  monkeypatch.setattr("openpilot.system.hardware.bg_reads.cloudlog.event", lambda name, *a, **k: events.append((name, k)))
  w = ParamsWriteWorker(slow_s=0.05)
  w.post("IsEngaged", lambda: time.sleep(0.1))
  assert w.run_pending()
  assert events and events[0][0] == "hardwared slow params write" and events[0][1]["key"] == "IsEngaged"


def test_pending_writes_are_flushed_when_hardwared_stops():
  end = threading.Event()
  w = ParamsWriteWorker()
  done = []
  gate = threading.Event()
  w.post("first", gate.wait)
  w.start(end)
  time.sleep(0.05)
  w.post("UptimeOffroad", lambda: done.append("UptimeOffroad"))
  end.set()
  gate.set()
  w.thread.join(2.0)
  assert done == ["UptimeOffroad"] and not w.pending


# ---- the temperature alert text ----

@pytest.mark.parametrize("show,have,temp,want", [
  (False, True, 77.3, None), (False, False, 0.0, None),
  (True, True, 77.3, "77C"), (True, True, 77.6, "78C"), (True, False, 0.0, "no reading"),
])
def test_temperature_alert_text(show, have, temp, want):
  assert hwd.temperature_alert_text(show, have, temp) == want


def test_alert_dedupes_whole_degrees_and_posts_instead_of_writing(monkeypatch):
  writes = []
  monkeypatch.setattr(hwd, "set_offroad_alert", lambda *a: writes.append(a))
  hwd.prev_offroad_states.clear()
  w = ParamsWriteWorker()
  monkeypatch.setattr(hwd, "params_writer", w)
  # a filtered temperature that moves by 0.1 C every loop: the old 0.1 C text changed every time
  temps = [88.0 + 0.1 * i for i in range(30)]          # 88.0 .. 90.9
  for t in temps:
    REAL_SET_IF_CHANGED("Offroad_TemperatureTooHigh", True, hwd.temperature_alert_text(True, True, t))
  for t in temps:                                       # alert off: None every time, whatever the temperature
    REAL_SET_IF_CHANGED("Offroad_TemperatureTooHigh", False, hwd.temperature_alert_text(False, True, t))
  assert writes == [], "set_offroad_alert ran on the caller's thread"
  assert w.pending == ["Offroad_TemperatureTooHigh"]    # latest wins: only the final state is written
  w.flush()
  assert writes == [("Offroad_TemperatureTooHigh", False, None)]
  posted = len({hwd.temperature_alert_text(True, True, t) for t in temps}) + 1
  old_writes = len({f"{t:.1f}C" for t in temps}) + 1
  print(f"ALERT_DEDUPE samples={2 * len(temps)} posts={posted} (0.1C text would write {old_writes})")
  assert posted == 5 and old_writes == 31


# ---- the real hardware_thread through a simulated storage stall ----

def test_stalled_params_lock_never_holds_device_state(monkeypatch):
  # every lock-taking Params write waits ~10 s (the ext4 journal stall in the Model X log) from the start: the
  # temperature alert remove, IsEngaged and the uptime writes all land in that window
  h = stall_harness(monkeypatch, temp=45.0)
  release_at = {"t": None}

  def during(h, t):
    if t > 10.0 and release_at["t"] is None:
      StallingParams.stall.set()
      release_at["t"] = time.monotonic()
  h.run(13.0, during=during)
  StallingParams.stall.set()
  msgs = h.pm.sent
  assert StallingParams.writing_at, "no lock-taking write ran during the stall"
  stalled = [m for m in msgs if m["t"] < release_at["t"]]
  rate, gap = rate_and_gap(msgs)
  print(f"STALL_GATE n={len(msgs)} during_stall={len(stalled)} rate_hz={rate:.3f} max_gap_s={gap:.3f} "
        f"stall_s={release_at['t'] - StallingParams.writing_at[0]:.2f}")
  assert len(stalled) >= 15, f"only {len(stalled)} deviceState during the 10 s stall"
  assert rate >= 1.9 and gap < 0.6
  # every lock-taking write came from the writer thread, none from the deviceState loop
  loop_writes = [c for c in StallingParams.calls if c[5] and c[1] != "hardwared-params-writer"]
  assert not loop_writes, loop_writes
  assert not [kw for _, name, kw in h.events if name == "hardwared slow loop"]
  # once the lock is free the writes land: the alert cleared, IsEngaged and the uptimes written
  time.sleep(0.5)
  keys = {c[3] for c in StallingParams.calls if c[1] == "hardwared-params-writer"}
  assert {"Offroad_TemperatureTooHigh", "IsEngaged", "UptimeOffroad", "UptimeOnroad"} <= keys, keys


def test_hot_device_alert_rewritten_only_on_whole_degree_changes(monkeypatch):
  # a hot device offroad (80 C, above the offroad danger temperature: alert on) that heats up to 90 C: the filtered
  # temperature climbs by tenths every loop; the alert text follows whole degrees
  h = stall_harness(monkeypatch, temp=80.0)
  StallingParams.stall.set()
  z = []

  def during(h, t):
    if t > 2.5 and not z:
      z.append(1)
      for zone in h_zones:
        zone.temp = 90.0
  cfg = hwd.HARDWARE.get_thermal_config()
  h_zones = [*cfg.cpu, *cfg.gpu, *cfg.pmic, cfg.memory]
  h.run(8.0, during=during)
  calls = [a for a in h.alerts if a[0] == "Offroad_TemperatureTooHigh"]           # every loop asks
  writes = [w for w in h.alert_writes if w[2] == "Offroad_TemperatureTooHigh"]  # what reached Params
  shown = [w for w in writes if w[3]]
  assert shown, "the alert never showed on a hot device"
  texts = [w[4] for w in shown]
  assert all(t is not None and t.endswith("C") and "." not in t for t in texts), texts
  assert all(w[4] is None for w in writes if not w[3]), writes
  assert len(texts) == len(set(texts)), texts            # only a new whole degree is written
  assert all(w[1] == "hardwared-params-writer" for w in writes)
  loops = len(h.pm.sent)
  print(f"HOT_ALERT loops={loops} alert_calls={len(calls)} alert_writes={len(writes)} texts={texts}")
  assert len(texts) >= 5 and len(calls) >= 2 * len(writes), (len(calls), texts)


def test_network_metered_written_only_on_change(monkeypatch):
  q = queue.Queue(maxsize=1)
  h = stall_harness(monkeypatch, hw_queue=q)
  StallingParams.stall.set()
  base = hwd.HardwareState(network_type=hwd.NetworkType.wifi, network_info=None, network_metered=False,
                           network_strength=hwd.NetworkStrength.good, network_stats={'wwanTx': -1, 'wwanRx': -1},
                           modem_temps=[], usb_state=[])
  plan = [(2.0, True), (4.0, True), (5.0, False)]

  def during(h, t):
    if plan and t > plan[0][0]:
      _, metered = plan.pop(0)
      try:
        q.put_nowait(base._replace(network_metered=metered))
      except queue.Full:
        pass
  h.run(7.0, during=during)
  metered = [c[4] for c in StallingParams.calls if c[3] == "NetworkMetered"]
  print(f"METERED loops={len(h.pm.sent)} writes={metered}")
  assert len(h.pm.sent) >= 12
  assert metered == [False, True, False], metered
