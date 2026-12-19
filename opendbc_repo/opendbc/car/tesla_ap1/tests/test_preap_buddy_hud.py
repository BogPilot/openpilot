"""Pre-AP Tinkla Buddy display frames (preap/buddy_hud.py): packed bytes for unavailable, available and active + lead."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from opendbc.can import CANParser
from opendbc.car.tesla_ap1.preap import buddy_hud as bh


def lead(present=True, d=30.0, y=0.2, v=-1.0):
  return SimpleNamespace(present=present, dRel=d, yRel=y, vRel=v)


def radar(one=None, two=None):
  return SimpleNamespace(leadOne=one or lead(False), leadTwo=two or lead(False))


def run(b, frames=100):
  h = bh.BuddyHud()
  out = []
  for _ in range(frames):
    out += h.update(b)
  return out


def by_addr(frames):
  d = {}
  for a, dat, bus in frames:
    assert bus == 0
    d.setdefault(a, []).append(dat)
  return d


def decode(addr, dat):
  name = {0x399: "DAS_status", 0x389: "DAS_status2", 0x239: "DAS_lanes", 0x309: "DAS_object"}[addr]
  cp = CANParser(bh.BUDDY_DBC, [(name, float("nan"))], 0)
  cp.update([(0, [(addr, dat, 0)])])
  return dict(cp.vl[name])


class TestToggle(unittest.TestCase):
  def test_default_off_and_preap_only(self):
    self.assertFalse(bh.tinkla_buddy_enabled("TESLA_PREAP_MODELS", stored=""))
    self.assertTrue(bh.tinkla_buddy_enabled("TESLA_PREAP_MODELS", stored="1"))
    self.assertTrue(bh.tinkla_buddy_enabled("TESLA_PREAP_MODELS", stored=b"on\n"))
    self.assertFalse(bh.tinkla_buddy_enabled("TESLA_PREAP_MODELS", stored="0"))
    for fp in ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "", None):
      self.assertFalse(bh.tinkla_buddy_enabled(fp, stored="1"), fp)

  def test_file(self):
    import tempfile
    with tempfile.TemporaryDirectory() as d:
      p = Path(d) / "EnableTinklaBuddy"
      self.assertFalse(bh.tinkla_buddy_enabled("TESLA_PREAP_MODELS", path=p))
      bh.set_tinkla_buddy(True, path=p)
      self.assertTrue(bh.tinkla_buddy_enabled("TESLA_PREAP_MODELS", path=p))
      bh.set_tinkla_buddy(False, path=p)
      self.assertFalse(bh.tinkla_buddy_enabled("TESLA_PREAP_MODELS", path=p))


class TestDbc(unittest.TestCase):
  def test_tinkla_layout(self):
    from opendbc.can.dbc import DBC
    dbc = DBC(bh.BUDDY_DBC)
    self.assertEqual(dbc.addr_to_msg[905].sigs["DAS_accSpeedLimit"].factor, 0.2)
    s399 = dbc.addr_to_msg[921].sigs
    self.assertIn("DAS_lssState", s399)
    self.assertEqual(s399["DAS_lssState"].start_bit, 29)
    self.assertIn(777, dbc.addr_to_msg)
    self.assertIn(937, dbc.addr_to_msg)

  def test_ap1_dbc_untouched_scale(self):
    from opendbc.can.dbc import DBC
    self.assertEqual(DBC("tesla_ap1_can").addr_to_msg[905].sigs["DAS_accSpeedLimit"].factor, 0.4)


class TestStates(unittest.TestCase):
  def base(self, **kw):
    d = dict(cruise_speed_ms=25.0, set_speed_ms=25.0, speed_limit_ms=24.5872, v_ego_ms=25.0)   # 55 mph limit
    d.update(kw)
    return bh.BuddyInputs(**d)

  def test_unavailable(self):
    f = by_addr(run(self.base(enabled=False, engageable=False)))
    s = decode(0x399, f[0x399][0])
    self.assertEqual(s["DAS_autopilotState"], 1)
    self.assertEqual(decode(0x389, f[0x389][0])["DAS_csaState"], 0)
    self.assertEqual(f[0x659][0][0] & 0x0F, 1)

  def test_available(self):
    f = by_addr(run(self.base(enabled=False, engageable=True)))
    self.assertEqual(decode(0x399, f[0x399][0])["DAS_autopilotState"], 2)
    self.assertEqual(decode(0x389, f[0x389][0])["DAS_csaState"], 1)
    self.assertEqual(f[0x659][0][0], 0x02)

  def test_active_with_leads(self):
    b = self.base(enabled=True, engageable=True, long_active=True, set_speed_ms=27.0, leads=radar(lead(), lead(d=60.0, y=-1.0)))
    f = by_addr(run(b))
    s = decode(0x399, f[0x399][0])
    self.assertEqual(s["DAS_autopilotState"], 5)
    self.assertEqual(round(s["DAS_fusedSpeedLimit"]), 55)
    self.assertEqual(round(s["DAS_visionOnlySpeedLimit"]), 55)
    self.assertEqual(s["DAS_fleetSpeedState"], 2)
    s2 = decode(0x389, f[0x389][0])
    self.assertEqual(s2["DAS_csaState"], 2)
    self.assertAlmostEqual(s2["DAS_accSpeedLimit"], 27.0 * bh.MS_TO_MPH, delta=0.2)
    o = decode(0x309, f[0x309][0])
    self.assertEqual(o["DAS_objectId"], 0)
    self.assertEqual(o["DAS_leadVehType"], 2)
    self.assertEqual(o["DAS_leadVehId"], 1)
    self.assertAlmostEqual(o["DAS_leadVehDx"], 30.0, delta=0.5)
    self.assertEqual(o["DAS_leadVeh2Type"], 2)
    self.assertEqual(o["DAS_leadVeh2Id"], 2)
    self.assertAlmostEqual(o["DAS_leadVeh2Dx"], 60.0, delta=0.5)
    # radar yRel + left -> DAS Dy + right
    self.assertLess(o["DAS_leadVehDy"], 0.0)
    self.assertGreater(o["DAS_leadVeh2Dy"], 0.0)
    d659 = f[0x659][0]
    self.assertEqual(d659[0], 0x85)
    self.assertEqual(d659[1], 90)                     # cruiseState.speed 25 m/s = 90 km/h
    self.assertEqual(d659[4], round(27.0 * bh.MS_TO_KPH * bh.KPH_TO_MPH))   # set speed in mph
    self.assertEqual(d659[5] & 0x1F, 55 & 0x1F)
    self.assertEqual(d659[5] & 0x20, 0)               # pedal bit never set
    self.assertEqual((d659[6], d659[7]), (0x00, 0x40))  # angle 0, steer enable 0

  def test_checksums_and_counters(self):
    f = by_addr(run(self.base(enabled=True), frames=300))
    for addr in (0x399, 0x389):
      for dat in f[addr]:
        self.assertEqual(dat[7], bh.tesla_checksum(addr, dat))
      counters = [(dat[6] >> 4) & 0x0F for dat in f[addr]]
      self.assertEqual(counters[:4], [0, 1, 2, 3])

  def test_rates(self):
    f = by_addr(run(self.base(enabled=True), frames=100))
    self.assertEqual(len(f[0x399]), 2)
    self.assertEqual(len(f[0x389]), 2)
    for a in (0x239, 0x3A9, 0x309, 0x659):
      self.assertEqual(len(f[a]), 10, hex(a))
    for a in (0x329, 0x369, 0x349):
      self.assertEqual(len(f[a]), 1, hex(a))
      self.assertEqual(f[a][0], bytes(8))
    self.assertEqual(set(f), set(bh.BUDDY_ADDRS))
    self.assertNotIn(0x2B9, f)
    self.assertNotIn(0x3E9, f)

  def test_disengage_sends_status_once(self):
    h = bh.BuddyHud()
    h.update(self.base(enabled=True))
    out = h.update(self.base(enabled=False))
    self.assertIn(0x399, [a for a, _, _ in out])

  def test_no_lead_is_empty(self):
    f = by_addr(run(self.base(enabled=True, leads=radar())))
    o = decode(0x309, f[0x309][0])
    self.assertEqual(o["DAS_leadVehType"], 0)
    self.assertEqual(o["DAS_leadVeh2Type"], 0)

  def test_lanes_usage_and_view_range(self):
    f = by_addr(run(self.base(enabled=True)))
    lanes = decode(0x239, f[0x239][0])
    self.assertGreaterEqual(lanes["DAS_virtualLaneViewRange"], 50)
    self.assertEqual(f[0x3A9][0][0], 0)

  def test_telemetry_types(self):
    # no lanes: type 7 both sides
    self.assertEqual(bh.BuddyHud.telemetry_bytes(False, False, False, False)[1] & 0x3F, 7 | (7 << 3))
    # solid lines: type 1, yellow
    d = bh.BuddyHud.telemetry_bytes(True, True, False, False)
    self.assertEqual(d[1] & 7, 1)
    # dashed (quality raw): type 3, white
    d = bh.BuddyHud.telemetry_bytes(True, True, True, True)
    self.assertEqual(d[1] & 7, 3)


if __name__ == "__main__":
  unittest.main()
