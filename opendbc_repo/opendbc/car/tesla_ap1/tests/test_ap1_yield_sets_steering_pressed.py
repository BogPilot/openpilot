"""CarInterface.update propagates ap1DriverYield into carState.steeringPressed.

EPAS_handsOnLevel is coarse and can stay 0 during a torque/rate/angle-error override
while DriverOverrideDetector latches ap1DriverYield. Propagating ap1DriverYield into
steeringPressed keeps DM, lagd/torqued, selfdrived, latcontrol, and lane-change
opposition checks aware of every AP1/Pre-AP driver override without changing CarState's
hands_on_level >= 1 contract.
"""
from types import SimpleNamespace

import pytest

from opendbc.can.packer import CANPacker
from opendbc.car import Bus
from opendbc.car.tesla_ap1.interface import CarInterface
from opendbc.car.tesla_ap1.values import CAR


def _make_epas_packet(ci: CarInterface, hands: int, torque: float = 0.0):
  bus = ci.can_parsers[Bus.chassis].bus
  addr, dat, _ = CANPacker("tesla_ap1_can").make_can_msg(
    "EPAS_sysStatus", bus, {"EPAS_handsOnLevel": hands, "EPAS_torsionBarTorque": -torque})
  return [(0, [(addr, dat, bus)])]


@pytest.mark.parametrize("fingerprint", [CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX, CAR.TESLA_PREAP_MODELS])
def test_ap1_driver_yield_sets_steering_pressed_even_at_hands_level_zero(fingerprint):
  cp = CarInterface.get_params(fingerprint, {}, [], False, False, False)
  ci = CarInterface(cp)
  ci.CC.ap1_yield = SimpleNamespace(active=False, signal=0)
  ret_idle = ci.update(_make_epas_packet(ci, hands=0, torque=-3.5))
  assert ret_idle.bogpilot.ap1DriverYield is False
  assert ret_idle.steeringPressed is False

  ci.CC.ap1_yield = SimpleNamespace(active=True, signal=2)
  ret_yield = ci.update(_make_epas_packet(ci, hands=0, torque=-3.5))
  assert ret_yield.bogpilot.ap1DriverYield is True
  assert ret_yield.steeringPressed is True


def test_hands_level_nonzero_still_sets_steering_pressed_without_yield():
  cp = CarInterface.get_params(CAR.TESLA_AP1_MODELS, {}, [], False, False, False)
  ci = CarInterface(cp)
  ci.CC.ap1_yield = SimpleNamespace(active=False, signal=0)
  ret = ci.update(_make_epas_packet(ci, hands=1, torque=0.5))
  assert ret.bogpilot.ap1DriverYield is False
  assert ret.steeringPressed is True
