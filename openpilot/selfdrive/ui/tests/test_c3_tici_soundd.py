"""comma 3 branch: soundd keeps the main branch alert volume curve.

The comma 3 (tici) uses the default curve (AMBIENT_DB 22, VOLUME_BASE 20); only the comma 3X (tizi) gets
AMBIENT_DB 30 and VOLUME_BASE 10, exactly as on the main branch. Parsed from the source so it runs without audio
libraries or a device."""
import ast
import math
from pathlib import Path

SOUNDD = Path(__file__).resolve().parents[1] / "soundd.py"
CURVE_NAMES = ("AMBIENT_DB", "DB_SCALE", "VOLUME_BASE", "MIN_VOLUME", "MAX_VOLUME")


def _tree():
  return ast.parse(SOUNDD.read_text())


def _assigns(body):
  return {t.id: ast.literal_eval(n.value) for n in body if isinstance(n, ast.Assign) for t in n.targets
          if isinstance(t, ast.Name) and t.id in CURVE_NAMES}


def _device_ifs():
  return [n for n in _tree().body if isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
          and isinstance(n.test.left, ast.Call) and getattr(n.test.left.func, "attr", "") == "get_device_type"]


def _curve(device_type):
  vals = _assigns(_tree().body)
  for node in _device_ifs():
    if isinstance(node.test.ops[0], ast.Eq) and ast.literal_eval(node.test.comparators[0]) == device_type:
      vals.update(_assigns(node.body))
  return vals


def test_device_branch_matches_main_branch():
  ifs = _device_ifs()
  assert len(ifs) == 1
  node = ifs[0]
  assert isinstance(node.test.ops[0], ast.Eq)
  assert ast.literal_eval(node.test.comparators[0]) == "tizi"
  assert _assigns(node.body) == {"AMBIENT_DB": 30, "VOLUME_BASE": 10}
  assert not node.orelse


def test_tici_uses_main_branch_defaults():
  assert _curve("tici") == {"AMBIENT_DB": 22, "DB_SCALE": 30, "VOLUME_BASE": 20, "MIN_VOLUME": 0.1, "MAX_VOLUME": 1.0}
  assert "math.pow(VOLUME_BASE, (np.clip(volume, MIN_VOLUME, MAX_VOLUME) - 1))" in SOUNDD.read_text()


def test_tici_curve_values():
  c = _curve("tici")

  def vol(db):
    v = ((db - c["AMBIENT_DB"]) / c["DB_SCALE"]) * (c["MAX_VOLUME"] - c["MIN_VOLUME"]) + c["MIN_VOLUME"]
    return math.pow(c["VOLUME_BASE"], min(max(v, c["MIN_VOLUME"]), c["MAX_VOLUME"]) - 1)

  assert math.isclose(vol(22), 20 ** -0.9)
  assert vol(52) == 1.0
  assert math.isclose(vol(50), 20 ** (((50 - 22) / 30) * 0.9 + 0.1 - 1))
