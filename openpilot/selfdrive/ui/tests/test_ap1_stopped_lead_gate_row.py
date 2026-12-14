"""Vehicle Controls: Tesla AP1 stopped lead gate row (selfdrive/controls/lib/stopped_lead_gate.py), default on."""
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.controls.lib import stopped_lead_gate as slg
from openpilot.selfdrive.ui.bogpilot import phase2_vehicle as pv
from openpilot.selfdrive.ui.bogpilot.toggle_help import resolve

KEY = pv.STOPPED_GATE


def cp(fp, dashcam=False, long=True):
  return SimpleNamespace(carFingerprint=fp, dashcamOnly=dashcam, openpilotLongitudinalControl=long, alphaLongitudinalAvailable=False)


def model(car, tmp_path, offroad=True):
  return pv.VehicleSettings(SimpleNamespace(put_bool=lambda *a, **k: None), lambda: car, lambda: offroad,
                            file_dir=str(tmp_path), params_file=str(tmp_path / "unused"))


def test_registered_with_text_and_help():
  assert KEY == slg.STOPPED_LEAD_GATE_KEY == "AP1StoppedLeadGate" and KEY in pv.TITLES and KEY in pv.DESCRIPTIONS
  text = pv.DESCRIPTIONS[KEY].lower()
  assert "on by default" in text and "3.4 mph per second" in text and "only adds braking" in text
  assert "overhead sign" in text and "next time the car starts" in text
  assert resolve(KEY) is not None and resolve(KEY).default == "On"


@pytest.mark.parametrize("car,shown", [(cp("TESLA_AP1_MODELS"), True), (cp("TESLA_AP1_MODELS", long=False), False),
                                       (cp("TESLA_AP1_MODELX"), True), (cp("TESLA_AP1_MODELX", long=False), False),
                                       (cp("TESLA_PREAP_MODELS"), False), (cp("TESLA_AP1_MODELS", dashcam=True), False),
                                       (cp("TESLA_MODEL_3"), False), (None, False)])
def test_visibility(tmp_path, car, shown):
  assert model(car, tmp_path).visible(KEY) is shown


def test_default_on_and_write(tmp_path):
  m = model(cp("TESLA_AP1_MODELS"), tmp_path)
  assert m.read(KEY) is True
  assert m.write(KEY, False) is True and (tmp_path / KEY).read_text() == "0" and m.read(KEY) is False
  assert slg.stopped_lead_gate_enabled("TESLA_AP1_MODELS", True, path=tmp_path / KEY) is False
  assert m.write(KEY, True) is True and m.read(KEY) is True


def test_hidden_row_refuses_write(tmp_path):
  m = model(cp("TESLA_PREAP_MODELS"), tmp_path)
  assert m.write(KEY, False) is False and not (tmp_path / KEY).exists()


def test_backed_up():
  from openpilot.system.bogpilot import settings_backup
  assert KEY in settings_backup.FILE_KEYS
