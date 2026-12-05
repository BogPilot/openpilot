"""comma 3: a loggerd crash raises no processNotRunning when NVMe is expected, as in comma release-tici
selfdrived.py:125-130 (device check, NVMe condition and the alert-only filter). Every other process still alerts,
and a loggerd crash still alerts on other devices or without NVMe."""
import ast
import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = (ROOT / "openpilot/selfdrive/selfdrived/selfdrived.py").read_text()
TREE = ast.parse(SRC)


def _module_funcs(*names):
  nodes = [n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name in names]
  assert len(nodes) == len(names)
  return nodes


def _ns(exists=False, isfile=False):
  fake_os = SimpleNamespace(path=SimpleNamespace(exists=lambda p: exists and p == '/dev/nvme0n1',
                                                 isfile=lambda p: isfile and p == "/persist/comma/living-in-the-moment"))
  ns = {"os": fake_os}
  exec(compile(ast.Module(body=_module_funcs("nvme_expected", "tici_ignored_processes"), type_ignores=[]), "f", "exec"), ns)
  return ns


@pytest.mark.parametrize("exists,isfile,expected", [(True, False, True), (True, True, True), (False, False, True),
                                                    (False, True, False)])
def test_nvme_expected_is_release_ticis_condition(exists, isfile, expected):
  assert _ns(exists, isfile)["nvme_expected"]() is expected


def test_only_loggerd_and_only_on_tici_with_nvme():
  f = _ns()["tici_ignored_processes"]
  assert f("tici", True) == {"loggerd"}
  assert f("tici", False) == frozenset()
  for dev in ("tizi", "mici", "pc", ""):
    assert f(dev, True) == frozenset()


def _update_block():
  cls = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "SelfdriveD")
  fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "update_events")
  body = fn.body
  start = next(i for i, n in enumerate(body) if ast.unparse(n).startswith("not_running = {p.name"))
  # not_running, logging, alerting set, driver-alert flag, the processNotRunning if (without its else branch)
  block = body[start:start + 5]
  last = block[-1]
  assert isinstance(last, ast.If) and "processNotRunning" in ast.unparse(last.body)
  block[-1] = copy.deepcopy(last)
  block[-1].orelse = []
  return block


def _run(ignored, down, brand="tesla"):
  events, logs = [], []
  procs = [SimpleNamespace(name=n, running=n not in down, shouldBeRunning=True)
           for n in ("loggerd", "controlsd", "modeld", "pandad", "qcomgpsd")]
  self = SimpleNamespace(sm=SimpleNamespace(recv_frame={'managerState': 1}, __getitem__=None),
                         CP=SimpleNamespace(brand=brand), not_running_prev=None, tici_ignored_processes=ignored,
                         events=SimpleNamespace(add=events.append), bogpilot_not_running=None)
  sm = {'managerState': SimpleNamespace(processes=procs)}
  self.sm = type("SM", (), {"recv_frame": {'managerState': 1}, "__getitem__": lambda s, k: sm[k]})()
  ns = {"self": self, "EventName": SimpleNamespace(processNotRunning="processNotRunning"),
        "cloudlog": SimpleNamespace(event=lambda *a, **k: logs.append(k["not_running"])),
        "ignored_processes": lambda CP: set()}
  exec(compile(ast.Module(body=_update_block(), type_ignores=[]), "u", "exec"), ns)
  return events, logs, self.bogpilot_not_running


def test_loggerd_crash_ignored_when_nvme_expected_but_still_logged():
  events, logs, flag = _run(frozenset({"loggerd"}), {"loggerd"})
  assert events == [] and flag is False
  assert logs == [{"loggerd"}]


def test_loggerd_crash_alerts_without_nvme_or_off_tici():
  events, logs, flag = _run(frozenset(), {"loggerd"})
  assert events == ["processNotRunning"] and flag is True


@pytest.mark.parametrize("proc", ["controlsd", "modeld", "pandad"])
def test_other_crashes_still_alert(proc):
  for ignored in (frozenset({"loggerd"}), frozenset()):
    events, _, flag = _run(ignored, {proc})
    assert events == ["processNotRunning"] and flag is True
    events, _, _ = _run(ignored, {proc, "loggerd"})
    assert events == ["processNotRunning"]


def test_wiring():
  assert "self.tici_ignored_processes = tici_ignored_processes(HARDWARE.get_device_type(), nvme_expected())" in SRC
  assert "  tici_ignored_processes = frozenset()\n" in SRC  # partially built instances keep every alert
  assert "p.name not in ignored_processes(self.CP)" in SRC  # brand gate unchanged
