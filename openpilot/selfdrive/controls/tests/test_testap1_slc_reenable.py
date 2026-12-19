"""bogpilot-1.0-testap1: Speed Limit Controller re-enabled by default for legacy Teslas (AP1 Model S, AP1 Model X,
Pre-AP Model S) so SLC feeds posted speed-limit caps/hints into openpilot 1.0 Auto Speed.

Covers:
  (a) Fresh legacy Tesla installs get SLC ON; upgraded 1.0 devices (where SlcOptIn1 / TestAP1PlannerLayersOff1 turned
      SLC OFF) get ONE re-enable write (marker TestAP1SlcOn1); subsequent manual OFF is respected forever; non-legacy
      cars are untouched; DoToggleReset re-arms it while AP1StockReset1 suppresses it.
  (b) SLC speed limit hint feeds into openpilot 1.0 Auto Speed (v_cruise = limit + offset, slc_capping=True,
      SLC_SLOWDOWN_FLOOR_MS2 = -0.875 m/s^2, automatic_speed(CP) stays True).
  (c) AP1 stalk tap leaves SLC cleanly (latches travel speed +-1 / multiple of 5, clears slc_capping, holds through
      posted limit changes, and a stalk pull re-arms SLC).
"""
from types import SimpleNamespace as NS

import pytest

from openpilot.common import bogpilot_ap1_profile as P
from openpilot.common.bogpilot_autospeed import automatic_speed
from openpilot.common.bogpilot_onroad_toggles import onroad_toggles
from openpilot.selfdrive.controls.lib import phase3_speed_control as sc
from openpilot.selfdrive.controls.tests.test_phase3_speed_control import FakeStore, Sm, run
from openpilot.system.manager import bogpilot_startup as startup
from openpilot.system.manager.test.test_bogpilot_startup import MemoryParams

LEGACY = ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_PREAP_MODELS")
OTHER = ("TESLA_MODEL_3", "TOYOTA_RAV4", None)
MPH = sc.MPH_TO_MS


class FakeParams:
  def __init__(self, **vals):
    self.vals = {k: v for k, v in vals.items() if v is not None}
    self.puts = []
    self.blocks = []

  def get(self, key):
    return self.vals.get(key)

  def put(self, key, value, block=False):
    self.vals[key] = value
    self.puts.append(key)
    self.blocks.append(block)

  def invalidate(self):
    pass


# --- (a) Default ON, one-time upgrade re-enable, and manual OFF preservation ---

@pytest.mark.parametrize("car", LEGACY)
@pytest.mark.parametrize("stored", [None, "0", "1"])
def test_legacy_tesla_slc_enabled_once(tmp_path, car, stored):
  p = FakeParams(CarModel=car, SpeedLimitController=stored)
  written = P.apply_testap1_slc_on_once(p, bogpilot_dir=tmp_path, refresh=False)
  assert p.vals["SpeedLimitController"] == "1"
  assert P.testap1_slc_on_marker_path(tmp_path).exists()
  if stored == "1":
    assert written == [] and p.puts == []
  else:
    assert written == ["SpeedLimitController"] and p.blocks == [True]


@pytest.mark.parametrize("car", LEGACY)
def test_upgrade_from_prior_10_off_state_reenables_once_then_respects_manual_off(monkeypatch, tmp_path, car):
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  # Simulate a device already running the earlier bogpilot-1.0-testap1 build where both prior migrations turned SLC OFF.
  (tmp_path / "SlcOptIn1").write_text("1")
  (tmp_path / P.TESTAP1_LAYERS_OFF_MARKER_NAME).write_text("1\n")
  p = MemoryParams()
  p.values.update(CarModel=car, SpeedLimitController="0", CurveSpeedController="0", AccelDecelProfiles="0", StopHold="0")

  first = startup.after_defaults(p, file_root=tmp_path)
  assert not first.errors
  assert "testap1-slc-on:1" in first.events
  assert p.values["SpeedLimitController"] in ("1", True)
  assert P.testap1_slc_on_marker_path(tmp_path).exists()
  # Other intentionally-off 1.0 test toggles remain untouched.
  assert p.values["CurveSpeedController"] == "0"
  assert p.values["AccelDecelProfiles"] == "0"
  assert p.values["StopHold"] == "0"

  # Driver manually turns SLC OFF after upgrading: subsequent boots must respect it.
  p.values["SpeedLimitController"] = "0"
  for _ in range(3):
    later = startup.after_defaults(p, file_root=tmp_path)
    assert "testap1-slc-on:0" in later.events
    assert p.values["SpeedLimitController"] == "0"


@pytest.mark.parametrize("car", OTHER)
def test_non_legacy_cars_untouched(tmp_path, car):
  p = FakeParams(CarModel=car, SpeedLimitController="0")
  assert P.apply_testap1_slc_on_once(p, bogpilot_dir=tmp_path, refresh=False) == []
  assert p.vals["SpeedLimitController"] == "0"
  assert not P.testap1_slc_on_marker_path(tmp_path).exists()


def test_value_persisted_before_durable_marker(tmp_path, monkeypatch):
  order = []
  real_write = P._write_marker_durable
  p = FakeParams(CarModel="TESLA_AP1_MODELS", SpeedLimitController="0")
  real_put = p.put

  def tracked_put(key, value, block=False):
    order.append(("put", key, value, block))
    real_put(key, value, block=block)

  def tracked_marker(path, text):
    order.append(("marker", path.name))
    real_write(path, text)

  p.put = tracked_put
  monkeypatch.setattr(P, "_write_marker_durable", tracked_marker)
  assert P.apply_testap1_slc_on_once(p, bogpilot_dir=tmp_path, refresh=False) == ["SpeedLimitController"]
  assert order == [("put", "SpeedLimitController", "1", True), ("marker", P.TESTAP1_SLC_ON_MARKER_NAME)]


