"""AP2 / AP2.5 speed control: our own DAS_control counter on the powertrain bus (ap2_das_counter.py).

Synthetic stock stream built the way the AP2 Model S log looked (parked): the chassis copy 0x2B9 all zeros, the real stock frame
0x2BF on host bus 6 at 25 Hz with a counter that rolls by one. Nothing here proves behaviour on a moving car."""
from collections import deque

from opendbc.can import CANPacker
from opendbc.car import Bus, structs
from opendbc.car.can_definitions import CanData
from opendbc.car.tesla_ap1.ap2_das_counter import Ap2DasCounter, STOCK_FRESH_FRAMES, due
from opendbc.car.tesla_ap1.interface import CarInterface
from opendbc.car.tesla_ap1.tests.ap1_harness import decode
from opendbc.car.tesla_ap1.tests.test_ap2_platform import AP_PT_BUS, MOBILEYE, PT_BUS, _controller, _cs
from opendbc.car.tesla_ap1.values import AP1_CHASSIS_SIGNATURE, CANBUS, CAR, ForcedFingerprint

S2 = CAR.TESLA_AP2_MODELS
X2 = CAR.TESLA_AP2_MODELX
S1 = CAR.TESLA_AP1_MODELS
PT_PACKER = CANPacker("tesla_powertrain")


def counter_of(data):
  return (int.from_bytes(bytes(data), "little") >> 53) & 7


def test_counter_goes_up_by_one_mod_8_and_starts_after_the_stock_counter():
  c = Ap2DasCounter()
  assert [c.take(5, 0) for _ in range(6)] == [6, 7, 0, 1, 2, 3]
  c.reset()
  assert c.take(7, 3) == 0                       # stock 7 -> ours 0 (wraps)
  assert c.take(7, 3) == 1                       # the stock value no longer matters once running


def test_counter_starts_at_zero_without_a_fresh_stock_stream():
  assert Ap2DasCounter().take(None, None) == 0
  assert Ap2DasCounter().take(4, STOCK_FRESH_FRAMES + 1) == 0     # stale stream
  assert Ap2DasCounter().take(4, STOCK_FRESH_FRAMES) == 5


def test_one_frame_per_25_hz_period():
  assert [f for f in range(16) if due(f)] == [0, 4, 8, 12]


