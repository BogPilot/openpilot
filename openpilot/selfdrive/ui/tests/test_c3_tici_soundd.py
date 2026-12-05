"""comma 3 branch: soundd uses the stock comma 3 volume curve on the tici (AMBIENT_DB 30, power base 10).

Parsed from the source so it runs without audio libraries or a device."""
import ast
from pathlib import Path

SOUNDD = Path(__file__).resolve().parents[1] / "soundd.py"


def _module_ifs():
  return [n for n in ast.parse(SOUNDD.read_text()).body if isinstance(n, ast.If)]


def _device_if():
  for node in _module_ifs():
    t = node.test
    if isinstance(t, ast.Compare) and isinstance(t.left, ast.Call) and getattr(t.left.func, "attr", "") == "get_device_type":
      return node
  raise AssertionError("device type branch not found")


def _assigns(body):
  return {t.id: ast.literal_eval(n.value) for n in body if isinstance(n, ast.Assign) for t in n.targets}


def test_tici_gets_ambient_30_and_base_10():
  node = _device_if()
  assert isinstance(node.test.ops[0], ast.Eq)
  assert ast.literal_eval(node.test.comparators[0]) == "tici"
  assert _assigns(node.body) == {"AMBIENT_DB": 30, "VOLUME_BASE": 10}
  assert not node.orelse


def test_defaults_and_curve_unchanged():
  tree = ast.parse(SOUNDD.read_text())
  top = _assigns([n for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
                  and isinstance(n.targets[0], ast.Name) and n.targets[0].id in ("AMBIENT_DB", "DB_SCALE", "VOLUME_BASE",
                                                                                 "MIN_VOLUME", "MAX_VOLUME")])
  assert top == {"AMBIENT_DB": 22, "DB_SCALE": 30, "VOLUME_BASE": 20, "MIN_VOLUME": 0.1, "MAX_VOLUME": 1.0}
  src = SOUNDD.read_text()
  assert "math.pow(VOLUME_BASE, (np.clip(volume, MIN_VOLUME, MAX_VOLUME) - 1))" in src


def test_tici_curve_matches_stock_comma3_formula():
  # stock comma 3 (release-tici 0.10.0 soundd.py): AMBIENT_DB 30, DB_SCALE 30, math.pow(10, clip(v) - 1)
  import math

  tici = _assigns(_device_if().body)
  scale = [ast.literal_eval(n.value) for n in ast.parse(SOUNDD.read_text()).body if isinstance(n, ast.Assign)
           and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "DB_SCALE"][0]

  def ours(db):
    v = ((db - tici["AMBIENT_DB"]) / scale) * (1.0 - 0.1) + 0.1
    return math.pow(tici["VOLUME_BASE"], min(max(v, 0.1), 1.0) - 1)

  def stock(db):
    v = ((db - 30) / 30) * (1.0 - 0.1) + 0.1
    return math.pow(10, min(max(v, 0.1), 1.0) - 1)

  for db in range(0, 90, 5):
    assert ours(db) == stock(db)
