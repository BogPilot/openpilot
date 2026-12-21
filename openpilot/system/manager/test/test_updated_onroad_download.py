"""updated onroad: CHECK / DOWNLOAD taps work while the car is on in Park; nothing runs on its own onroad; never installs.

updated also runs onroad (process_config always_run). Onroad it only acts on a tap (SIGUSR1 check / SIGHUP download) and
only while the car is in Park; while driving a tap is ignored and it never checks or downloads on its schedule. It never
reboots or swaps the update in: the swap is done by launch_chffrplus.sh at the next boot.
"""
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SYS = Path(__file__).resolve().parents[2]
UPDATED = SYS / "updated/updated.py"
PROCESS_CONFIG = SYS / "manager/process_config.py"
LAUNCH = SYS.parents[1] / "launch_chffrplus.sh"


def _native_missing() -> str | None:
  try:
    import openpilot.cereal.messaging  # noqa: F401
    from openpilot.common.params import Params
    Params()
  except (ImportError, OSError) as e:
    return f"needs built msgq / params ({type(e).__name__})"
  return None


class TestSource(unittest.TestCase):
  def test_updated_scheduled_always_run(self):
    src = PROCESS_CONFIG.read_text()
    self.assertIn('PythonProcess("updated", "openpilot.system.updated.updated", always_run', src)

  def test_updated_never_reboots_or_swaps(self):
    src = UPDATED.read_text()
    for forbidden in ("DoReboot", "HARDWARE.reboot", "os.system(\"reboot", "sudo reboot"):
      self.assertNotIn(forbidden, src)
    # the only place the finalized update is swapped in is the launch script, at boot
    self.assertIn('mv "${STAGING_ROOT}/finalized" "$DIR"', LAUNCH.read_text())


class FakeSM:
  def __init__(self):
    self.seen = {"deviceState": False, "bogpilotCarState": False}
    self.alive = {"deviceState": True, "bogpilotCarState": True}
    self.valid = {"deviceState": True, "bogpilotCarState": True}
    self.logMonoTime = {"deviceState": 0, "bogpilotCarState": 0}
    self.data = {"deviceState": SimpleNamespace(started=False), "bogpilotCarState": SimpleNamespace(isParked=True)}

  def update(self, _t):
    pass

  def __getitem__(self, k):
    return self.data[k]

  def set(self, started, parked=True, age_s=0.0):
    now_ns = time.monotonic() * 1e9
    self.seen = {"deviceState": True, "bogpilotCarState": True}
    self.data["deviceState"].started = started
    self.data["bogpilotCarState"].isParked = parked
    self.logMonoTime = {"deviceState": now_ns - age_s * 1e9, "bogpilotCarState": now_ns - age_s * 1e9}


class TestDriveStateReader(unittest.TestCase):
  def setUp(self):
    if why := _native_missing():
      self.skipTest(why)
    from openpilot.system.updated import updated
    self.updated = updated
    self.sm = FakeSM()
    self.reader = updated.DriveStateReader()
    self.reader._sm = self.sm

  def test_subscribes_to_bogpilot_car_state_not_car_state(self):
    subscribed = []
    fake = FakeSM()
    fake.set(True, True)
    def make_sm(services):
      subscribed.extend(services)
      return fake
    reader = self.updated.DriveStateReader()
    with mock.patch("openpilot.cereal.messaging.SubMaster", side_effect=make_sm):
      self.assertEqual(reader.read(), (True, True))
    self.assertIn("bogpilotCarState", subscribed)
    self.assertNotIn("carState", subscribed)

  def test_offroad(self):
    self.sm.set(False, False)
    self.assertEqual(self.reader.read(), (False, True))

  def test_onroad_park(self):
    self.sm.set(True, True)
    self.assertEqual(self.reader.read(), (True, True))

  def test_onroad_driving(self):
    self.sm.set(True, False)
    self.assertEqual(self.reader.read(), (True, False))

  def test_stale_or_dead_reads_as_driving(self):
    self.sm.set(True, True, age_s=10.0)
    self.assertEqual(self.reader.read(), (True, False))
    self.sm.set(True, True)
    self.sm.alive["bogpilotCarState"] = False
    self.assertEqual(self.reader.read(), (True, False))
    self.sm.alive["bogpilotCarState"] = True
    self.sm.valid["bogpilotCarState"] = False
    self.assertEqual(self.reader.read(), (True, False))
    self.sm.valid["bogpilotCarState"] = True
    self.sm.alive["deviceState"] = False
    self.assertEqual(self.reader.read(), (True, False))

  def test_exception_reads_as_driving(self):
    self.reader._sm = object()
    self.assertEqual(self.reader.read(), (True, False))


