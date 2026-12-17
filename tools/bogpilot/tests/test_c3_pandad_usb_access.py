"""comma 3 pandad: the USB access probe (usb_access.py) and how pandad.py uses it.

Host only, no panda: a fake sysfs and /dev tree in tmp_path, and a fake log. The probe only reads and logs.
pandad.py is loaded with stub panda, params, hardware and log modules (the real ones need the device build).
"""
import __future__
import importlib.util
import inspect
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
USB_ACCESS = ROOT / "openpilot/selfdrive/pandad/usb_access.py"
PANDAD = ROOT / "openpilot/selfdrive/pandad/pandad.py"


def _load_usb_access():
  spec = importlib.util.spec_from_file_location("c3_usb_access_under_test", USB_ACCESS)
  mod = importlib.util.module_from_spec(spec)
  sys.modules[spec.name] = mod  # dataclasses look the module up by name
  spec.loader.exec_module(mod)
  return mod


ua = _load_usb_access()


class Log:
  def __init__(self):
    self.events, self.errors, self.warnings = [], [], []

  def event(self, name, **kw):
    self.events.append((name, kw))

  def error(self, msg):
    self.errors.append(msg)

  def warning(self, msg):
    self.warnings.append(msg)

  def info(self, msg):
    pass

  def exception(self, msg):
    self.errors.append("exception: " + msg)




def add_device(root, name, vid, pid, bus, dev, mode=0o664, node=True):
  d = root / "sys" / name
  d.mkdir(parents=True)
  for k, v in (("idVendor", vid), ("idProduct", pid), ("busnum", str(bus)), ("devnum", str(dev))):
    (d / k).write_text(v + "\n")
  path = root / "dev" / f"{bus:03d}" / f"{dev:03d}"
  if node:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    os.chmod(path, mode)
  return str(path)


@pytest.fixture
def tree(tmp_path):
  ua.reset_for_tests()
  (tmp_path / "sys").mkdir()
  (tmp_path / "dev").mkdir()
  yield tmp_path
  for p in (tmp_path / "dev").rglob("*"):
    if p.is_file():
      os.chmod(p, 0o644)
  ua.reset_for_tests()


def check(tree, log):
  return ua.check(log, sysfs_root=str(tree / "sys"), dev_root=str(tree / "dev"))


def test_no_panda_on_the_bus(tree):
  add_device(tree, "1-1", "05c6", "9091", 1, 2)  # some other USB device
  log = Log()
  p = check(tree, log)
  assert p.state == ua.NO_PANDA and p.nodes == []
  assert log.events[0][0] == "pandad.usb_access" and log.events[0][1]["state"] == "no_panda"


def test_reachable_panda_logs_identity_and_node(tree):
  path = add_device(tree, "1-1", "3801", "ddcc", 1, 3, 0o664)
  log = Log()
  p = check(tree, log)
  assert p.state == ua.OK and log.errors == []
  name, kw = log.events[0]
  assert name == "pandad.usb_access"
  assert kw["uid"] == os.getuid() and kw["gid"] == os.getgid() and kw["groups"] == sorted(set(os.getgroups()))
  assert kw["nodes"] == [{"id": "3801:ddcc", "node": path, "mode": "0664", "uid_gid": f"{os.getuid()}:{os.getgid()}",
                          "access": True, "error": ""}]


@pytest.mark.parametrize("vid,pid", [("3801", "ddcc"), ("3801", "ddee"), ("bbaa", "ddcc"), ("bbaa", "ddee")])
def test_every_panda_id_is_found(tree, vid, pid):
  add_device(tree, "1-1", vid, pid, 1, 4)
  assert check(tree, Log()).state == ua.OK


def test_interfaces_and_bad_entries_are_skipped(tree):
  add_device(tree, "1-1:1.0", "3801", "ddcc", 1, 5)   # an interface directory, not a device
  bad = tree / "sys" / "1-2"
  bad.mkdir()
  (bad / "idVendor").write_text("zz\n")
  assert check(tree, Log()).state == ua.NO_PANDA


