"""Sidebar cabin / outdoor air temperatures: decoding, units, and the three tap-cycled sidebar boxes.

Cabin: BODY_R1 (0x283) AirTemp_Insd, byte 5, 0.25 C/bit, 255 = SNA.
Outdoor: BODY_R1 AirTemp_Outsd, byte 7, 0.5 C/bit -40 C, 254 = INIT, 255 = SNA; when that is SNA the outdoor reading
falls back to GTW_ESP1 (0x208) GTW_ambientTemperature, byte 1, 0.5 C/bit -40 C.
"""
import math
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.common import bogpilot_toggles as bt
from opendbc.car.tesla_ap1 import air_temps as at
from openpilot.selfdrive.ui.bogpilot import sidebar_metrics as sm
from openpilot.selfdrive.ui.bogpilot.sidebar_metrics import Reading

ROOT = Path(__file__).resolve().parents[3]


def body_r1(inside=0x44, outside=0xFF, b6=0x3F):
  return bytes([0, 0, 0, 3, 0xC0, inside, b6, outside])


def gtw_esp1(ambient=0x59, length=4):
  return bytes([0x08, ambient, 0, 0x6B][:length])


def car_state(cabin=float("nan"), outdoor=float("nan")):
  return SimpleNamespace(bogpilot=SimpleNamespace(cabinAirTempC=cabin, outdoorAirTempC=outdoor))


@pytest.fixture
def files(tmp_path, monkeypatch):
  monkeypatch.setattr(bt, "BOGPILOT_DIR", tmp_path)
  return tmp_path


# --- decoding ---

@pytest.mark.parametrize("raw,celsius", [(0x28, 10.0), (0x40, 16.0), (0x44, 17.0), (0x48, 18.0), (0x00, 0.0), (0xFE, 63.5)])
def test_cabin_decodes_byte_5(raw, celsius):
  assert at.cabin_air_temp_c(body_r1(inside=raw)) == pytest.approx(celsius)


def test_cabin_sna_missing_or_short_is_nan():
  assert math.isnan(at.cabin_air_temp_c(body_r1(inside=0xFF)))
  assert math.isnan(at.cabin_air_temp_c(None))
  assert math.isnan(at.cabin_air_temp_c(b"\x00\x00\x00"))


@pytest.mark.parametrize("raw,celsius", [(0x00, -40.0), (0x50, 0.0), (0x59, 4.5), (0x80, 24.0), (0xFD, 86.5)])
def test_body_outside_decodes_byte_7(raw, celsius):
  assert at.body_outside_temp_c(body_r1(outside=raw)) == pytest.approx(celsius)


@pytest.mark.parametrize("raw", [0xFE, 0xFF])
def test_body_outside_init_and_sna_are_nan(raw):
  assert math.isnan(at.body_outside_temp_c(body_r1(outside=raw)))


def test_ambient_decodes_byte_1_on_4_and_8_byte_frames():
  assert at.ambient_temp_c(gtw_esp1(0x59)) == pytest.approx(4.5)
  assert at.ambient_temp_c(gtw_esp1(0x59) + bytes(4)) == pytest.approx(4.5)
  assert math.isnan(at.ambient_temp_c(gtw_esp1(0xFF)))
  assert math.isnan(at.ambient_temp_c(b"\x08"))
  assert math.isnan(at.ambient_temp_c(None))


def test_outdoor_prefers_body_outside_then_falls_back_to_ambient():
  assert at.outdoor_air_temp_c(body_r1(outside=0x80), gtw_esp1(0x59)) == pytest.approx(24.0)
  assert at.outdoor_air_temp_c(body_r1(outside=0xFF), gtw_esp1(0x59)) == pytest.approx(4.5)
  assert at.outdoor_air_temp_c(body_r1(outside=0xFE), gtw_esp1(0x59)) == pytest.approx(4.5)
  assert math.isnan(at.outdoor_air_temp_c(body_r1(outside=0xFF), None))
  assert math.isnan(at.outdoor_air_temp_c(None, None))


def test_tracker_reads_bus_0_only_and_fills_car_state():
  tr = at.AirTempTracker()
  packets = [(1, [(0x283, body_r1(inside=0x48), 0), (0x208, gtw_esp1(0x59), 0),
                  (0x283, body_r1(inside=0x10), 2), (0x283, body_r1(inside=0x10), 130)])]
  tr.update(packets)
  assert tr.cabin_c() == pytest.approx(18.0)
  assert tr.outdoor_c() == pytest.approx(4.5)
  cs = car_state()
  tr.fill(cs)
  assert cs.bogpilot.cabinAirTempC == pytest.approx(18.0)
  assert cs.bogpilot.outdoorAirTempC == pytest.approx(4.5)
  at.AirTempTracker().fill(cs)
  assert math.isnan(cs.bogpilot.cabinAirTempC) and math.isnan(cs.bogpilot.outdoorAirTempC)
  tr.update([(1, None)])          # malformed input never raises
  tr.fill(SimpleNamespace())