class TestOnroadRequestAllowed(unittest.TestCase):
  def setUp(self):
    if why := _native_missing():
      self.skipTest(why)
    from openpilot.system.updated import updated
    self.u = updated

  def test_matrix(self):
    U = self.u.UserRequest
    for req in (U.NONE, U.CHECK, U.FETCH):
      self.assertTrue(self.u.onroad_request_allowed(False, True, req), req)     # offroad: stock schedule
      self.assertTrue(self.u.onroad_request_allowed(False, False, req), req)
    self.assertFalse(self.u.onroad_request_allowed(True, True, U.NONE))          # onroad Park, no tap: idle
    self.assertTrue(self.u.onroad_request_allowed(True, True, U.CHECK))          # onroad Park, CHECK tap
    self.assertTrue(self.u.onroad_request_allowed(True, True, U.FETCH))          # onroad Park, DOWNLOAD tap
    for req in (U.NONE, U.CHECK, U.FETCH):
      self.assertFalse(self.u.onroad_request_allowed(True, False, req), req)   # driving: nothing


class FakeParams:
  def __init__(self):
    self.vals = {"UpdaterState": "idle"}
    self.puts = []

  def get(self, key, *a, **k):
    return self.vals.get(key)

  def get_bool(self, key, *a, **k):
    return bool(self.vals.get(key, False))

  def put(self, key, value, *a, **k):
    self.vals[key] = value
    self.puts.append((key, value))

  def put_bool(self, key, value, *a, **k):
    self.vals[key] = value
    self.puts.append((key, value))

  def remove(self, key):
    self.vals.pop(key, None)


class StopLoop(BaseException):
  pass


class ScriptedDrive:
  """Drive state per loop pass; the last entry repeats."""
  def __init__(self, states):
    self.states = list(states)
    self.reads = 0

  def read(self):
    i = min(self.reads, len(self.states) - 1)
    self.reads += 1
    return self.states[i]