def test_permission_denied_is_not_a_missing_panda(tree):
  path = add_device(tree, "1-1", "3801", "ddcc", 1, 6, 0o000)
  log = Log()
  p = check(tree, log)
  assert p.state == ua.PERMISSION_DENIED
  assert p.nodes[0].mode == 0 and not p.nodes[0].access
  assert any("permission denied" in e and path in e and "not a missing panda" in e and f"uid {os.getuid()}" in e for e in log.errors)


def test_node_missing_is_its_own_state(tree):
  add_device(tree, "1-1", "3801", "ddcc", 1, 7, node=False)
  log = Log()
  p = check(tree, log)
  assert p.state == ua.NODE_MISSING
  assert "FileNotFoundError" in p.nodes[0].error












# ---- pandad.py: how the probe changes the panda state machine ----

def load_pandad(monkeypatch, probe_state=None, raise_probe=False, wait_state=None, raise_wait=False):
  log = Log()
  calls = []
  waits = []

  class Panda:
    found = False
    @staticmethod
    def wait_for_panda(serial, timeout):
      return Panda.found
    @staticmethod
    def list():
      return []

  class PandaFirmwareMismatch(Exception):
    hw_type = None

  class PandaRefused(Exception):
    hw_type = None

  fake_ua = types.ModuleType("usb_access")
  for k in ("OK", "NO_PANDA", "NODE_MISSING", "PERMISSION_DENIED", "WAITING_STATES"):
    setattr(fake_ua, k, getattr(ua, k))

  def fake_check(lg):
    calls.append(lg)
    if raise_probe:
      raise RuntimeError("probe broke")
    return ua.Probe(probe_state or ua.NO_PANDA)
  fake_ua.check = fake_check

  def fake_wait(lg):
    waits.append(lg)
    if raise_wait:
      raise RuntimeError("wait broke")
    return ua.Probe(wait_state or probe_state or ua.NO_PANDA)
  fake_ua.wait_for_access = fake_wait

  pkg = types.ModuleType("openpilot.selfdrive.pandad")
  pkg.usb_access = fake_ua
  stubs = {
    "panda_tici": types.ModuleType("panda_tici"),
    "panda_tici.python": types.SimpleNamespace(Panda=Panda, PandaDFU=object, PandaFirmwareMismatch=PandaFirmwareMismatch,
                                               PandaRefused=PandaRefused),
    "openpilot.common.basedir": types.SimpleNamespace(BASEDIR=str(ROOT)),
    "openpilot.common.params": types.SimpleNamespace(Params=object),
    "openpilot.common.hardware": types.SimpleNamespace(HARDWARE=object()),
    "openpilot.common.hardware.comma.device_id": types.SimpleNamespace(is_tizi_test=lambda: False),
    "openpilot.common.swaglog": types.SimpleNamespace(cloudlog=log),
    "openpilot.selfdrive.pandad": pkg,
    "openpilot.selfdrive.pandad.usb_access": fake_ua,
  }
  for k, v in stubs.items():
    monkeypatch.setitem(sys.modules, k, v)
  mod = types.ModuleType("c3_pandad_under_test")
  code = compile(PANDAD.read_text(), str(PANDAD), "exec", flags=__future__.annotations.compiler_flag, dont_inherit=True)
  exec(code, mod.__dict__)
  records = []
  mod.record_panda_firmware = records.append
  mod.waits = waits
  return mod, log, calls, records, Panda


def test_pandad_permission_denied_is_no_access_and_never_flashes(monkeypatch):
  pd, log, calls, records, _ = load_pandad(monkeypatch, ua.PERMISSION_DENIED)
  assert pd.panda_state(0.0) == pd.NO_ACCESS
  assert calls == [log, log] and len(pd.waits) == 1 and records == ["No USB access (permission denied)"]
  assert any("permission denied" in e for e in log.errors)
  for n in range(0, 10):
    assert pd.next_action(pd.NO_ACCESS, n) == "retry"
  assert pd.NO_ACCESS not in pd.NEEDS_FLASH