# --- display: Metric Units picks C or F, unavailable is "--" ---

def test_units_follow_metric_setting():
  cs = car_state(cabin=17.0, outdoor=4.5)
  assert sm.air_temp_reading(cs, "cabin", fresh=True, fahrenheit=False) == Reading("17.0°C", "good")
  assert sm.air_temp_reading(cs, "cabin", fresh=True, fahrenheit=True) == Reading("62.6°F", "good")
  assert sm.air_temp_reading(cs, "outdoor", fresh=True, fahrenheit=False) == Reading("4.5°C", "good")
  assert sm.air_temp_reading(cs, "outdoor", fresh=True, fahrenheit=True) == Reading("40.1°F", "good")
  cold = car_state(cabin=-3.5, outdoor=-12.0)
  assert sm.air_temp_reading(cold, "cabin", fresh=True, fahrenheit=True).value == "25.7°F"
  assert sm.air_temp_reading(cold, "outdoor", fresh=True, fahrenheit=False).value == "-12.0°C"
  assert sm.air_temp_reading(cold, "outdoor", fresh=True, fahrenheit=True).value == "10.4°F"


@pytest.mark.parametrize("celsius,metric_text,f_text", [
  (17.0, "17.0°C", "62.6°F"),
  (4.5, "4.5°C", "40.1°F"),
  (-26.5, "-26.5°C", "-15.7°F"),
  ((-15.5 - 32) * 5 / 9, "-26.4°C", "-15.5°F"),
  (40.25, "40.2°C", "104.5°F"),     # cabin resolution is 0.25 C: 40.25 C = 104.45 F -> 104.5 F
  (-40.0, "-40.0°C", "-40.0°F"),
  (87.0, "87.0°C", "188.6°F"),
  (0.0, "0.0°C", "32.0°F"),
  (-17.75, "-17.8°C", "0.1°F"),     # -17.75 C = 0.05 F
  (-17.8, "-17.8°C", "0.0°F"),      # -17.8 C = -0.04 F, shown as 0.0 not -0.0
])
def test_one_decimal_place_in_both_units(celsius, metric_text, f_text):
  for which in ("cabin", "outdoor"):
    cs = car_state(cabin=celsius, outdoor=celsius)
    assert sm.air_temp_reading(cs, which, fresh=True, fahrenheit=False).value == metric_text
    assert sm.air_temp_reading(cs, which, fresh=True, fahrenheit=True).value == f_text


def test_fahrenheit_flag_comes_from_is_metric():
  class P:
    def __init__(self, metric):
      self.metric = metric

    def get_bool(self, key):
      return self.metric if key == "IsMetric" else True
  assert sm.metric_visibility_from_params(P(True))[3] is False
  assert sm.metric_visibility_from_params(P(False))[3] is True


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 87.5, 63.75 + 30, -41.0, None, "17"])
def test_unavailable_or_bogus_values_are_dashes(value):
  for which in ("cabin", "outdoor"):
    cs = car_state(cabin=value, outdoor=value)
    assert sm.air_temp_reading(cs, which, fresh=True, fahrenheit=False) == Reading()
    assert sm.air_temp_reading(cs, which, fresh=True, fahrenheit=True) == Reading()


def test_stale_missing_or_other_car_is_dashes():
  cs = car_state(cabin=17.0, outdoor=4.5)
  assert sm.air_temp_reading(cs, "cabin", fresh=False, fahrenheit=False) == Reading()
  assert sm.air_temp_reading(None, "outdoor", fresh=True, fahrenheit=False) == Reading()
  # another brand's carState never sets the fields: schema default is NaN
  assert sm.air_temp_reading(SimpleNamespace(bogpilot=SimpleNamespace()), "cabin", fresh=True, fahrenheit=False) == Reading()
  assert sm.air_temp_reading(SimpleNamespace(), "cabin", fresh=True, fahrenheit=False) == Reading()


def test_schema_defaults_are_nan():
  from opendbc.car.structs import car
  bp = car.CarState().bogpilot
  assert math.isnan(bp.cabinAirTempC) and math.isnan(bp.outdoorAirTempC)


# --- cycle lists: outdoor then cabin at the end, existing steps unchanged ---

def walk(nxt, start, n):
  out, cur = [], start
  for _ in range(n):
    cur = nxt(cur)
    out.append(cur)
  return out