def _run(ctl, steps, stock_start=2, long_active=lambda i: True):
  """Run the controller with the stock bus 6 counter rolling at 25 Hz; returns the DAS_control frames as (step, bus, addr, counter)."""
  frames = []
  for i in range(steps):
    CS = _cs()
    CS.ap2_stock_counter = (stock_start + i // 4) % 8
    CS.ap2_stock_age = i % 4
    CS.das_control_counters = deque([0])          # the chassis copy: counter 0 every time
    CC = structs.CarControl()
    CC.enabled = CC.latActive = True
    CC.longActive = long_active(i)
    CC.actuators.accel = 0.4
    _out, can = ctl.update(CC.as_reader(), CS, 10_000_000 * (i + 1))
    for f in can:
      if f[0] in (0x2B9, 0x2BF):
        frames.append((i, f[2], f[0], counter_of(f[1]), f[1]))
  return frames


def test_ap2_controller_counter_continuity_one_frame_per_period_powertrain_only():
  for candidate in (S2, X2):
    ctl = _controller(candidate, True, [9, 521])
    frames = _run(ctl, 200)
    assert len(frames) == 50                                              # 25 Hz over 2 s
    assert {(f[1], f[2]) for f in frames} == {(CANBUS.powertrain, 0x2BF)}  # no chassis 0x2B9, nothing on bus 6
    assert all(b - a == 4 for (a, *_), (b, *_) in zip(frames, frames[1:], strict=False))  # one per period
    counters = [f[3] for f in frames]
    assert counters[0] == 3                                                # stock counter 2 + 1
    assert all((y - x) % 8 == 1 for x, y in zip(counters, counters[1:], strict=False))
    # checksum: sum of the first seven bytes plus the old chassis id bytes, as on the stock frames
    for f in frames:
      assert (sum(bytes(f[4])[:7]) + 0xB9 + 0x02) & 0xFF == bytes(f[4])[7]
    # the same decoded values as the AP1 builder would put out (accState in drive, accel limits)
    _name, v = decode(0x2BF, frames[0][4])
    assert v["DAS_accState"] in (3, 4)


def test_ap2_counter_reseeds_from_the_stock_counter_after_a_gap():
  ctl = _controller(S2, True, [9, 521])
  frames = _run(ctl, 120, long_active=lambda i: not 40 <= i < 80)          # no speed control for steps 40 to 79
  before = [f for f in frames if f[0] < 40]
  after = [f for f in frames if f[0] >= 80]
  assert before and after and not [f for f in frames if 40 <= f[0] < 80]
  assert after[0][3] == ((2 + 80 // 4) + 1) % 8                            # stock counter at step 80 plus one
  assert all((y[3] - x[3]) % 8 == 1 for x, y in zip(after, after[1:], strict=False))


def test_ap2_without_a_stock_stream_starts_at_zero():
  ctl = _controller(S2, True, [9, 521])
  CS = _cs()
  CS.ap2_stock_counter, CS.ap2_stock_age = None, None
  CC = structs.CarControl()
  CC.enabled = CC.latActive = CC.longActive = True
  CC.actuators.accel = 0.1
  out = []
  for i in range(12):
    _o, can = ctl.update(CC.as_reader(), CS, 10_000_000 * (i + 1))
    out += [counter_of(f[1]) for f in can if f[0] == 0x2BF]
  assert out == [0, 1, 2]


def test_ap1_still_follows_its_chassis_counters_on_the_chassis_bus():
  ctl = _controller(S1, True, [9])
  assert ctl.ap2_das_counter is None
  CS = _cs()
  CS.das_control_counters = deque([5, 6])
  CC = structs.CarControl()
  CC.enabled = CC.latActive = CC.longActive = True
  CC.actuators.accel = 0.2
  _o, can = ctl.update(CC.as_reader(), CS, 10_000_000)
  das = [(f[0], f[2], counter_of(f[1])) for f in can if f[0] in (0x2B9, 0x2BF)]
  assert das == [(0x2B9, CANBUS.chassis, 5), (0x2B9, CANBUS.chassis, 6)]


def _ap2_interface():
  fp = {0: dict(AP1_CHASSIS_SIGNATURE), 2: dict(MOBILEYE), CANBUS.powertrain: dict(PT_BUS), CANBUS.autopilot_powertrain: dict(AP_PT_BUS)}
  CP = CarInterface.get_params(S2, ForcedFingerprint(fp), [], False, False, False)
  return CarInterface(CP), CP


def test_carstate_reads_the_stock_state_aeb_and_counter_from_bus_6():
  CI, CP = _ap2_interface()
  assert Bus.pt in CI.can_parsers and CI.can_parsers[Bus.pt].bus == CANBUS.autopilot_powertrain
  t = 0
  for i in range(8):
    t += 10_000_000
    frames = []
    if i % 4 == 0:
      frames.append(CanData(0x2B9, bytes(8), CANBUS.autopilot_chassis))     # the chassis copy: all zeros
      d = PT_PACKER.make_can_msg("DAS_control", CANBUS.autopilot_powertrain,
                                 {"DAS_accState": 4, "DAS_aebEvent": 1, "DAS_controlCounter": 5 + i // 4})[1]
      frames.append(CanData(0x2BF, bytes(d), CANBUS.autopilot_powertrain))
    CI.update([(t, frames)])
  assert CI.CS.stock_acc_state == 4 and CI.CS.acc_state == 0              # bus 6 value; the chassis copy stays zeros
  assert CI.CS.ap2_stock_counter == 6 and CI.CS.ap2_stock_age == 3
  cs = CI.update([(t + 10_000_000, [])])
  assert cs.stockAeb is True


def test_missing_bus_6_never_changes_can_validity_or_state():
  CI, _CP = _ap2_interface()
  t = 0
  for i in range(40):
    t += 10_000_000
    CI.update([(t, [CanData(0x2B9, bytes(8), CANBUS.autopilot_chassis)] if i % 4 == 0 else [])])
  assert CI.CS.stock_acc_state == 0 and CI.CS.ap2_stock_counter is None
  assert not CI.can_parsers[Bus.pt].bus_timeout


def test_ap1_has_no_bus_6_parser():
  fp = {0: dict(AP1_CHASSIS_SIGNATURE), 2: dict(MOBILEYE)}
  CP = CarInterface.get_params(S1, fp, [], False, False, False)
  assert Bus.pt not in CarInterface(CP).can_parsers
