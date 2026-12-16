"""Host checks for the comma 3 first-boot training guide (no display or pyray needed)."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
ONBOARDING = ROOT / "openpilot/selfdrive/ui/layouts/onboarding.py"
TRAINING = ROOT / "openpilot/selfdrive/assets/training"
DEFAULTS = ROOT / "openpilot/common/bogpilot_params.py"


def _tree():
  return ast.parse(ONBOARDING.read_text())


def _step_images():
  names = [p.name for p in TRAINING.iterdir() if re.match(r"^step\d*\.png$", p.name)]
  return sorted(names, key=lambda n: int(re.search(r"\d+", n).group()))


def _step_rect_count():
  for node in ast.walk(_tree()):
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "STEP_RECTS" for t in node.targets):
      return len(node.value.elts)
  raise AssertionError("STEP_RECTS not found")


def test_one_hit_rect_per_training_image():
  assert len(_step_images()) == _step_rect_count()


def test_driver_monitoring_record_page_is_gone():
  assert "step9.png" not in _step_images()
  src = ONBOARDING.read_text()
  assert "DM_RECORD" not in src
  assert "Improve Driver Monitoring" not in src


def test_step_taps_never_write_record_front():
  for node in ast.walk(_tree()):
    if isinstance(node, ast.ClassDef) and node.name == "TrainingGuide":
      assert "RecordFront" not in ast.get_source_segment(ONBOARDING.read_text(), node)
      return
  raise AssertionError("TrainingGuide not found")


def test_record_front_defaults_off_and_is_not_forced_each_boot():
  assert re.search(r'"RecordFront":\s*\("0",', DEFAULTS.read_text())
  # only the explicit RecordFrontLock opt-in may force it on at manager start
  manager = (ROOT / "openpilot/system/manager/manager.py").read_text()
  assert 'put_bool("RecordFront", False' not in manager