@pytest.mark.parametrize("state", [ua.NO_PANDA, ua.NODE_MISSING, ua.OK])
def test_pandad_other_probe_results_stay_missing(monkeypatch, state):
  pd, log, calls, records, _ = load_pandad(monkeypatch, state)
  assert pd.panda_state(0.0) == pd.MISSING
  assert records == ["Not found"]
  waiting = state == ua.NODE_MISSING  # a panda on the bus whose node is not there yet is waited for; the rest is not
  assert len(calls) == (2 if waiting else 1) and len(pd.waits) == (1 if waiting else 0)
  assert pd.next_action(pd.MISSING, pd.MISSING_BEFORE_RECOVER) == "flash"  # upstream DFU recovery is unchanged


def test_pandad_probe_failure_is_not_fatal(monkeypatch):
  pd, log, calls, records, _ = load_pandad(monkeypatch, raise_probe=True)
  assert pd.panda_state(0.0) == pd.MISSING
  assert "exception: pandad.usb_access_check_failed" in log.errors


def test_pandad_found_panda_skips_the_probe(monkeypatch):
  pd, log, calls, records, Panda = load_pandad(monkeypatch, ua.PERMISSION_DENIED)
  Panda.found = True
  pd.Panda = None  # opening it fails on purpose: only the probe call count matters here
  pd.panda_state(0.0)
  assert calls == [] and pd.waits == []


def test_pandad_main_probes_once_at_startup_before_touching_the_panda(monkeypatch):
  pd = load_pandad(monkeypatch)[0]
  src = inspect.getsource(pd.main)
  start = src.index("usb_check()")
  assert src.count("usb_check()") == 1
  assert start < src.index("Panda.list()") and start < src.index("HARDWARE.reset_internal_panda()")
  assert "backoff_s(len(RETRY_BACKOFF_S)) if state == NO_ACCESS else backoff_s(missing - 1)" in src


def test_permission_denied_changes_nothing_and_runs_nothing(tree, monkeypatch):
  """No chmod, no sudo, no rule file: the probe only logs. Access comes from the launch-time rule (test_c3_panda_usb_rule.py)."""
  path = add_device(tree, "1-1", "3801", "ddcc", 1, 8, 0o000)
  ran = []
  monkeypatch.setattr(subprocess, "run", lambda *a, **k: ran.append(a))
  monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: ran.append(a))
  monkeypatch.setattr(os, "chmod", lambda *a, **k: ran.append(a))
  log = Log()
  for _ in range(3):
    p = check(tree, log)
  assert p.state == ua.PERMISSION_DENIED and ran == []
  assert (os.stat(path).st_mode & 0o777) == 0
  assert [e[0] for e in log.events] == ["pandad.usb_access"]  # logged once, not on every retry
  assert sum("permission denied" in e for e in log.errors) == 1


def test_probe_module_is_read_only():
  src = USB_ACCESS.read_text()
  for bad in ("sudo -n", "chmod(", "import subprocess", "rules.d", "chown", "shell=True", "os.system"):
    assert bad not in src, bad
  for gone in ("chmod_fallback", "Fallback", "node_path_ok", "allow_fallback"):
    assert gone not in src


# ---- the wait for access (usb_access.wait_for_access), host only: fake sysfs, fake clock, no real sleeping ----

class FakeTime:
  """A clock that only moves when sleep is called; on_sleep(n) runs after the n-th sleep (to change the fake tree)."""
  def __init__(self, on_sleep=None):
    self.now, self.sleeps, self.on_sleep = 1000.0, [], on_sleep

  def clock(self):
    return self.now

  def sleep(self, s):
    self.sleeps.append(s)
    self.now += s
    if self.on_sleep:
      self.on_sleep(len(self.sleeps))


def wait(tree, log, ft, **kw):
  return ua.wait_for_access(log, sysfs_root=str(tree / "sys"), dev_root=str(tree / "dev"), clock=ft.clock, sleep=ft.sleep, **kw)


