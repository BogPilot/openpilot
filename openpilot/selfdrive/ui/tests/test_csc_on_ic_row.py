"""Vehicle Controls: renamed Tesla rows and the nested "CSC on IC" switch (file /data/params_bogpilot/CSCOnIC, default on)."""
from types import SimpleNamespace

import pytest

from opendbc.car.tesla_ap1 import toggles
from openpilot.selfdrive.ui.bogpilot import phase2_vehicle as pv
from openpilot.selfdrive.ui.bogpilot.toggle_help import resolve

CARS = ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_AP2_MODELS", "TESLA_AP2_MODELX")


def cp(fp, long=True):
  return SimpleNamespace(carFingerprint=fp, dashcamOnly=False, openpilotLongitudinalControl=long, alphaLongitudinalAvailable=False)


def model(car, tmp_path, offroad=True):
  return pv.VehicleSettings(SimpleNamespace(put_bool=lambda *a, **k: None), lambda: car, lambda: offroad,
                            file_dir=str(tmp_path), params_file=str(tmp_path / "unused"))


def test_renamed_tesla_rows():
  assert pv.TITLES[pv.CLUSTER] == "Tesla MCU2: Dash Cluster Integration"
  assert pv.TITLES[pv.REGEN] == "Tesla: Earlier, Gentler Regen Stops"
  assert pv.TITLES[pv.SIDE_CHECK] == "Tesla: Ignore Radar Cars to the Side (Experimental)"
  assert pv.TITLES[pv.STOPPED_GATE] == "Tesla: Brake for Stopped Cars the Radar Sees"
  assert pv.TITLES[pv.AUTO_HEIGHT] == "Tesla: Auto Height"
  assert pv.TITLES[pv.CSC_ON_IC] == "CSC on IC"
  assert pv.CSC_ON_IC == "CSCOnIC"
  # param keys unchanged
  assert (pv.CLUSTER, pv.REGEN, pv.SIDE_CHECK, pv.STOPPED_GATE, pv.AUTO_HEIGHT) == (
    "EnableICIntegration", "RegenComfortBrake", "AP1LeadSideCheck", "AP1StoppedLeadGate", "AutoHeight")
  for key, title in ((pv.CLUSTER, "Tesla MCU2: Dash Cluster Integration"), (pv.CSC_ON_IC, "CSC on IC"),
                     (pv.REGEN, "Tesla: Earlier, Gentler Regen Stops"),
                     (pv.SIDE_CHECK, "Tesla: Ignore Radar Cars to the Side (Experimental)"),
                     (pv.STOPPED_GATE, "Tesla: Brake for Stopped Cars the Radar Sees"), (pv.AUTO_HEIGHT, "Tesla: Auto Height")):
    entry = resolve(key)
    assert entry is not None and entry.title == title, key
  assert "MCU2" in pv.DESCRIPTIONS[pv.CLUSTER] and "Gen3" in pv.DESCRIPTIONS[pv.CLUSTER]


def test_help_notes_name_the_cars_the_rows_appear_on():
  for key in (pv.REGEN, pv.SIDE_CHECK, pv.STOPPED_GATE, pv.AUTO_HEIGHT, pv.CLUSTER):
    text = " ".join(str(v) for v in vars(resolve(key)).values())
    assert "AP2" in text, key


def test_csc_on_ic_defaults_on(tmp_path):
  assert toggles.csc_on_ic(path=tmp_path / "CSCOnIC") is True
  m = model(cp("TESLA_AP1_MODELS"), tmp_path)
  assert m.read(pv.CSC_ON_IC) is True
  (tmp_path / "CSCOnIC").write_text("0")
  assert m.read(pv.CSC_ON_IC) is False
  (tmp_path / "CSCOnIC").write_text("off")
  assert m.read(pv.CSC_ON_IC) is False
  (tmp_path / "CSCOnIC").write_text("1")
  assert m.read(pv.CSC_ON_IC) is True


@pytest.mark.parametrize("fp", CARS)
def test_csc_on_ic_nested_under_cluster(fp, tmp_path):
  keys = list(pv.TITLES)
  assert keys.index(pv.CSC_ON_IC) == keys.index(pv.CLUSTER) + 1
  m = model(cp(fp), tmp_path)
  assert m.visible(pv.CLUSTER) is True
  assert m.visible(pv.CSC_ON_IC) is True            # parent on (default)
  (tmp_path / "EnableICIntegration").write_text("0")
  assert m.read(pv.CLUSTER) is False
  assert m.visible(pv.CSC_ON_IC) is False           # parent off hides the child
  (tmp_path / "EnableICIntegration").write_text("1")
  assert m.visible(pv.CSC_ON_IC) is True


def test_csc_on_ic_hidden_on_preap(tmp_path):
  m = model(cp("TESLA_PREAP_MODELS"), tmp_path)
  assert m.visible(pv.CLUSTER) is False
  assert m.visible(pv.CSC_ON_IC) is False


def test_parent_off_keeps_saved_csc_on_ic_value(tmp_path):
  m = model(cp("TESLA_AP1_MODELS"), tmp_path)
  assert m.write(pv.CSC_ON_IC, False) is True
  assert (tmp_path / "CSCOnIC").read_text() == "0"
  assert m.write(pv.CLUSTER, False) is True
  assert m.visible(pv.CSC_ON_IC) is False
  assert (tmp_path / "CSCOnIC").read_text() == "0"   # hidden, not erased
  assert m.write(pv.CSC_ON_IC, True) is False        # hidden row refuses edits
  assert (tmp_path / "CSCOnIC").read_text() == "0"
  assert m.write(pv.CLUSTER, True) is True
  assert m.visible(pv.CSC_ON_IC) is True
  assert m.read(pv.CSC_ON_IC) is False               # saved Off comes back


def test_row_is_indented_with_the_nesting_helper():
  from pathlib import Path
  src = Path(pv.__file__).read_text()
  assert "indent_under(self.rows[CLUSTER], self.rows[CSC_ON_IC])" in src


@pytest.mark.parametrize("fp", CARS)
def test_csc_on_ic_hidden_when_openpilot_longitudinal_disabled(fp, tmp_path):
  m = model(cp(fp, long=False), tmp_path)
  assert m.visible(pv.CLUSTER) is True          # Dash Cluster Integration stays visible with openpilot longitudinal off
  assert m.read(pv.CLUSTER) is True             # parent on (default)
  assert m.visible(pv.CSC_ON_IC) is False       # CSC on IC hidden while openpilot longitudinal is disabled
  on = model(cp(fp, long=True), tmp_path)
  assert on.visible(pv.CSC_ON_IC) is True
