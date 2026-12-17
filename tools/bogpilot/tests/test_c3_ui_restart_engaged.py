"""comma 3 branch: a dead or restarting ui does not raise processNotRunning, so an engaged drive stays engaged while the
manager restarts it. Every other process that should run and does not still raises processNotRunning, which is a
no-entry and soft-disable event. The ui is still logged as process_not_running.

Host-only: the process check block of SelfdriveD.update_events is run on its own with stand-ins."""
import ast
import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = (ROOT / "openpilot/selfdrive/selfdrived/selfdrived.py").read_text()
TREE = ast.parse(SRC)
EVENTS_SRC = (ROOT / "openpilot/selfdrive/selfdrived/events.py").read_text()

DRIVING = ["controlsd", "selfdrived", "modeld", "camerad", "card", "pandad", "plannerd", "radard", "locationd",
           "soundd", "dmonitoringd", "unknown_service"]


def _module_constant(name):
  for node in TREE.body:
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
      return eval(compile(ast.Expression(node.value), name, "eval"), {"frozenset": frozenset})
  raise AssertionError(f"{name} not found")


def _process_block():
  cls = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "SelfdriveD")
  fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "update_events")
  body = fn.body
  start = next(i for i, n in enumerate(body) if ast.unparse(n).startswith("not_running = {p.name"))
  end = next(i for i in range(start, len(body))
             if isinstance(body[i], ast.If) and "processNotRunning" in ast.unparse(body[i].body))
  block = [copy.deepcopy(n) for n in body[start:end + 1]]
  block[-1].orelse = []  # the camera and other checks after it are not part of this test
  return block


def _run(down, names=None):
  names = names or ["ui", *DRIVING]
  events, logs = [], []
  procs = [SimpleNamespace(name=n, running=n not in down, shouldBeRunning=True) for n in names]
  sm = {'managerState': SimpleNamespace(processes=procs)}
  self = SimpleNamespace(CP=SimpleNamespace(brand="tesla"), not_running_prev=None,
                         events=SimpleNamespace(add=events.append), bogpilot_not_running=None)
  self.sm = type("SM", (), {"recv_frame": {'managerState': 1}, "__getitem__": lambda s, k: sm[k]})()
  ns = {"self": self, "EventName": SimpleNamespace(processNotRunning="processNotRunning"),
        "cloudlog": SimpleNamespace(event=lambda *a, **k: logs.append(set(k["not_running"]))),
        "ignored_processes": lambda CP: frozenset(), "RESTARTED_UI_PROCESSES": _module_constant("RESTARTED_UI_PROCESSES")}
  exec(compile(ast.Module(body=_process_block(), type_ignores=[]), "process_block", "exec"), ns)
  return events, logs, self.bogpilot_not_running


def test_only_ui_is_exempt():
  assert _module_constant("RESTARTED_UI_PROCESSES") == frozenset({"ui"})


def test_dead_ui_alone_does_not_disable_but_is_logged():
  events, logs, flag = _run({"ui"})
  assert events == [] and flag is False
  assert logs == [{"ui"}]


@pytest.mark.parametrize("proc", DRIVING)
def test_dead_driving_process_still_disables(proc):
  events, logs, flag = _run({proc})
  assert events == ["processNotRunning"] and flag is True
  assert logs == [{proc}]


@pytest.mark.parametrize("proc", DRIVING)
def test_dead_ui_does_not_hide_a_dead_driving_process(proc):
  events, logs, flag = _run({"ui", proc})
  assert events == ["processNotRunning"] and flag is True
  assert logs == [{"ui", proc}]


def test_everything_running_raises_nothing():
  events, logs, flag = _run(set())
  assert events == [] and logs == [] and flag is False


def test_process_not_running_is_no_entry_and_soft_disable():
  tree = ast.parse(EVENTS_SRC)
  entry = None
  for node in ast.walk(tree):
    if isinstance(node, ast.Dict):
      for k, v in zip(node.keys, node.values):
        if k is not None and ast.unparse(k) == "EventName.processNotRunning":
          entry = v
  assert isinstance(entry, ast.Dict)
  kinds = {ast.unparse(k) for k in entry.keys}
  assert {"ET.NO_ENTRY", "ET.SOFT_DISABLE"} <= kinds


def test_wiring():
  assert "alerting = not_running - RESTARTED_UI_PROCESSES" in SRC
  assert "p.name not in ignored_processes(self.CP)" in SRC  # the brand gate is unchanged