def test_wait_defaults():
  assert ua.ACCESS_WAIT_S == 15.0 and ua.ACCESS_POLL_S == 0.1
  assert set(ua.WAITING_STATES) == {ua.NODE_MISSING, ua.PERMISSION_DENIED}


def test_wait_accessible_panda_returns_at_once_silently(tree):
  add_device(tree, "1-1", "3801", "ddcc", 1, 3, 0o664)
  log, ft = Log(), FakeTime()
  p = wait(tree, log, ft)
  assert p.state == ua.OK and ft.sleeps == []
  assert log.events == [] and log.errors == [] and log.warnings == []


def test_wait_no_panda_returns_at_once(tree):
  add_device(tree, "1-1", "05c6", "9091", 1, 2)
  log, ft = Log(), FakeTime()
  assert wait(tree, log, ft).state == ua.NO_PANDA
  assert ft.sleeps == [] and log.events == [] and log.warnings == []


def test_wait_permission_opens_up_after_n_polls(tree):
  path = add_device(tree, "1-1", "3801", "ddcc", 1, 6, 0o000)
  log = Log()
  ft = FakeTime(lambda n: os.chmod(path, 0o666) if n == 4 else None)
  p = wait(tree, log, ft)
  assert p.state == ua.OK
  assert ft.sleeps == [0.1] * 4
  assert len(log.warnings) == 2 and "waiting up to 15 s" in log.warnings[0] and "usable after 0.4 s" in log.warnings[1]
  assert log.errors == []
  assert log.events == [("pandad.usb_access_wait", {"result": "ok", "waited_ms": 400, "polls": 4, "timeout_s": 15.0})]


def test_wait_node_appears_after_n_polls(tree):
  d = tree / "sys" / "1-1"
  add_device(tree, "1-1", "3801", "ddcc", 1, 7, node=False)
  log = Log()

  def make_node(n):
    if n == 2:
      node = tree / "dev" / "001" / "007"
      node.parent.mkdir(parents=True, exist_ok=True)
      node.write_bytes(b"")
      os.chmod(node, 0o664)
  p = wait(tree, log, FakeTime(make_node))
  assert p.state == ua.OK and "node_missing" in log.warnings[0]


def test_wait_times_out_and_only_logs(tree):
  path = add_device(tree, "1-1", "3801", "ddcc", 1, 6, 0o000)
  log, ft = Log(), FakeTime()
  p = wait(tree, log, ft)
  assert p.state == ua.PERMISSION_DENIED
  assert abs(sum(ft.sleeps) - 15.0) < 1e-6 and max(ft.sleeps) <= 0.1 + 1e-9
  assert abs(ft.now - 1015.0) < 1e-6  # never waits past the bound
  assert len(log.errors) == 1 and "still not usable" in log.errors[0] and "carrying on" in log.errors[0]
  still = [w for w in log.warnings if "still waiting" in w]
  assert len(still) == 2  # one every 5 s, not on every poll
  assert log.events[0][0] == "pandad.usb_access_wait" and log.events[0][1]["result"] == "permission_denied"
  assert (os.stat(path).st_mode & 0o777) == 0  # nothing was changed


def test_wait_custom_timeout_and_poll(tree):
  add_device(tree, "1-1", "3801", "ddcc", 1, 6, 0o000)
  ft = FakeTime()
  wait(tree, Log(), ft, timeout_s=1.0, poll_s=0.25)
  assert ft.sleeps == [0.25] * 4


def test_wait_zero_timeout_does_not_sleep(tree):
  add_device(tree, "1-1", "3801", "ddcc", 1, 6, 0o000)
  ft = FakeTime()
  assert wait(tree, Log(), ft, timeout_s=0).state == ua.PERMISSION_DENIED
  assert ft.sleeps == []


