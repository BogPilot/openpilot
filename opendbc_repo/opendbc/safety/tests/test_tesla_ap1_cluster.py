#!/usr/bin/env python3
"""BogPilot AP1 cluster frames (0x399, 0x389, 0x239, 0x309) and forward substitution."""
import unittest

from opendbc.car.structs import CarParams
from opendbc.safety.tests.libsafety import libsafety_py

l = libsafety_py.libsafety
SAFETY_TESLA = int(CarParams.SafetyModel.tesla)
AP1 = (8 | 1)
CLUSTER = {0x399: 750000, 0x389: 750000, 0x239: 150000, 0x309: 100000}
OTHER_DAS = (0x3a9, 0x3e9, 0x329, 0x369)


def pkt(addr, dat, bus=0):
  return libsafety_py.make_CANPacket(addr, bus, bytes(dat))


def status(state):
  dat = bytearray(8)
  dat[0] = state & 0x0F
  return dat


def das_obj(mux, t1=0, dx1=255, t2=0, dx2=255):
  """0x309 frame. Defaults are the empty "no object" slots (Dx raw 255, VxRel 15, Id 127 / 0)."""
  word = mux & 0x7
  word |= (t1 & 0x7) << 3 | (dx1 & 0xFF) << 8 | 15 << 16 | 127 << 27
  if mux != 3:
    word |= (t2 & 0x7) << 34 | (dx2 & 0xFF) << 39 | 15 << 47
  return word.to_bytes(8, "little")


def ok_frame(addr):
  """A frame each cluster address accepts while not engaged."""
  return das_obj(2, 2, 40) if addr == 0x309 else status(2)