class TestUpdatedLoop(unittest.TestCase):
  """Runs updated.main() with the overlay, git and network mocked, and records what each cycle did."""

  def setUp(self):
    if why := _native_missing():
      self.skipTest(why)
    tmp = tempfile.mkdtemp(prefix="updonroad-")
    os.environ.setdefault("PARAMS_ROOT", os.path.join(tmp, "params"))
    os.makedirs(os.environ["PARAMS_ROOT"], exist_ok=True)
    from openpilot.system.updated import updated
    self.u = updated
    self.tmp = tmp

  def run_loop(self, drive_states, taps, cycles):
    """taps: {cycle_index: UserRequest} delivered while the loop waits at the start of that cycle."""
    u = self.u
    events = []
    params = FakeParams()
    drive = ScriptedDrive(drive_states)
    state = {"cycle": -1, "helper": None}

    real_helper = u.WaitTimeHelper

    class Helper(real_helper):
      def __init__(self):
        super().__init__()
        state["helper"] = self

    def deliver(idx):
      if idx in taps:
        h = state["helper"]
        h.user_request = taps[idx]
        h.ready_event.set()

    def wait_for_request(helper, timeout, drv):
      state["cycle"] += 1
      if state["cycle"] >= cycles:
        raise StopLoop()
      events.append(("wait_onroad", drv.read()))
      deliver(state["cycle"])
      return drv.read()

    def sleep(helper, t):
      state["cycle"] += 1
      if state["cycle"] >= cycles:
        raise StopLoop()
      events.append(("sleep_offroad", t))
      deliver(state["cycle"])

    def check(self_):
      events.append(("check", drive.states[min(drive.reads - 1, len(drive.states) - 1)]))

    def fetch(self_):
      events.append(("fetch", drive.states[min(drive.reads - 1, len(drive.states) - 1)]))

    lock = os.path.join(self.tmp, "lock")
    with mock.patch.object(u, "Params", lambda *a, **k: params), \
         mock.patch.object(u, "LOCK_FILE", lock), \
         mock.patch.object(u, "WaitTimeHelper", Helper), \
         mock.patch.object(u, "DriveStateReader", lambda: drive), \
         mock.patch.object(u, "wait_for_request", wait_for_request), \
         mock.patch.object(Helper, "sleep", sleep), \
         mock.patch.object(u, "init_overlay", lambda: None), \
         mock.patch.object(u, "set_consistent_flag", lambda c: None), \
         mock.patch.object(u, "set_low_priority", lambda: events.append(("prio",))), \
         mock.patch.object(u, "system_time_valid", lambda: True), \
         mock.patch.object(u, "STAGING_ROOT", self.tmp), \
         mock.patch.object(u, "FINALIZED", os.path.join(self.tmp, "finalized")), \
         mock.patch.object(u.Updater, "set_params", lambda *a, **k: None), \
         mock.patch.object(u.Updater, "check_for_update", check), \
         mock.patch.object(u.Updater, "fetch_update", fetch):
      # skip the stock first-run 60 s wait
      try:
        with mock.patch.object(u.time, "monotonic", u.time.monotonic):
          self._main_skip_first_run(u)
      except StopLoop:
        pass
    return events, params

  def _main_skip_first_run(self, u):
    # first_run only sleeps; make that sleep return at once and count it as cycle -1 (no stop)
    orig = u.WaitTimeHelper.sleep
    calls = {"n": 0}

    def sleep(helper, t):
      calls["n"] += 1
      if calls["n"] == 1:
        return None
      return orig(helper, t)
    with mock.patch.object(u.WaitTimeHelper, "sleep", sleep):
      u.main()

  def test_onroad_park_check_and_download_taps_run(self):
    U = self.u.UserRequest
    events, params = self.run_loop([(True, True)], {0: U.CHECK, 2: U.FETCH}, cycles=4)
    kinds = [e[0] for e in events]
    self.assertIn("check", kinds)
    self.assertIn("fetch", kinds)
    # the check tap checks only; the download tap fetches
    self.assertEqual(kinds.count("check"), 2)
    self.assertEqual(kinds.count("fetch"), 1)
    self.assertIn(("prio",), events)
    self.assertNotIn("DoReboot", [k for k, _ in params.puts])

  def test_onroad_park_idle_does_nothing_on_its_own(self):
    events, _ = self.run_loop([(True, True)], {}, cycles=3)
    kinds = [e[0] for e in events]
    self.assertNotIn("check", kinds)
    self.assertNotIn("fetch", kinds)
    self.assertEqual(kinds.count("wait_onroad"), 3)

  def test_onroad_driving_ignores_taps(self):
    U = self.u.UserRequest
    events, params = self.run_loop([(True, False)], {0: U.CHECK, 1: U.FETCH}, cycles=3)
    kinds = [e[0] for e in events]
    self.assertNotIn("check", kinds)
    self.assertNotIn("fetch", kinds)
    self.assertNotIn("DoReboot", [k for k, _ in params.puts])

  def test_offroad_schedule_unchanged(self):
    events, _ = self.run_loop([(False, True)], {}, cycles=2)
    kinds = [e[0] for e in events]
    self.assertGreaterEqual(kinds.count("check"), 2, events)   # offroad: scheduled check + fetch as stock
    self.assertEqual(kinds.count("check"), kinds.count("fetch"), events)
    self.assertNotIn("wait_onroad", kinds)
    self.assertIn(("sleep_offroad", 1.5 * 60 * 60), events)
    self.assertIn(("prio",), events)


class TestWaitForRequest(unittest.TestCase):
  def setUp(self):
    if why := _native_missing():
      self.skipTest(why)
    from openpilot.system.updated import updated
    self.u = updated

  def test_tap_wakes_immediately(self):
    h = self.u.WaitTimeHelper()
    drive = ScriptedDrive([(True, True)])
    threading.Timer(0.2, h.ready_event.set).start()
    t = time.monotonic()
    self.u.wait_for_request(h, 30.0, drive)
    self.assertLess(time.monotonic() - t, 5.0)

  def test_leaving_park_ends_the_wait(self):
    h = self.u.WaitTimeHelper()

    class Seq:
      n = 0
      def read(self):
        Seq.n += 1
        return (True, True) if Seq.n < 3 else (True, False)
    t = time.monotonic()
    self.assertEqual(self.u.wait_for_request(h, 30.0, Seq()), (True, False))
    self.assertLess(time.monotonic() - t, 5.0)


if __name__ == "__main__":
  unittest.main()