def test_upper_box_cycle_ends_with_outdoor_then_cabin():
  assert sm.upper_cycle(False) == ("status", "celsius", "power", "outdoor", "cabin")
  assert sm.upper_cycle(True) == ("status", "fahrenheit", "power", "outdoor", "cabin")
  assert walk(lambda c: sm.cycle_upper_slot(c, False), "status", 5) == ["celsius", "power", "outdoor", "cabin", "status"]
  for choice in ("outdoor", "cabin"):
    assert sm.upper_slot_choice(choice) == choice
    assert sm.upper_slot_shown(choice, True, False) == choice
    assert sm.upper_slot_shown(choice, False, True) == choice


def test_onroad_middle_box_cycle_ends_with_outdoor_then_cabin():
  assert sm.VEHICLE_CYCLE[:3] == ("vehicle", "cpu", "gpu")
  assert sm.VEHICLE_CYCLE[-2:] == sm.AIR_TEMPS
  assert walk(sm.cycle_vehicle_slot, "vehicle", 5) == ["cpu", "gpu", "outdoor", "cabin", "vehicle"]
  for choice in ("outdoor", "cabin"):
    assert sm.vehicle_slot_choice(choice) == choice
    assert sm.vehicle_slot_shown(choice, panda_seen=True) == choice
    assert sm.vehicle_slot_shown(choice, panda_seen=False) == "vehicle"   # NO PANDA still wins


def test_offroad_middle_and_lower_box_cycles_end_with_outdoor_then_cabin():
  chip = (*sm.CHIP_CYCLE, *sm.AIR_TEMPS)
  memory = (*sm.MEMORY_CYCLE, *sm.AIR_TEMPS)
  assert chip == ("cpu", "gpu", "outdoor", "cabin")
  assert memory == ("memory", "storage_left", "storage_used", "outdoor", "cabin")
  assert walk(lambda c: sm.next_in_cycle(chip, c), "cpu", 4) == ["gpu", "outdoor", "cabin", "cpu"]
  assert walk(lambda c: sm.next_in_cycle(memory, c), "memory", 5) == ["storage_left", "storage_used", "outdoor", "cabin", "memory"]
  # the older CPU/GPU and RAM/storage param cycles are untouched
  assert sm.next_chip("cpu") == "gpu" and sm.next_chip("gpu") == "cpu"


def test_saved_choices_keep_their_meaning():
  assert sm.vehicle_slot_choice("cpu") == "cpu" and sm.vehicle_slot_choice("gpu") == "gpu"
  assert sm.vehicle_slot_choice("vehicle") == "vehicle"
  for choice in ("status", "celsius", "fahrenheit", "power"):
    assert sm.upper_slot_choice(choice) == choice


def test_air_slot_files_round_trip_and_clear(files):
  for key in (sm.CHIP_SLOT_KEY, sm.MEMORY_SLOT_KEY):
    assert sm.read_air_slot(key) is None
    assert sm.write_air_slot(key, "outdoor")
    assert sm.read_air_slot(key) == "outdoor"
    assert sm.write_air_slot(key, "cabin")
    assert sm.read_air_slot(key) == "cabin"
    (files / key).write_text("garbage")
    assert sm.read_air_slot(key) is None
    assert sm.write_air_slot(key, None)
    assert not (files / key).exists()
    assert sm.write_air_slot(key, None)          # clearing twice is fine


def test_air_choices_persist_in_the_existing_slot_files(files):
  assert sm.write_upper_slot("outdoor") and sm.read_upper_slot() == "outdoor"
  assert sm.write_vehicle_slot("cabin") and sm.read_vehicle_slot() == "cabin"


def test_resets_clear_the_new_air_slot_files():
  from openpilot.system.bogpilot import toggle_reset as tr
  from openpilot.system.bogpilot import settings_backup
  for values in (tr.reset_defaults(), tr.shipping_defaults()):
    assert values["SidebarChipAirSlot"] is None and values["SidebarMemoryAirSlot"] is None
  assert {"SidebarChipAirSlot", "SidebarMemoryAirSlot"} <= settings_backup.FILE_KEYS


def test_labels_are_short_and_sidebar_wires_every_box():
  assert sm.AIR_LABELS == {"outdoor": "OUTDOOR", "cabin": "CABIN"}
  src = (ROOT / "selfdrive/ui/layouts/sidebar.py").read_text()
  for needle in ('kind == "chip"', "MEMORY_SLOT_KEY", "CHIP_SLOT_KEY", 'air[slot_upper]', '"outdoor": air["outdoor"]',
                 "memory_metric = air[self._air_memory]", "chip_metric = air[self._air_chip]"):
    assert needle in src, needle
