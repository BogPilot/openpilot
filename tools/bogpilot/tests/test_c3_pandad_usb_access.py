"""comma 3 pandad: the USB access probe (usb_access.py) and how pandad.py uses it.

Host only, no panda: a fake sysfs and /dev tree in tmp_path, a fake log and a fake `run` for the sudo fallback.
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


class Run:
  """Fake subprocess.run for the fallback: records the call, optionally chmods the file like sudo would."""
  def __init__(self, returncode=0, fix=True, raises=None):
    self.calls, self.returncode, self.fix, self.raises = [], returncode, fix, raises

  def __call__(self, cmd, **kw):
    self.calls.append((cmd, kw))
    if self.raises is not None:
      raise self.raises
    if self.fix and self.returncode == 0:
      os.chmod(cmd[-1], 0o666)
    return subprocess.CompletedProcess(cmd, self.returncode, stdout="" if self.returncode == 0 else "sudo: a password is required\n")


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


def check(tree, log, run, **kw):
  return ua.check(log, run=run, sysfs_root=str(tree / "sys"), dev_root=str(tree / "dev"), require_chardev=False, **kw)


def test_no_panda_on_the_bus(tree):
  add_device(tree, "1-1", "05c6", "9091", 1, 2)  # some other USB device
  log, run = Log(), Run()
  p = check(tree, log, run)
  assert p.state == ua.NO_PANDA and p.nodes == [] and run.calls == []
  assert log.events[0][0] == "pandad.usb_access" and log.events[0][1]["state"] == "no_panda"


def test_reachable_panda_logs_identity_and_node(tree):
  path = add_device(tree, "1-1", "3801", "ddcc", 1, 3, 0o664)
  log, run = Log(), Run()
  p = check(tree, log, run)
  assert p.state == ua.OK and run.calls == [] and log.errors == []
  name, kw = log.events[0]
  assert name == "pandad.usb_access"
  assert kw["uid"] == os.getuid() and kw["gid"] == os.getgid() and kw["groups"] == sorted(set(os.getgroups()))
  assert kw["nodes"] == [{"id": "3801:ddcc", "node": path, "mode": "0664", "uid_gid": f"{os.getuid()}:{os.getgid()}",
                          "access": True, "error": ""}]


@pytest.mark.parametrize("vid,pid", [("3801", "ddcc"), ("3801", "ddee"), ("bbaa", "ddcc"), ("bbaa", "ddee")])
def test_every_panda_id_is_found(tree, vid, pid):
  add_device(tree, "1-1", vid, pid, 1, 4)
  assert check(tree, Log(), Run()).state == ua.OK


def test_interfaces_and_bad_entries_are_skipped(tree):
  add_device(tree, "1-1:1.0", "3801", "ddcc", 1, 5)   # an interface directory, not a device
  bad = tree / "sys" / "1-2"
  bad.mkdir()
  (bad / "idVendor").write_text("zz\n")
  assert check(tree, Log(), Run()).state == ua.NO_PANDA


def test_permission_denied_is_not_a_missing_panda(tree):
  path = add_device(tree, "1-1", "3801", "ddcc", 1, 6, 0o000)
  log = Log()
  p = check(tree, log, Run(), allow_fallback=False)
  assert p.state == ua.PERMISSION_DENIED
  assert p.nodes[0].mode == 0 and not p.nodes[0].access
  assert any("permission denied" in e and path in e and "not a missing panda" in e and f"uid {os.getuid()}" in e for e in log.errors)


def test_node_missing_is_its_own_state(tree):
  add_device(tree, "1-1", "3801", "ddcc", 1, 7, node=False)
  log, run = Log(), Run()
  p = check(tree, log, run)
  assert p.state == ua.NODE_MISSING and run.calls == []
  assert "FileNotFoundError" in p.nodes[0].error


def test_fallback_is_one_bounded_chmod_on_that_node_only(tree):
  add_device(tree, "1-1", "05c6", "9091", 1, 2, 0o000)  # another device, also unreachable: never touched
  path = add_device(tree, "1-2", "3801", "ddcc", 1, 8, 0o000)
  log, run = Log(), Run()
  p = check(tree, log, run)
  assert len(run.calls) == 1
  cmd, kw = run.calls[0]
  assert cmd == ["sudo", "-n", "chmod", "0666", path]
  assert kw["timeout"] == ua.CHMOD_TIMEOUT_S == 5.0 and kw["check"] is False
  assert p.state == ua.OK
  names = [e[0] for e in log.events]
  assert names == ["pandad.usb_access", "pandad.usb_chmod_fallback", "pandad.usb_access_after_chmod"]
  fb = dict(log.events[1][1])
  assert fb["cmd"] == f"sudo -n chmod 0666 {path}" and fb["returncode"] == 0 and fb["access"] is True
  assert (os.stat(tree / "dev/001/002").st_mode & 0o777) == 0  # the other node is unchanged


def test_fallback_runs_at_most_once_per_process(tree):
  add_device(tree, "1-1", "3801", "ddcc", 1, 9, 0o000)
  log, run = Log(), Run(returncode=1)
  for _ in range(5):
    p = check(tree, log, run)
  assert len(run.calls) == 1 and p.state == ua.PERMISSION_DENIED
  assert [e[0] for e in log.events].count("pandad.usb_access") == 1  # logged once, not on every retry
  fb = [kw for n, kw in log.events if n == "pandad.usb_chmod_fallback"]
  assert fb[0]["returncode"] == 1 and "password" in fb[0]["output"]
  assert any("did not give access" in e for e in log.errors)


@pytest.mark.parametrize("exc", [subprocess.TimeoutExpired(["sudo"], 5.0), FileNotFoundError("sudo")])
def test_fallback_survives_timeout_and_missing_sudo(tree, exc):
  add_device(tree, "1-1", "3801", "ddcc", 1, 10, 0o000)
  log, run = Log(), Run(raises=exc)
  p = check(tree, log, run)
  assert p.state == ua.PERMISSION_DENIED and len(run.calls) == 1
  fb = [kw for n, kw in log.events if n == "pandad.usb_chmod_fallback"][0]
  assert fb["returncode"] is None and type(exc).__name__ in fb["output"]


def test_fallback_refuses_anything_but_a_usb_device_node(tree):
  dev = tree / "dev"
  outside = tree / "elsewhere"
  outside.write_bytes(b"")
  (dev / "001").mkdir()
  link = dev / "001" / "011"
  link.symlink_to(outside)
  plain = dev / "001" / "012"
  plain.write_bytes(b"")
  log = Log()
  for path, chardev in ((str(outside), False), (str(link), False), (str(dev / "001/../001/012"), False),
                        (str(dev / "1/12"), False), (str(plain), True)):
    ua.Fallback.reset()
    run = Run()
    node = ua.PandaNode(0x3801, 0xddcc, path)
    assert ua.chmod_fallback(node, log, run, dev_root=str(dev), require_chardev=chardev) is False
    assert run.calls == [], path
  assert ua.node_path_ok(str(plain), str(dev), require_chardev=False)
  assert ua.node_path_ok("/dev/bus/usb/001/002", require_chardev=True) in (True, False)  # never raises


def test_no_rule_files_and_no_other_writes():
  src = USB_ACCESS.read_text()
  for bad in ("rules.d", "udevadm", "/etc/", "0777", "shell=True", "chown"):
    assert bad not in src, bad
  assert src.count('"sudo", "-n", "chmod"') == 1


# ---- pandad.py: how the probe changes the panda state machine ----

def load_pandad(monkeypatch, probe_state=None, raise_probe=False):
  log = Log()
  calls = []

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
  for k in ("OK", "NO_PANDA", "NODE_MISSING", "PERMISSION_DENIED"):
    setattr(fake_ua, k, getattr(ua, k))

  def fake_check(lg):
    calls.append(lg)
    if raise_probe:
      raise RuntimeError("probe broke")
    return ua.Probe(probe_state or ua.NO_PANDA)
  fake_ua.check = fake_check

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
  return mod, log, calls, records, Panda


def test_pandad_permission_denied_is_no_access_and_never_flashes(monkeypatch):
  pd, log, calls, records, _ = load_pandad(monkeypatch, ua.PERMISSION_DENIED)
  assert pd.panda_state(0.0) == pd.NO_ACCESS
  assert calls == [log] and records == ["No USB access (permission denied)"]
  assert any("permission denied" in e for e in log.errors)
  for n in range(0, 10):
    assert pd.next_action(pd.NO_ACCESS, n) == "retry"
  assert pd.NO_ACCESS not in pd.NEEDS_FLASH


@pytest.mark.parametrize("state", [ua.NO_PANDA, ua.NODE_MISSING, ua.OK])
def test_pandad_other_probe_results_stay_missing(monkeypatch, state):
  pd, log, calls, records, _ = load_pandad(monkeypatch, state)
  assert pd.panda_state(0.0) == pd.MISSING
  assert records == ["Not found"] and len(calls) == 1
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
  assert calls == []


def test_pandad_main_probes_once_at_startup_before_touching_the_panda(monkeypatch):
  pd = load_pandad(monkeypatch)[0]
  src = inspect.getsource(pd.main)
  start = src.index("usb_check()")
  assert src.count("usb_check()") == 1
  assert start < src.index("Panda.list()") and start < src.index("HARDWARE.reset_internal_panda()")
  assert "backoff_s(len(RETRY_BACKOFF_S)) if state == NO_ACCESS else backoff_s(missing - 1)" in src


def test_chmod_fallback_itself_runs_once_even_when_called_directly(tree):
  path = add_device(tree, "1-1", "3801", "ddcc", 1, 13, 0o000)
  log, run = Log(), Run(returncode=1)
  node = ua.PandaNode(0x3801, 0xddcc, path)
  for _ in range(3):
    ua.chmod_fallback(node, log, run, dev_root=str(tree / "dev"), require_chardev=False)
  assert len(run.calls) == 1
  assert any("already used once" in w for w in log.warnings)
