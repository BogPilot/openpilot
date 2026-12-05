"""comma 3 branch: the raylib UI's default frame rate target is 20 FPS on the comma 3 (tici), 60 elsewhere.

Parsed from the source so it runs without raylib or a device."""
import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "lib" / "application.py"


def _default_fps_table():
  tree = ast.parse(APP.read_text())
  for node in tree.body:
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_DEFAULT_FPS" for t in node.targets):
      for sub in ast.walk(node.value):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "get" \
           and isinstance(sub.func.value, ast.Dict):
          table = ast.literal_eval(sub.func.value)
          fallback = ast.literal_eval(sub.args[1])
          return table, fallback
  raise AssertionError("_DEFAULT_FPS table not found")


def test_tici_runs_at_20_fps_and_other_devices_fall_back_to_60():
  table, fallback = _default_fps_table()
  assert table == {"tici": 20}
  assert fallback == 60


def test_fps_env_override_is_kept():
  src = APP.read_text()
  assert 'os.getenv("FPS", ' in src