def test_toggle_reset_rearms_and_stock_reset_suppresses(monkeypatch, tmp_path):
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  p = FakeParams(CarModel="TESLA_AP1_MODELS", SpeedLimitController="0")
  assert P.apply_testap1_slc_on_once(p, bogpilot_dir=tmp_path, refresh=False) == ["SpeedLimitController"]
  assert P.testap1_slc_on_marker_path(tmp_path).exists()

  # "Reset BogPilot Settings to Defaults" clears the marker so legacy Teslas get SLC back ON.
  P.clear_ap1_defaults_marker(tmp_path)
  assert not P.testap1_slc_on_marker_path(tmp_path).exists()

  # "Reset to stock" (AP1StockReset1) suppresses all AP1 profile hooks so SLC stays OFF.
  (tmp_path / "AP1StockReset1").write_text("1")
  mp = MemoryParams()
  mp.values.update(CarModel="TESLA_AP1_MODELS", SpeedLimitController="0")
  res = startup.after_defaults(mp, file_root=tmp_path)
  assert res.events[-1] == "ap1:suppressed-stock-reset"
  assert mp.values["SpeedLimitController"] == "0"
  assert not P.testap1_slc_on_marker_path(tmp_path).exists()


# --- (b) SLC speed limit hint feeding into openpilot 1.0 Auto Speed ---

@pytest.mark.parametrize("model", ["TESLA_AP1_MODELS", "TESLA_AP1_MODELX"])
def test_slc_feeds_speed_limit_hint_into_auto_speed(model):
  cp = NS(carFingerprint=model, openpilotLongitudinalControl=True, radarUnavailable=False, enableBsm=True)
  assert automatic_speed(cp) is True
  t = onroad_toggles(FakeStore(SpeedLimitController="1", SLCPriority1="Dashboard"), cp)
  ctl = sc.Ap1SpeedControl(cp, toggles_fn=lambda: t, clock=lambda: 0.0, adopted=True, auto_speed=True)
  sm = Sm()

  # Engage by stalk pull in a 45 mph zone while driving 55 mph: SLC sets 45 + 5 (default band offset) = 50 mph
  # and marks slc_capping=True so the planner slows at SLC_SLOWDOWN_FLOOR_MS2 (-0.875 m/s^2) under Auto Speed.
  run(ctl, sm, 55 * MPH, 55 * MPH, limit=45 * MPH, cruise=False, rwd=True)
  run(ctl, sm, 55 * MPH, 55 * MPH, limit=45 * MPH, cruise=False)
  v_target = run(ctl, sm, 55 * MPH, 55 * MPH, limit=45 * MPH, cruise=True)
  assert v_target == pytest.approx(50 * MPH, abs=1e-3)
  assert ctl.slc_capping is True
  assert sc.SLC_SLOWDOWN_FLOOR_MS2 == pytest.approx(-0.875)


# --- (c) AP1 stalk-tap leaves SLC cleanly and pull re-arms it ---

@pytest.mark.parametrize("model", ["TESLA_AP1_MODELS", "TESLA_AP1_MODELX"])
def test_ap1_stalk_tap_leaves_slc_cleanly_and_pull_rearms(model):
  cp = NS(carFingerprint=model, openpilotLongitudinalControl=True, radarUnavailable=False, enableBsm=True)
  t = onroad_toggles(FakeStore(SpeedLimitController="1", SLCPriority1="Dashboard"), cp)
  ctl = sc.Ap1SpeedControl(cp, toggles_fn=lambda: t, clock=lambda: 0.0, adopted=True, auto_speed=True)
  sm = Sm()

  # Engage on SLC in a 45 mph zone -> 50 mph.
  run(ctl, sm, 45 * MPH, 45 * MPH, limit=45 * MPH, cruise=False, rwd=True)
  run(ctl, sm, 45 * MPH, 45 * MPH, limit=45 * MPH, cruise=False)
  assert run(ctl, sm, 45 * MPH, 45 * MPH, limit=45 * MPH, cruise=True) == pytest.approx(50 * MPH, abs=1e-3)
  assert ctl.slc_capping is True

  # Light up tap (spd=16) while traveling 52 mph -> latches 53 mph and leaves SLC cleanly.
  latched = run(ctl, sm, 45 * MPH, 52 * MPH, limit=45 * MPH, up=True, spd=16)
  run(ctl, sm, 45 * MPH, 52 * MPH, limit=45 * MPH)
  assert latched == pytest.approx(53 * MPH, abs=1e-3)
  assert ctl.slc_capping is False

  # Latched speed holds through a lower posted limit (35 mph, held past Ap1SlcLimitGuard confirmation) without SLC overriding it.
  held = run(ctl, sm, 45 * MPH, 52 * MPH, limit=35 * MPH, n=60)
  assert held == pytest.approx(53 * MPH, abs=1e-3)
  assert ctl.slc_capping is False

  # Stalk pull (rwd=True) re-arms SLC cleanly -> immediately adopts 35 + 5 = 40 mph.
  run(ctl, sm, 45 * MPH, 52 * MPH, limit=35 * MPH, rwd=True)
  rearmed = run(ctl, sm, 45 * MPH, 52 * MPH, limit=35 * MPH)
  assert rearmed == pytest.approx(40 * MPH, abs=1e-3)
  assert ctl.slc_capping is True
