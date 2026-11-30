"""Core layout guard.

On the c3x the UI is pinned FIFO-54 to core 5 and averaged 83% of that core on the road.
plannerd (13%) and radard (4%) were also pinned to core 5 at FIFO-52, so radarState was
published late and its 1 s average frequency fell below 16 Hz (commIssueAvgFreq). The
latency-critical control services must not share a core with the UI.

Startup: plannerd and radard read CarParams and build their state before the core 7 pin (FIFO 51 under modeld's FIFO 54
there), then pin right before the main loop, so the loop itself still runs on core 7.
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # openpilot/selfdrive


def _core(path: str):
  src = (ROOT / path).read_text()
  m = re.search(r"^\s*config_realtime_process\(([^,]+),", src, re.M)
  assert m, f"no config_realtime_process in {path}"
  return ast.literal_eval(m.group(1).strip())


def _cores(v):
  return set(v) if isinstance(v, (list, tuple)) else {v}


def test_ui_core_is_not_shared_with_planner_or_radar():
  ui = _cores(5)  # ui.py: cores = {5, }
  assert re.search(r"cores = \{5, \}", (ROOT / "ui/ui.py").read_text())
  for p in ("controls/plannerd.py", "controls/radard.py"):
    assert not (_cores(_core(p)) & ui), p


def test_planner_and_radar_not_on_controls_core():
  ctrl = _cores(_core("controls/controlsd.py"))  # core 4: controlsd/selfdrived/card
  for p in ("controls/plannerd.py", "controls/radard.py"):
    assert not (_cores(_core(p)) & ctrl), p


def test_planner_and_radar_stay_on_online_big_core_and_below_ui_priority():
  for p in ("controls/plannerd.py", "controls/radard.py"):
    assert _cores(_core(p)) <= {4, 5, 6, 7}
    assert "Priority.CTRL_LOW" in (ROOT / p).read_text()


def test_planner_and_radar_are_not_on_the_camerad_core():
  """camerad (system/camerad/main.cc set_core_affinity({6})) is SCHED_OTHER on an isolated core: any FIFO task
  pinned there preempts it. plannerd/radard (FIFO 51) go to core 7 where modeld (FIFO 54) outranks them."""
  cam = _cores(int(re.search(r"set_core_affinity\(\{(\d+)\}\)", (ROOT.parent / "system/camerad/main.cc").read_text()).group(1)))
  assert cam == {6}
  for p in ("controls/plannerd.py", "controls/radard.py"):
    assert not (_cores(_core(p)) & cam), p
    assert _cores(_core(p)) == {7}, p
  modeld = re.search(r"config_realtime_process\((\d+), (\d+)\)", (ROOT / "modeld/modeld.py").read_text())
  assert int(modeld.group(1)) == 7 and int(modeld.group(2)) > 51   # modeld outranks plannerd/radard (51) on that core


def _main(path):
  tree = ast.parse((ROOT / path).read_text())
  return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")


def _is_pin(stmt):
  return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name)
          and stmt.value.func.id == "config_realtime_process")


def test_planner_and_radar_pin_after_the_carparams_read_right_before_the_loop():
  for p in ("controls/plannerd.py", "controls/radard.py"):
    body = _main(p).body
    pins = [i for i, st in enumerate(body) if _is_pin(st)]
    assert len(pins) == 1, p                                   # one pin, at the top level of main()
    pins_anywhere = [n for n in ast.walk(_main(p)) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "config_realtime_process"]
    assert len(pins_anywhere) == 1, p
    i = pins[0]
    args = body[i].value.args
    assert ast.literal_eval(args[0]) == 7 and ast.unparse(args[1]) == "Priority.CTRL_LOW", p
    cp_reads = [j for j, st in enumerate(body) if "'CarParams'" in ast.unparse(st) and "block=True" in ast.unparse(st)]
    assert cp_reads and max(cp_reads) < i, p                   # CarParams is read before the pin
    assert isinstance(body[i + 1], ast.While), p               # and the pin is the last step before the main loop