class TestTeslaAp1Cluster(unittest.TestCase):
  TX_MSGS = [[0x488, 0], [0x45, 0], [0x45, 2], [0x2b9, 0], [0x349, 0], [0x399, 0], [0x389, 0], [0x239, 0], [0x309, 0]]
  def init(self, param):
    l.set_timer(1000)
    self.assertEqual(l.set_safety_hooks(SAFETY_TESLA, param), 0)
    l.set_controls_allowed(False)

  def tx(self, addr, dat=None):
    return l.safety_tx_hook(pkt(addr, dat if dat is not None else bytes(8)))

  def test_cluster_tx_only_with_ap1_flag(self):
    for param in (0, 1):
      self.init(param)
      for addr in CLUSTER:
        self.assertFalse(self.tx(addr, ok_frame(addr)), (param, hex(addr)))
    self.init(AP1)
    for addr in CLUSTER:
      self.assertTrue(self.tx(addr, ok_frame(addr)), hex(addr))

  def test_cluster_tx_wrong_bus_or_length_rejected(self):
    self.init(AP1)
    for addr in CLUSTER:
      self.assertFalse(l.safety_tx_hook(pkt(addr, bytes(8), bus=2)))
      self.assertFalse(l.safety_tx_hook(pkt(addr, bytes(7))))

  def test_other_das_frames_still_not_allowed(self):
    self.init(AP1)
    for addr in OTHER_DAS:
      self.assertFalse(self.tx(addr), hex(addr))

  def test_active_autopilot_state_needs_controls_allowed(self):
    self.init(AP1)
    for state in range(16):
      l.set_controls_allowed(False)
      self.assertEqual(self.tx(0x399, status(state)), state not in (3, 4, 5), state)
      l.set_controls_allowed(True)
      self.assertTrue(self.tx(0x399, status(state)), state)
    l.set_controls_allowed(False)
    self.assertTrue(self.tx(0x389, status(5)))
    self.assertTrue(self.tx(0x239, status(5)))

  def test_blocked_cluster_tx_does_not_change_controls_allowed(self):
    self.init(AP1)
    l.set_controls_allowed(True)
    self.assertTrue(self.tx(0x399, status(5)))
    self.assertTrue(l.get_controls_allowed())

  def test_stock_cluster_forwarded_without_op_tx(self):
    for param in (0, AP1):
      self.init(param)
      for addr in list(CLUSTER) + list(OTHER_DAS):
        # Without AP1, cluster addrs are not in TX list; fwd still returns dest bus
        # unless statically blocked. AP1 without recent OP TX forwards.
        self.assertEqual(l.safety_fwd_hook(2, addr), 0, (param, hex(addr)))

  def test_stock_cluster_dropped_only_while_op_recently_sent(self):
    for addr, timeout in CLUSTER.items():
      self.init(AP1)
      t = 5_000_000
      l.set_timer(t)
      self.assertTrue(self.tx(addr, ok_frame(addr)))
      self.assertEqual(l.safety_fwd_hook(2, addr), -1, hex(addr))
      l.set_timer(t + timeout - 1)
      self.assertEqual(l.safety_fwd_hook(2, addr), -1, hex(addr))
      l.set_timer(t + timeout)
      self.assertEqual(l.safety_fwd_hook(2, addr), 0, hex(addr))
      l.set_timer(t)
      self.tx(addr, ok_frame(addr))
      for other in CLUSTER:
        if other != addr:
          self.assertEqual(l.safety_fwd_hook(2, other), 0, (hex(addr), hex(other)))
      self.assertEqual(l.safety_fwd_hook(0, addr), 2)

  def test_rejected_tx_does_not_start_substitution(self):
    self.init(AP1)
    l.set_controls_allowed(False)
    self.assertFalse(self.tx(0x399, status(5)))
    self.assertEqual(l.safety_fwd_hook(2, 0x399), 0)

  def test_no_drop_without_ap1_even_after_tx_attempt(self):
    self.init(1)
    for addr in CLUSTER:
      self.assertFalse(self.tx(addr, ok_frame(addr)))
      self.assertEqual(l.safety_fwd_hook(2, addr), 0)

  def test_init_clears_substitution(self):
    self.init(AP1)
    self.tx(0x239)
    self.assertEqual(l.safety_fwd_hook(2, 0x239), -1)
    self.init(AP1)
    self.assertEqual(l.safety_fwd_hook(2, 0x239), 0)

  def test_existing_steer_forward_rule_unchanged(self):
    self.init(AP1)
    self.assertEqual(l.safety_fwd_hook(2, 0x488), 0)
    self.tx(0x399, status(2))
    self.assertEqual(l.safety_fwd_hook(2, 0x488), 0)
    self.assertEqual(l.safety_fwd_hook(2, 0x2b9), 0)

  def test_hold_clear_rule_unchanged(self):
    self.init(AP1)
    self.assertTrue(self.tx(0x349, bytes(8)))
    self.assertFalse(self.tx(0x349, bytes([2, 0, 0, 0, 0, 0, 0, 0])))
    self.assertEqual(l.safety_fwd_hook(2, 0x349), 0)


  def test_das_object_mux_values(self):
    self.init(AP1)
    for mux in range(8):
      self.assertEqual(self.tx(0x309, das_obj(mux)), mux in (0, 1, 2, 3, 5), mux)

  def test_das_object_allowed_with_or_without_controls(self):
    self.init(AP1)
    for allowed in (False, True):
      l.set_controls_allowed(allowed)
      self.assertTrue(self.tx(0x309, das_obj(2, 2, 40)))
      self.assertEqual(l.get_controls_allowed(), allowed)

  def test_rejected_das_object_does_not_start_substitution(self):
    self.init(AP1)
    self.assertFalse(self.tx(0x309, das_obj(4)))  # mux 4 road sign, no gear frame seen: not Park
    self.assertFalse(self.tx(0x309, das_obj(6)))
    self.assertFalse(self.tx(0x309, das_obj(0, 4, 40)))
    self.assertEqual(l.safety_fwd_hook(2, 0x309), 0)

  def test_das_object_types(self):
    # only 1 truck, 2 car, 3 motorcycle, 5 pedestrian; 4 (bicycle) and 6 draw a car, never sent
    self.init(AP1)
    for mux in (0, 1, 2, 3):
      for t in range(8):
        ok = t in (1, 2, 3, 5)
        self.assertEqual(self.tx(0x309, das_obj(mux, t1=t, dx1=40)), ok, (mux, t))
        if mux != 3:
          self.assertEqual(self.tx(0x309, das_obj(mux, t2=t, dx2=40)), ok, (mux, t))
          self.assertEqual(self.tx(0x309, das_obj(mux, 5, 20, t, 80)), ok, (mux, t))

  def test_das_object_type_0_only_as_empty_slot(self):
    self.init(AP1)
    for mux in (0, 1, 2):
      self.assertTrue(self.tx(0x309, das_obj(mux)))
      for dx in (0, 40, 254):
        self.assertFalse(self.tx(0x309, das_obj(mux, 0, dx)), (mux, dx))
        self.assertFalse(self.tx(0x309, das_obj(mux, 2, 40, 0, dx)), (mux, dx))
    # cut-in list has one object; its second half is not an object slot
    self.assertTrue(self.tx(0x309, das_obj(3)))
    self.assertFalse(self.tx(0x309, das_obj(3, 0, 40)))

  def test_das_object_headings_frame_allowed(self):
    self.init(AP1)
    self.assertTrue(self.tx(0x309, bytes([5, 128, 128, 128, 128, 128, 128, 128])))

