"""No-GPS Chime Volume row on the Alert Volume Controller page (shared by comma 3X and comma 4 through row_model)."""
from openpilot.selfdrive.ui.bogpilot import phase2_sounds as ps
from openpilot.selfdrive.ui.bogpilot import alert_volumes as av


def test_row_present_with_default_auto_and_mute_allowed():
  rows = {k: (title, lo, hi) for k, title, lo, hi in ps.VOLUME_ROWS}
  assert rows["NoGpsChimeVolume"] == ("No-GPS Chime Volume", 0, ps.AUTO)
  assert av.BOGPILOT_VOLUME_DEFAULTS["NoGpsChimeVolume"] == "101"
  assert "NoGpsChimeVolume" not in av.SAFETY_FLOOR_KEYS
  assert ps.label(0) == "Muted"
