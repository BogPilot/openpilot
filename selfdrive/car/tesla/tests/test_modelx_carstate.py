"""Model X seatbelt is RCM_status. Model S still reads SDM1."""
from types import SimpleNamespace

from openpilot.selfdrive.car.tesla.compat097 import CANPacker
from openpilot.selfdrive.car.tesla.compat097 import Bus
from openpilot.selfdrive.car.tesla.carstate import CarState
from openpilot.selfdrive.car.tesla.values import CAR

SDM1 = 513
RCM = 529


def _carstate(fingerprint):
  cp = SimpleNamespace(carFingerprint=fingerprint)
  state = CarState(cp)
  parsers = CarState.get_can_parsers(cp)
  return state, parsers


def _send(parser, name, values):
  packer = CANPacker("tesla_ap1_can")
  addr, dat, _bus = packer.make_can_msg(name, parser.bus, values)
  parser.update([(0, [(addr, dat, parser.bus)])])


def test_model_x_seatbelt_from_rcm_and_not_sdm1():
  state, parsers = _carstate(CAR.TESLA_AP1_MODELX)
  chassis = parsers[Bus.chassis]
  assert RCM in chassis.message_states
  assert SDM1 not in chassis.message_states
  assert "DAS_steeringControl" in parsers[Bus.cam].vl
  assert "AutopilotStatus" in parsers[Bus.cam].vl
  assert "DAS_status2" in parsers[Bus.cam].vl          # cluster frames, as on the Model S
  assert "DAS_lanes" in parsers[Bus.cam].vl

  _send(chassis, "RCM_status", {"RCM_buckleDriverStatus": 1})
  assert state.update(parsers).seatbeltUnlatched is False
  _send(chassis, "RCM_status", {"RCM_buckleDriverStatus": 0})
  assert state.update(parsers).seatbeltUnlatched is True


def test_model_s_seatbelt_still_from_sdm1():
  state, parsers = _carstate(CAR.TESLA_AP1_MODELS)
  chassis = parsers[Bus.chassis]
  assert SDM1 in chassis.message_states
  assert RCM not in chassis.message_states
  assert "AutopilotStatus" in parsers[Bus.cam].vl

  _send(chassis, "SDM1", {"SDM_bcklDrivStatus": 1})
  assert state.update(parsers).seatbeltUnlatched is False
  _send(chassis, "SDM1", {"SDM_bcklDrivStatus": 0})
  assert state.update(parsers).seatbeltUnlatched is True



def test_model_x_dashboard_from_ui_map_and_optional_fused():
  """AP1 X fills dashboardSpeedLimit from Tesla map (and Mobileye fused when present)."""
  from openpilot.selfdrive.car.tesla.speed_limit import dashboard_speed_limit_ms, ui_map_speed_limit_ms
  from openpilot.common.conversions import Conversions as CV

  state, parsers = _carstate(CAR.TESLA_AP1_MODELX)
  chassis, cam = parsers[Bus.chassis], parsers[Bus.cam]
  assert "UI_driverAssistMapData" in chassis.vl
  assert "UI_gpsVehicleSpeed" in chassis.vl
  assert "AutopilotStatus" in cam.vl

  # Enum 14 = 65 mph.
  _send(chassis, "UI_driverAssistMapData", {"UI_mapSpeedLimit": 14})
  ret = state.update(parsers)
  expected = ui_map_speed_limit_ms(14, False)
  assert abs(ret.bogpilot.dashboardSpeedLimit - expected) < 1e-6
  assert expected > 0

  # Fused 45 mph should win when present and not an implausible rise above the map.
  _send(cam, "AutopilotStatus", {"DAS_fusedSpeedLimit": 45})
  ret = state.update(parsers)
  fused_ms = 45 * CV.MPH_TO_MS
  assert abs(ret.bogpilot.dashboardSpeedLimit - fused_ms) < 1e-4


def test_model_s_dashboard_still_filled():
  state, parsers = _carstate(CAR.TESLA_AP1_MODELS)
  chassis = parsers[Bus.chassis]
  _send(chassis, "UI_driverAssistMapData", {"UI_mapSpeedLimit": 14})
  ret = state.update(parsers)
  from openpilot.selfdrive.car.tesla.speed_limit import ui_map_speed_limit_ms
  assert abs(ret.bogpilot.dashboardSpeedLimit - ui_map_speed_limit_ms(14, False)) < 1e-6
