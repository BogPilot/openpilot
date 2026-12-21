"""The sidebar has no MODELD box: it was removed once GPU showed the real GPU load."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.common import bogpilot_toggles as bt
from openpilot.selfdrive.ui.bogpilot import sidebar_metrics as sm

ROOT = Path(__file__).resolve().parents[3]


def device():
  return SimpleNamespace(maxTempC=54.8, thermalStatus=0, cpuUsagePercent=[10, 20, 30, 40], memoryUsagePercent=41,
                         gpuUsagePercent=42, powerDrawW=5.0, freeSpacePercent=80)


@pytest.fixture
def files(tmp_path, monkeypatch):
  monkeypatch.setattr(bt, "BOGPILOT_DIR", tmp_path)
  return tmp_path


def test_no_modeld_in_any_cycle_or_choice():
  assert "modeld" not in sm.CHIP_CYCLE and "modeld" not in sm.VEHICLE_CYCLE
  assert sm.CHIP_CYCLE == ("cpu", "gpu") and sm.VEHICLE_CYCLE == ("vehicle", "cpu", "gpu", "outdoor", "cabin")
  assert "SidebarChipSlot" not in bt.FILE_CHOICES
  assert "modeld" not in bt.FILE_CHOICES["SidebarVehicleSlot"][1]
  for name in ("ModeldLoad", "modeld_load_level", "modeld_load_reading", "read_chip_file", "write_chip_file", "chip_file_value",
               "CHIP_FILE_KEY", "MODELD_BUDGET_S"):
    assert not hasattr(sm, name), name


def test_no_modeld_in_resets_or_backup():
  from openpilot.system.bogpilot import toggle_reset as tr
  from openpilot.system.bogpilot.settings_backup import FILE_KEYS
  import json
  assert "SidebarChipSlot" not in tr.FILE_CHOICE_RESET_KEYS and "SidebarChipSlot" not in FILE_KEYS
  scope = json.loads((ROOT / "system/bogpilot/tests/fixtures/reset_backup_scope.json").read_text())
  assert "SidebarChipSlot" not in scope["file_keys"]


def test_sidebar_source_has_no_modeld_entry():
  src = (ROOT / "selfdrive/ui/layouts/sidebar.py").read_text()
  for token in ("MODELD", "modeld", "modelV2", "driverStateV2"):
    assert token not in src, token


@pytest.mark.parametrize("started", [False, True])
def test_every_tap_step_never_draws_modeld(files, monkeypatch, started):
  from openpilot.selfdrive.ui.layouts import sidebar as m
  (files / "SidebarChipSlot").write_text("modeld")      # an older build's choice is ignored
  (files / "SidebarVehicleSlot").write_text("modeld")
  s = m.Sidebar.__new__(m.Sidebar)
  s._offroad_temp_status, s._cpu_status, s._ram_status = [m.MetricData(n, '--', m.Colors.GRAY) for n in ['TEMP', 'CPU', 'RAM']]
  s._temp_status, s._panda_status = [m.MetricData(n, '--', m.Colors.GRAY) for n in ['TEMP', 'VEHICLE']]
  s._panda_seen = True
  stored = {}
  s._params = SimpleNamespace(get_bool=lambda key: stored.get(key, key in {'ShowCPU', 'ShowMemoryUsage', 'NumericalTemp', 'IsMetric'}),
                              get=lambda key: stored.get(key), put_bool=lambda key, value: stored.__setitem__(key, bool(value)))
  monkeypatch.setattr(m, 'ui_state', SimpleNamespace(started=started))
  monkeypatch.setattr(m, 'data_usage_gb', lambda: (200.0, 50.0))
  s._update_hardware_metrics(device(), fresh=True)
  assert "modeld" not in s._extra_status
  labels = set()
  for _ in range(6):
    calls = []
    s._draw_metric = lambda rect, metric, y: calls.append(metric.label)
    s._draw_metrics(m.rl.Rectangle(0, 0, 300, 1080))
    labels |= set(calls)
    s._cycle("vehicle" if started else "chip")
  assert "MODELD" not in labels
  assert "GPU" in labels and "CPU" in labels