GEAR = {"P": 1, "R": 2, "N": 3, "D": 4, "SNA": 7, "INVALID": 0}


def di_torque2(gear, mph=0.0):
  raw_speed = int(round((mph + 25) / 0.05))
  b = bytearray(6)
  b[1] = (GEAR[gear] & 0x7) << 4
  b[2] = raw_speed & 0xFF
  b[3] = (raw_speed >> 8) & 0x0F
  return bytes(b)


def road_sign(sign_id=255, color=0, dist=1023, active=0, source=0, arrow=0, orientation=0, tail=0):
  """0x309 mux 4 ROAD_SIGN, bit positions from the Tesla DBCs."""
  word = 4 | (color & 0x7) << 3 | (sign_id & 0xFF) << 6 | (dist & 0x3FF) << 14 | (active & 1) << 24
  word |= (source & 0x3) << 25 | (arrow & 0x7) << 27 | (orientation & 0x3) << 30 | tail << 32
  return word.to_bytes(8, "little")


class TestTeslaAp1RoadSign(unittest.TestCase):
  def init(self):
    self.assertEqual(l.set_safety_hooks(SAFETY_TESLA, AP1), 0)
    l.init_tests()
    l.set_controls_allowed(False)
    self.t = 1_000_000
    l.set_timer(self.t)

  def tick(self, us):
    self.t += us
    l.set_timer(self.t)

  def gear(self, g="P", mph=0.0):
    l.safety_rx_hook(pkt(0x118, di_torque2(g, mph)))

  def tx(self, dat):
    return bool(l.safety_tx_hook(pkt(0x309, dat)))

  def test_mux_4_allowed_only_in_park_standing_still(self):
    self.init()
    self.assertFalse(self.tx(road_sign()))            # gear never seen
    self.gear("P")
    self.assertTrue(self.tx(road_sign()))
    for g in ("R", "N", "D", "SNA", "INVALID"):
      self.gear(g)
      self.assertFalse(self.tx(road_sign()), g)
    self.gear("P", mph=5.0)
    self.assertFalse(self.tx(road_sign()))            # Park reported but moving
    self.gear("P")
    self.assertTrue(self.tx(road_sign()))
    self.tick(150_000)                                # gear frame older than 100 ms
    self.assertFalse(self.tx(road_sign()))

  def test_mux_4_documented_values(self):
    self.init()
    self.gear("P")
    for sid in (0, 1, 255):
      self.assertTrue(self.tx(road_sign(sign_id=sid)), sid)
    for sid in (2, 3, 100, 254):
      self.assertFalse(self.tx(road_sign(sign_id=sid)), sid)
    for c in range(5):
      self.assertTrue(self.tx(road_sign(1, color=c)), c)
    for c in (5, 6, 7):
      self.assertFalse(self.tx(road_sign(1, color=c)), c)
    for src in range(3):
      self.assertTrue(self.tx(road_sign(1, source=src)), src)
    self.assertFalse(self.tx(road_sign(1, source=3)))
    for a in range(5):
      self.assertTrue(self.tx(road_sign(1, arrow=a)), a)
    for a in (5, 6, 7):
      self.assertFalse(self.tx(road_sign(1, arrow=a)), a)
    for o in range(3):
      self.assertTrue(self.tx(road_sign(1, orientation=o)), o)
    self.assertFalse(self.tx(road_sign(1, orientation=3)))
    self.assertFalse(self.tx(road_sign(tail=1)))
    self.assertFalse(self.tx(road_sign(0, tail=0x80000000)))

  def test_mux_4_every_builder_step_passes_in_park(self):
    from opendbc.car.tesla_ap1 import ic_objects as ic
    self.init()
    self.gear("P")
    for name, _, frame in ic.SIGN_TEST_STEPS:
      self.assertTrue(self.tx(frame), name)

  def test_rejected_mux_4_does_not_start_substitution(self):
    self.init()
    self.gear("D")
    self.assertFalse(self.tx(road_sign(0)))
    self.assertEqual(l.safety_fwd_hook(2, 0x309), 0)
    self.gear("P")
    self.assertTrue(self.tx(road_sign(0)))
    self.assertNotEqual(l.safety_fwd_hook(2, 0x309), 0)

  def test_other_muxes_unchanged_in_park(self):
    self.init()
    self.gear("P")
    for mux in range(8):
      if mux != 4:
        self.assertEqual(self.tx(das_obj(mux)), mux in (0, 1, 2, 3, 5), mux)


if __name__ == "__main__":
  unittest.main()
