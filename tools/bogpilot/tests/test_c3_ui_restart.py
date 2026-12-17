"""comma 3 branch: the manager starts a crashed UI again after a growing wait (1, 2, 4, 8, 16 s, then 30 s), resets the
count once the UI has stayed up for 60 s, logs every crash and restart and has no restart limit. Every other process
keeps the stock behaviour and stays down after it exits.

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


class Loop:
  """Runs ensure_running with a fake monotonic clock."""

  def __init__(self, mod, monkeypatch, procs, t=100.0):
    self.mod, self.procs, self.t = mod, procs, t
    monkeypatch.setattr(mod.time, "monotonic", lambda: self.t)

  def step(self, dt=0.0):
    self.t += dt
    self.mod.ensure_running(self.procs, False, params=None, CP=None)

  def starts(self, name="ui"):
    return self.mod._FakeProcess.started.count(name)


def _crash_and_wait(loop, ui, code=-11):
  """Crash the running ui and step until it is started again; returns the wait in seconds."""
  before = loop.starts()
  ui.proc.exitcode = code
  loop.step()  # the loop that sees the crash schedules the restart
  waited = 0.0
  while loop.starts() == before:
    loop.step(0.5)
    waited += 0.5
    assert waited < 120
  return waited


def test_defaults_off(proc_mod):
  ui, other, native = _procs(proc_mod)
  assert ui.restart_if_crash is True
  assert other.restart_if_crash is False and native.restart_if_crash is False


def test_wait_sequence_and_cap(proc_mod):
  waits = [proc_mod.crash_wait_s(n) for n in range(1, 10)]
  assert waits == [1, 2, 4, 8, 16, 30, 30, 30, 30]
  assert proc_mod.crash_wait_s(10 ** 6) == 30  # no overflow after very many crashes
  assert proc_mod.CRASH_WAIT_MAX_S == 30 and proc_mod.CRASH_COUNT_RESET_S == 60


def test_crashed_ui_waits_then_restarts_and_others_stay_down(proc_mod, monkeypatch):
  ui, other, native = _procs(proc_mod)
  loop = Loop(proc_mod, monkeypatch, [ui, other, native])
  loop.step()
  assert sorted(proc_mod._FakeProcess.started) == ["native", "other", "ui"]
  first_ui, first_other, first_native = ui.proc, other.proc, native.proc
  for p in (ui, other, native):
    p.proc.exitcode = -11
  loop.step()
  assert ui.proc is first_ui  # first crash: 1 s wait, not restarted on the same loop
  loop.step(0.9)
  assert ui.proc is first_ui
  loop.step(0.1)
  assert ui.proc is not first_ui and ui.proc.exitcode is None
  assert other.proc is first_other and native.proc is first_native  # unmarked processes stay down (stock)
  assert loop.starts() == 2 and loop.starts("other") == 1 and loop.starts("native") == 1
  errors = [m for lvl, m in proc_mod._log.lines if lvl == "error"]
  assert any("ui exited with -11" in m and "crash 1" in m and "restarting in 1 s" in m for m in errors)
  assert any("restarting ui after crash 1" in m for m in errors)


def test_waits_grow_to_30_s_without_a_limit(proc_mod, monkeypatch):
  ui, _, _ = _procs(proc_mod)
  loop = Loop(proc_mod, monkeypatch, [ui])
  loop.step()
  waits = [_crash_and_wait(loop, ui) for _ in range(12)]
  assert waits == [1, 2, 4, 8, 16, 30, 30, 30, 30, 30, 30, 30]
  assert loop.starts() == 13  # never gives up
  assert ui.crash_count == 12


def test_count_resets_after_60_s_up(proc_mod, monkeypatch):
  ui, _, _ = _procs(proc_mod)
  loop = Loop(proc_mod, monkeypatch, [ui])
  loop.step()
  assert [_crash_and_wait(loop, ui) for _ in range(4)] == [1, 2, 4, 8]
  loop.step()  # new run seen alive
  loop.step(59.0)
  assert ui.crash_count == 4  # not yet
  assert _crash_and_wait(loop, ui) == 16  # a crash before 60 s up keeps growing
  loop.step()
  loop.step(60.0)
  assert ui.crash_count == 0
  assert any("crash count reset" in m for lvl, m in proc_mod._log.lines if lvl == "info")
  assert _crash_and_wait(loop, ui) == 1


def test_any_exit_code_counts(proc_mod, monkeypatch):
  ui, _, _ = _procs(proc_mod)
  loop = Loop(proc_mod, monkeypatch, [ui])
  loop.step()
  assert _crash_and_wait(loop, ui, code=0) == 1  # a clean exit while it should run is restarted too
  assert _crash_and_wait(loop, ui, code=1) == 2


def test_ui_that_should_not_run_is_not_restarted_and_its_count_clears(proc_mod, monkeypatch):
  run = [True]
  ui = proc_mod.PythonProcess("ui", "x.ui", lambda *a: run[0], restart_if_crash=True)
  loop = Loop(proc_mod, monkeypatch, [ui])
  loop.step()
  assert _crash_and_wait(loop, ui) == 1
  ui.proc.exitcode = 1
  loop.step()
  assert ui.crash_restart_at is not None
  run[0] = False
  loop.step(5.0)
  assert ui.proc is None and ui.crash_count == 0 and ui.crash_restart_at is None
  assert loop.starts() == 2
  run[0] = True
  loop.step()
  assert loop.starts() == 3 and ui.proc.exitcode is None


def test_ui_being_stopped_is_not_restarted(proc_mod, monkeypatch):
  ui, _, _ = _procs(proc_mod)
  loop = Loop(proc_mod, monkeypatch, [ui])
  loop.step()
  ui.shutting_down = True
  ui.proc.exitcode = -2
  assert proc_mod.restart_if_crashed(ui, loop.t + 100) is False
  assert ui.crash_count == 0


def test_running_ui_is_not_touched(proc_mod, monkeypatch):
  ui, _, _ = _procs(proc_mod)
  loop = Loop(proc_mod, monkeypatch, [ui])
  loop.step()
  first = ui.proc
  for _ in range(5):
    loop.step(30.0)
  assert ui.proc is first and proc_mod._FakeProcess.started == ["ui"]
  assert not [m for lvl, m in proc_mod._log.lines if lvl == "error"]


def test_process_config_marks_only_ui():
  marked = []
  for node in ast.walk(ast.parse(CONFIG_PY.read_text())):
    if isinstance(node, ast.Call) and any(k.arg == "restart_if_crash" for k in node.keywords):
      kw = [k for k in node.keywords if k.arg == "restart_if_crash"][0]
      if ast.literal_eval(kw.value) is True:
        marked.append(ast.literal_eval(node.args[0]))
  assert marked == ["ui"]
