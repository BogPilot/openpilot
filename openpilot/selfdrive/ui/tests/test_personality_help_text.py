"""comma 3X and comma four Driving Personality help: BogPilot's follow distances differ per personality (Aggressive 1.25 s, Standard 1.45 s,
Relaxed 2.0 s), so the help keeps BogPilot's wording that Relaxed stays further away, not openpilot 1.0's "same distance"."""
import ast
import os

UI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fold(node):
  if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
    return _fold(node.left) + _fold(node.right)
  return ast.literal_eval(node)


def _description():
  tree = ast.parse(open(os.path.join(UI, "layouts", "settings", "toggles.py")).read())
  for node in ast.walk(tree):
    if isinstance(node, ast.Dict):
      for k, v in zip(node.keys, node.values, strict=True):
        if isinstance(k, ast.Constant) and k.value == "LongitudinalPersonality":
          return _fold(v.args[0])
  raise AssertionError("LongitudinalPersonality description not found")


def test_relaxed_follows_further_than_standard():
  text = _description()
  assert "same distance" not in text
  assert "In relaxed mode openpilot will stay further away from lead cars." in text
  assert "follow lead cars closer" in text


def test_follow_defaults_behind_the_text():
  from openpilot.selfdrive.ui.bogpilot import phase3_following as pf
  assert pf._P_FOLLOW_DEFAULT == {"Aggressive": "1.25", "Standard": "1.45", "Relaxed": "2.0"}


def test_comma_four_help_matches_ours():
  src = open(os.path.join(UI, "mici", "layouts", "settings", "driving.py")).read()
  assert "same distance" not in src
  assert "Relaxed stays further away from lead cars." in src
  assert "Aggressive follows lead cars closer" in src
