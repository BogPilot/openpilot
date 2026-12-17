"""comma 3 branch: the raylib UI's default frame rate target is 20 FPS on the comma 3 (tici) and the comma 3X (tizi),
60 elsewhere, with the comma four (mici) paced by vblank control.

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


def test_tici_and_tizi_run_at_20_fps_and_mici_at_60():
  table, fallback = _default_fps_table()
  assert table == {"tici": 20, "tizi": 20}
  assert fallback == 60
  assert table.get("mici", fallback) == 60
  assert "vblank_control = HARDWARE.get_device_type() == 'mici'" in APP.read_text()


def test_fps_env_override_is_kept():
  src = APP.read_text()
  assert 'os.getenv("FPS", ' in src
