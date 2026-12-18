"""0.9.7 Qt C++ UI wiring tests for legacy Tesla AP1 S/X and Pre-AP Model S."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def test_qt_ui_supports_ap1_models_modelx_and_preap():
  settings_cc = (ROOT / "frogpilot/ui/qt/offroad/frogpilot_settings.cc").read_text()
  assert '"TESLA_AP1_MODELS"' in settings_cc
  assert '"TESLA_AP1_MODELX"' in settings_cc
  assert '"TESLA_PREAP_MODELS"' in settings_cc


def test_qt_ui_traffic_mode_1s_hold_and_modelx_live_personality():
  buttons_cc = (ROOT / "frogpilot/ui/qt/onroad/frogpilot_buttons.cc").read_text()
  assert "press_timer.elapsed() >= 1000" in buttons_cc
  assert '"TESLA_AP1_MODELX"' in buttons_cc


def test_qt_ui_car_gps_ok_clears_no_gps_icon():
  cam_cc = (ROOT / "frogpilot/ui/qt/onroad/frogpilot_annotated_camera.cc").read_text()
  assert "getBogpilot().getCarGpsOk()" in cam_cc


def test_qt_ui_tesla_ap1_file_toggles_registered():
  vs_h = (ROOT / "frogpilot/ui/qt/offroad/vehicle_settings.h").read_text()
  vs_cc = (ROOT / "frogpilot/ui/qt/offroad/vehicle_settings.cc").read_text()
  for key in ("EnableICIntegration", "RegenComfortBrake", "RegenAwareStop", "AP1XOpenpilotLong"):
    assert f'"{key}"' in vs_h
    assert f'"{key}"' in vs_cc


def test_training_guide_keeps_improve_dm_data_sharing_removed():
  onboarding = (ROOT / "selfdrive/ui/qt/offroad/onboarding.cc").read_text()
  assert "if (currentIndex == 9) {" in onboarding and "currentIndex = 10;" in onboarding