def test_wait_stops_when_the_panda_leaves_the_bus(tree):
  add_device(tree, "1-1", "3801", "ddcc", 1, 6, 0o000)
  log = Log()

  def unplug(n):
    if n == 3:
      for f in (tree / "sys" / "1-1").iterdir():
        f.unlink()
      (tree / "sys" / "1-1").rmdir()
  p = wait(tree, log, FakeTime(unplug))
  assert p.state == ua.NO_PANDA and any("left the USB bus" in w for w in log.warnings)


def test_wait_runs_nothing_and_changes_nothing(tree, monkeypatch):
  path = add_device(tree, "1-1", "3801", "ddcc", 1, 6, 0o000)
  ran = []
  monkeypatch.setattr(subprocess, "run", lambda *a, **k: ran.append(a))
  monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: ran.append(a))
  monkeypatch.setattr(os, "chmod", lambda *a, **k: ran.append(a))
  wait(tree, Log(), FakeTime(), timeout_s=2.0)
  assert ran == [] and (os.stat(path).st_mode & 0o777) == 0


# ---- pandad.py: the wait inside panda_state ----

class _FoundPanda:
  """A panda that can be opened and is current: panda_state returns READY."""
  def __init__(self, cli=False):
    pass

  def __enter__(self):
    return self

  def __exit__(self, *a):
    return False
  hw_type, bootstub = 6, False

  def get_version(self):
    return b"v1"

  def up_to_date(self):
    return True


@pytest.mark.parametrize("state", [ua.PERMISSION_DENIED, ua.NODE_MISSING])
def test_pandad_waits_for_a_panda_whose_node_is_not_usable(monkeypatch, state):
  pd, log, calls, records, Panda = load_pandad(monkeypatch, state, wait_state=ua.OK)
  looked = []
  _FoundPanda.wait_for_panda = staticmethod(lambda serial, timeout: looked.append(timeout) or bool(len(looked) > 1))
  pd.Panda = _FoundPanda  # the first scan finds nothing (it cannot open the node); the one after the wait does
  assert pd.panda_state(0.0) == pd.READY
  assert len(pd.waits) == 1 and looked == [0.0, pd.RETRY_WAIT_S]
  assert records == ["v1"]


def test_pandad_wait_that_times_out_is_no_access_as_before(monkeypatch):
  pd, log, calls, records, _ = load_pandad(monkeypatch, ua.PERMISSION_DENIED)  # the wait returns the same probe
  assert pd.panda_state(0.0) == pd.NO_ACCESS and len(pd.waits) == 1
  assert pd.next_action(pd.NO_ACCESS, 0) == "retry"


def test_pandad_access_after_the_wait_but_no_panda_is_missing(monkeypatch):
  pd, log, calls, records, _ = load_pandad(monkeypatch, ua.PERMISSION_DENIED, wait_state=ua.OK)
  seen = iter([ua.PERMISSION_DENIED, ua.OK])  # the probe before the wait, then after it
  pd.usb_check = lambda: ua.Probe(next(seen))
  assert pd.panda_state(0.0) == pd.MISSING and len(pd.waits) == 1  # Panda.wait_for_panda stays False
  assert records == ["Not found"]


@pytest.mark.parametrize("state", [ua.OK, ua.NO_PANDA])
def test_pandad_does_not_wait_when_there_is_nothing_to_wait_for(monkeypatch, state):
  pd = load_pandad(monkeypatch, state)[0]
  assert pd.panda_state(0.0) == pd.MISSING and pd.waits == []


def test_pandad_never_waits_when_the_panda_answers(monkeypatch):
  pd, log, calls, records, Panda = load_pandad(monkeypatch, ua.PERMISSION_DENIED)
  _FoundPanda.wait_for_panda = staticmethod(lambda serial, timeout: True)
  pd.Panda = _FoundPanda
  assert pd.panda_state(0.0) == pd.READY and pd.waits == [] and calls == []


def test_pandad_wait_failure_is_not_fatal(monkeypatch):
  pd, log, calls, records, _ = load_pandad(monkeypatch, ua.PERMISSION_DENIED, raise_wait=True)
  assert pd.panda_state(0.0) == pd.NO_ACCESS
  assert "exception: pandad.usb_access_wait_failed" in log.errors
