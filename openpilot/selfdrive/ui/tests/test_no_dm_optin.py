"""First-boot training no longer asks to share driver monitoring data (the "Improve Driver Monitoring" page).
BogPilot sends no telemetry, so the page is gone on every device and RecordFront (record the cabin camera)
stays No unless it was already set. RecordFront also defaults to No."""
import re
from pathlib import Path

OP = Path(__file__).resolve().parents[3]
TICI_GUIDE = OP / "selfdrive/ui/layouts/training_guide.py"
MICI_ONBOARDING = OP / "selfdrive/ui/mici/layouts/onboarding.py"


def test_tici_guide_has_no_data_sharing_page():
  src = TICI_GUIDE.read_text()
  assert "Improve Driver Monitoring" not in src
  assert "_record_front" not in src and "DM_YES_RECT" not in src
  assert 'put_bool("RecordFront", True' not in src
  # the only write sets No, and only when the value was never set
  assert re.search(r'if ui_state\.params\.get\("RecordFront"\) is None:\n\s+ui_state\.params\.put_bool\("RecordFront", False, block=True\)', src)


def test_mici_guide_has_no_data_sharing_page():
  src = MICI_ONBOARDING.read_text()
  assert "TrainingGuideRecordFront" not in src
  assert "allow data uploading" not in src and "share video data" not in src
  assert 'put_bool("RecordFront", True' not in src
  assert re.search(r'if ui_state\.params\.get\("RecordFront"\) is None:\n\s+ui_state\.params\.put_bool\("RecordFront", False, block=True\)', src)


def test_record_front_defaults_off():
  keys = (OP / "common/params_keys.h").read_text()
  m = re.search(r'\{"RecordFront", \{([^}]*)\}\}', keys)
  assert m and '"1"' not in m.group(1)
  assert '"RecordFront": ("0", 0, "0")' in (OP / "common/bogpilot_params.py").read_text()
  assert "('RecordFront', '0', 0, '0')" in (OP / "selfdrive/ui/bogpilot/bogpilot_defaults.py").read_text()
