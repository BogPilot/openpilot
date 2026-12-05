"""comma 3 branch: the manager restarts the UI after it crashes; every other process keeps the stock behaviour.

Host-only: process.py is loaded with stand-ins for the messaging, params and log modules, and multiprocessing is
replaced by a fake Process, so nothing is started."""
import __future__
import ast
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
PROCESS_PY = REPO / "openpilot/system/manager/process.py"
CONFIG_PY = REPO / "openpilot/system/manager/process_config.py"


class Log:
  def __init__(self):
    self.lines = []

  def info(self, msg):
    self.lines.append(("info", msg))

  def error(self, msg):
    self.lines.append(("error", msg))


def _stub(name, **attrs):
  m = types.ModuleType(name)
  m.__dict__.update(attrs)
  return m


@pytest.fixture
def proc_mod(monkeypatch):
  log = Log()
  cereal = _stub("openpilot.cereal", log=types.SimpleNamespace())
  messaging = _stub("openpilot.cereal.messaging")
  cereal.messaging = messaging
  stubs = {
    "setproctitle": _stub("setproctitle", setproctitle=lambda *a: None),
    "openpilot.cereal": cereal,
    "openpilot.cereal.messaging": messaging,
    "opendbc": _stub("opendbc"),
    "opendbc.car": _stub("opendbc.car"),
    "opendbc.car.structs": _stub("opendbc.car.structs", car=types.SimpleNamespace(CarParams=object)),
    "openpilot.common.basedir": _stub("openpilot.common.basedir", BASEDIR=str(REPO)),
    "openpilot.common.params": _stub("openpilot.common.params", Params=object),
    "openpilot.common.swaglog": _stub("openpilot.common.swaglog", cloudlog=log),
  }
  for k, v in stubs.items():
    monkeypatch.setitem(sys.modules, k, v)
  mod = types.ModuleType("process_under_test")
  mod.__file__ = str(PROCESS_PY)
  code = compile(PROCESS_PY.read_text(), str(PROCESS_PY), "exec", flags=__future__.annotations.compiler_flag, dont_inherit=True)
  exec(code, mod.__dict__)

  class FakeProcess:
    started = []

    def __init__(self, name, target, args):
      self.name, self.exitcode, self.pid = name, None, None

    def start(self):
      self.pid = 1000 + len(FakeProcess.started)
      FakeProcess.started.append(self.name)

    def is_alive(self):
      return self.exitcode is None

    def join(self, timeout=None):
      pass

  monkeypatch.setattr(mod, "Process", FakeProcess)
  mod._log = log
  mod._FakeProcess = FakeProcess
  return mod


def _procs(mod):
  ui = mod.PythonProcess("ui", "x.ui", lambda *a: True, restart_if_crash=True)
  other = mod.PythonProcess("other", "x.other", lambda *a: True)
  native = mod.NativeProcess("native", "x", ["./native"], lambda *a: True)
  return ui, other, native


def test_defaults_off(proc_mod):
  ui, other, native = _procs(proc_mod)
  assert ui.restart_if_crash is True
  assert other.restart_if_crash is False and native.restart_if_crash is False


def test_crashed_ui_is_restarted_and_others_are_left_alone(proc_mod, monkeypatch):
  ui, other, native = _procs(proc_mod)
  clock = [100.0]
  monkeypatch.setattr(proc_mod.time, "monotonic", lambda: clock[0])
  procs = {"ui": ui, "other": other, "native": native}
  proc_mod.ensure_running(procs.values(), False, params=None, CP=None)
  assert sorted(proc_mod._FakeProcess.started) == ["native", "other", "ui"]
  first_ui, first_other, first_native = ui.proc, other.proc, native.proc

  # all three crash
  for p in (ui, other, native):
    p.proc.exitcode = -11
  clock[0] += 1.0
  proc_mod.ensure_running(procs.values(), False, params=None, CP=None)
  assert ui.proc is not first_ui and ui.proc.exitcode is None  # relaunched
  assert other.proc is first_other and native.proc is first_native  # stock: stay dead until the manager restarts
  assert proc_mod._FakeProcess.started.count("ui") == 2
  assert any(level == "error" and "ui exited with -11" in msg for level, msg in proc_mod._log.lines)


def test_crash_restarts_are_rate_limited(proc_mod, monkeypatch):
  ui, _, _ = _procs(proc_mod)
  clock = [10.0]
  monkeypatch.setattr(proc_mod.time, "monotonic", lambda: clock[0])
  procs = [ui]
  proc_mod.ensure_running(procs, False, params=None, CP=None)
  ui.proc.exitcode = 1
  proc_mod.ensure_running(procs, False, params=None, CP=None)
  assert proc_mod._FakeProcess.started.count("ui") == 2
  ui.proc.exitcode = 1
  clock[0] += proc_mod.CRASH_RESTART_MIN_INTERVAL / 2
  proc_mod.ensure_running(procs, False, params=None, CP=None)
  assert proc_mod._FakeProcess.started.count("ui") == 2  # too soon: stays down this loop
  clock[0] += proc_mod.CRASH_RESTART_MIN_INTERVAL
  proc_mod.ensure_running(procs, False, params=None, CP=None)
  assert proc_mod._FakeProcess.started.count("ui") == 3


def test_ui_that_should_not_run_is_not_restarted(proc_mod):
  ui = proc_mod.PythonProcess("ui", "x.ui", lambda *a: False, restart_if_crash=True)
  proc_mod.ensure_running([ui], False, params=None, CP=None)
  assert proc_mod._FakeProcess.started == [] and ui.proc is None


def test_running_ui_is_not_touched(proc_mod):
  ui, _, _ = _procs(proc_mod)
  proc_mod.ensure_running([ui], False, params=None, CP=None)
  first = ui.proc
  for _ in range(3):
    proc_mod.ensure_running([ui], False, params=None, CP=None)
  assert ui.proc is first and proc_mod._FakeProcess.started == ["ui"]


def test_process_config_marks_only_ui():
  marked = []
  for node in ast.walk(ast.parse(CONFIG_PY.read_text())):
    if isinstance(node, ast.Call) and any(k.arg == "restart_if_crash" for k in node.keywords):
      kw = [k for k in node.keywords if k.arg == "restart_if_crash"][0]
      if ast.literal_eval(kw.value) is True:
        marked.append(ast.literal_eval(node.args[0]))
  assert marked == ["ui"]
