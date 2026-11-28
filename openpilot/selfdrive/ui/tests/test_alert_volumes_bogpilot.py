"""BogPilot alert volumes — engage/disengage must not ship muted."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

# Allow running from either nested (C3X) or flat (C3) trees without install.
_HERE = Path(__file__).resolve()
for parent in _HERE.parents:
  if (parent / "selfdrive").is_dir() or (parent / "openpilot" / "selfdrive").is_dir():
    sys.path.insert(0, str(parent))
    break

try:
  from openpilot.selfdrive.ui.bogpilot.alert_volumes import (  # type: ignore
    AP1_VOLUME_PROFILE,
    BOGPILOT_VOLUME_DEFAULTS,
    is_muted_engage_disengage,
    resolve_alert_gain,
    values_equal,
    volume_fraction,
  )
except ImportError:
  from selfdrive.ui.bogpilot.alert_volumes import (  # type: ignore
    AP1_VOLUME_PROFILE,
    BOGPILOT_VOLUME_DEFAULTS,
    is_muted_engage_disengage,
    resolve_alert_gain,
    values_equal,
    volume_fraction,
  )


def test_bogpilot_defaults_audible():
  assert BOGPILOT_VOLUME_DEFAULTS["AlertVolumeControl"] == "0"
  assert BOGPILOT_VOLUME_DEFAULTS["EngageVolume"] == "101"
  assert BOGPILOT_VOLUME_DEFAULTS["DisengageVolume"] == "101"
  assert not is_muted_engage_disengage(BOGPILOT_VOLUME_DEFAULTS)


def test_ap1_profile_matches_bogpilot_not_legacy_mute():
  assert AP1_VOLUME_PROFILE == BOGPILOT_VOLUME_DEFAULTS
  assert not is_muted_engage_disengage(AP1_VOLUME_PROFILE)
  # Explicitly reject the old AP1 mute shape
  legacy_mute = {
    "AlertVolumeControl": "1",
    "EngageVolume": "0.000000",
    "DisengageVolume": "0.000000",
  }
  assert is_muted_engage_disengage(legacy_mute)
  assert AP1_VOLUME_PROFILE != legacy_mute
  assert not values_equal(AP1_VOLUME_PROFILE["EngageVolume"], 0)
  assert not values_equal(AP1_VOLUME_PROFILE["DisengageVolume"], 0)


def test_resolve_gain_controller_off_uses_ambient():
  ambient = 0.42
  assert resolve_alert_gain(alert_volume_control=False, percent=0, ambient=ambient) == ambient
  assert resolve_alert_gain(alert_volume_control=False, percent=101, ambient=ambient) == ambient


def test_resolve_gain_auto_and_fixed():
  ambient = 0.55
  assert resolve_alert_gain(alert_volume_control=True, percent=101, ambient=ambient) == ambient
  assert resolve_alert_gain(alert_volume_control=True, percent=0, ambient=ambient) == 0.0
  assert resolve_alert_gain(alert_volume_control=True, percent=50, ambient=ambient) == pytest.approx(0.5)


def test_warning_immediate_floor():
  assert volume_fraction(5, key="WarningImmediateVolume") == pytest.approx(0.25)
  assert volume_fraction(80, key="WarningImmediateVolume") == pytest.approx(0.80)


# ---- warning volume floor: prompt and warning alerts never play below the automatic (ambient) volume ----------------------
SAFETY_KEYS = ("PromptVolume", "PromptDistractedVolume", "WarningSoftVolume", "WarningImmediateVolume")
MUTABLE_KEYS = ("EngageVolume", "DisengageVolume", "RefuseVolume")


@pytest.mark.parametrize("key", SAFETY_KEYS)
def test_safety_alerts_never_quieter_than_ambient(key):
  for ambient in (0.067, 0.1, 0.25, 0.4, 0.6, 0.95, 1.0):
    for percent in (0, 5, 25, 30, 50, 80, 100):
      gain = resolve_alert_gain(alert_volume_control=True, percent=percent, ambient=ambient, key=key)
      assert gain >= ambient - 1e-12, (key, ambient, percent)
      assert gain >= 0.25 - 1e-12, (key, ambient, percent)


@pytest.mark.parametrize("key", SAFETY_KEYS)
def test_slider_above_ambient_is_respected(key):
  assert resolve_alert_gain(alert_volume_control=True, percent=80, ambient=0.3, key=key) == pytest.approx(0.8)
  assert resolve_alert_gain(alert_volume_control=True, percent=100, ambient=1.0, key=key) == pytest.approx(1.0)
  # a quiet cabin: the old 25% level floor still applies
  assert resolve_alert_gain(alert_volume_control=True, percent=0, ambient=0.07, key=key) == pytest.approx(0.25)
  # a loud cabin lifts a low slider up to the ambient volume
  assert resolve_alert_gain(alert_volume_control=True, percent=30, ambient=0.55, key=key) == pytest.approx(0.55)


@pytest.mark.parametrize("key", MUTABLE_KEYS)
def test_informational_alerts_can_still_be_quieter_or_muted(key):
  assert resolve_alert_gain(alert_volume_control=True, percent=0, ambient=0.9, key=key) == 0.0
  assert resolve_alert_gain(alert_volume_control=True, percent=20, ambient=0.9, key=key) == pytest.approx(0.2)


def test_controller_off_and_unkeyed_alerts_are_stock():
  for key in SAFETY_KEYS + MUTABLE_KEYS + (None,):
    assert resolve_alert_gain(alert_volume_control=False, percent=0, ambient=0.42, key=key) == 0.42
  # a sound with no volume key is never touched by the floor
  assert resolve_alert_gain(alert_volume_control=True, percent=50, ambient=0.9, key=None) == pytest.approx(0.5)


@pytest.mark.parametrize("key", SAFETY_KEYS)
def test_auto_follows_ambient_exactly(key):
  for ambient in (0.07, 0.5, 1.0):
    assert resolve_alert_gain(alert_volume_control=True, percent=101, ambient=ambient, key=key) == ambient


def test_bad_ambient_never_lowers_or_breaks_the_gain():
  for bad in (float("nan"), -1.0, 0.0, None, "x"):
    assert resolve_alert_gain(alert_volume_control=True, percent=0, ambient=bad, key="PromptVolume") == pytest.approx(0.25)
    assert resolve_alert_gain(alert_volume_control=True, percent=60, ambient=bad, key="WarningSoftVolume") == pytest.approx(0.6)


def test_level_limits_unchanged():
  from openpilot.selfdrive.ui.bogpilot import alert_volumes as av
  assert av.SAFETY_FLOOR_PERCENT == 25 and av.WARNING_IMMEDIATE_MIN_PERCENT == 25 and av.AUTO_VOLUME_PERCENT == 101
  assert av.SAFETY_FLOOR_KEYS == SAFETY_KEYS and av.AMBIENT_FLOOR_KEYS == SAFETY_KEYS
  assert av.volume_fraction(0, key="PromptVolume") == 0.25 and av.volume_fraction(0, key="EngageVolume") == 0.0


def test_common_and_ui_copies_and_soundd_fallback_agree():
  import ast
  root = _HERE.parents[3]   # openpilot
  common = (root / "common" / "bogpilot_alert_volumes.py").read_text()
  uicopy = (root / "selfdrive" / "ui" / "bogpilot" / "alert_volumes.py").read_text()
  assert common == uicopy
  tree = ast.parse((root / "selfdrive" / "ui" / "soundd.py").read_text())
  fallbacks = [n for h in ast.walk(tree) if isinstance(h, ast.ExceptHandler) for n in h.body
               if isinstance(n, ast.FunctionDef) and n.name == "resolve_alert_gain"]
  assert len(fallbacks) == 1, "soundd fallback resolve_alert_gain not found"
  ns: dict = {}
  exec(compile(ast.Module([fallbacks[0]], []), "soundd_fallback", "exec"), ns)
  for key in SAFETY_KEYS + MUTABLE_KEYS + (None,):
    for ambient in (0.07, 0.3, 0.9):
      for percent in (0, 20, 25, 60, 100, 101):
        for control in (True, False):
          assert ns["resolve_alert_gain"](alert_volume_control=control, percent=percent, ambient=ambient, key=key) == pytest.approx(
            resolve_alert_gain(alert_volume_control=control, percent=percent, ambient=ambient, key=key)), (key, ambient, percent, control)
