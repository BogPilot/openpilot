#!/usr/bin/env python3
import unittest

import opendbc.safety.tests.common as common
from opendbc.car.structs import CarParams


class TestDefaultRxHookBase(common.SafetyTest):
  FWD_BUS_LOOKUP = {}

  def test_rx_hook(self):
    # default rx hook allows all msgs
    for bus in range(4):
      for addr in self.SCANNED_ADDRS:
        self.assertTrue(self._rx(common.make_msg(bus, addr, 8)), f"failed RX {addr=}")


class TestNoOutput(TestDefaultRxHookBase):
  SAFETY_MODEL = CarParams.SafetyModel.noOutput

  TX_MSGS = []


class TestSilent(TestNoOutput):
  """SILENT uses same hooks as NOOUTPUT"""
  SAFETY_MODEL = CarParams.SafetyModel.silent


class TestSafetyFramework(common.SafetyTestBase):
  SAFETY_MODEL = CarParams.SafetyModel.noOutput

  def test_unsupported_safety_mode(self):
    self.safety.set_controls_allowed(True)
    self.assertEqual(self.safety.set_safety_hooks(0xFFFF, 0), -1)
    self.assertFalse(self.safety.get_controls_allowed())
    self.assertFalse(self.safety.safety_tx_hook(common.make_msg(0, 0x123)))

  def test_all_output_is_not_in_the_mode_table(self):
    # BogPilot: SAFETY_ALLOUTPUT (17) is not registered, with or without the passthrough param, in every build
    for param in (0, 1):
      self.safety.set_controls_allowed(True)
      self.assertEqual(self.safety.set_safety_hooks(CarParams.SafetyModel.allOutput, param), -1)
      self.assertFalse(self.safety.get_controls_allowed())
      for bus in range(4):
        self.assertFalse(self.safety.safety_tx_hook(common.make_msg(bus, 0x123, 8)))


if __name__ == "__main__":
  unittest.main()
