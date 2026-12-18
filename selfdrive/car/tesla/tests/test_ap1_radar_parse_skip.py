"""Radar parse skip (radar_interface.py RadarInterface._radar_bus_has_frames): card calls update() at 100 Hz and the radar
bus only carries frames in about 1 step in 3, so steps with nothing on the radar bus skip CANParser.update. These tests run the
new interface next to a reference that always runs the parser (the old path) on the same 100 Hz CAN stream and check that every
step gives the same RadarData (or None), the same errors and the same parser / Pre-AP state: healthy radar, radar unplugged
mid-drive and plugged back, partial frames, an invalid parser (missing and timed-out messages), on AP1 and the Pre-AP retrofit."""
import pytest
from openpilot.selfdrive.car.tesla.compat097 import CANPacker
from openpilot.selfdrive.car.tesla.compat097 import Bus
from openpilot.selfdrive.car.tesla.radar_interface import NUM_POINTS, RadarInterface
from openpilot.selfdrive.car.tesla.tests.test_preap_bosch_radar import _params_dir, ap1_cp, long_paths, preap_cp, store  # noqa: F401
from openpilot.selfdrive.car.tesla.values import CAR, DBC

STEP_NS = 10_000_000          # card runs at 100 Hz
RADAR_PERIOD = 7              # a radar cycle about every 70 ms (measured 7.4-12.6 Hz)
SGU_PERIOD = 10               # TeslaRadarSguInfo at 10 Hz
CHASSIS_FRAME = (0x108, b"\x00" * 8, 0)   # something on the chassis bus every step, as on the car
BUS1_CHASSIS_FRAME = (0x109, b"\x00" * 8, 1)   # AP1 bus 1 also carries chassis frames every step (logged drives)

_PACKER = CANPacker(DBC[CAR.TESLA_AP1_MODELS][Bus.radar])


class AlwaysParse(RadarInterface):
  """The path before the skip: CANParser.update on every step."""
  def _radar_bus_has_frames(self, can_strings) -> bool:
    return True


def point_frames(points=range(NUM_POINTS), trigger=True, tracked=(0, 3), dist=40.0):
  out = []
  for i in points:
    a = {"Tracked": int(i in tracked), "Meas": 1, "Index": 1, "LongDist": dist + i, "LatDist": 0.5 * i, "LongSpeed": -1.0,
         "ProbExist": 96.875}
    out.append(_PACKER.make_can_msg(f"RadarPoint{i}_A", 1, a))
    if i != NUM_POINTS - 1 or trigger:
      out.append(_PACKER.make_can_msg(f"RadarPoint{i}_B", 1, {"Index2": 1}))
  return out


def sgu(**sig):
  return _PACKER.make_can_msg("TeslaRadarSguInfo", 1, sig)


def stream(n_steps, radar_on=lambda k: True, sgu_on=lambda k: True, points=lambda k: range(NUM_POINTS),
           trigger_on=lambda k: True, sgu_sig=lambda k: {}, split=True):
  """100 Hz card input: chassis frames every step; a radar cycle every RADAR_PERIOD steps, split over two steps
  (A/B of the first half, then the rest with the trigger last) like the real bus."""
  steps = []
  for k in range(n_steps):
    t = 1_000_000_000 + k * STEP_NS
    frames = [CHASSIS_FRAME, BUS1_CHASSIS_FRAME]
    if radar_on(k):
      if k % SGU_PERIOD == 0 and sgu_on(k):
        frames.append(sgu(**sgu_sig(k)))
      phase = k % RADAR_PERIOD
      pts = list(points(k))
      if split and phase == 0:
        frames += point_frames([i for i in pts if i < NUM_POINTS // 2], trigger=False)
      elif phase == (1 if split else 0):
        frames += point_frames([i for i in pts if (i >= NUM_POINTS // 2 or not split)], trigger=trigger_on(k))
    steps.append([(t, frames)])
  return steps


def snapshot(out):
  return None if out is None else out.as_reader().as_builder().to_bytes()


def state(ri):
  rcp = ri.rcp
  return (rcp.can_invalid_cnt, ri.frames_without_radar, ri.preap_radar_valid, ri.preap_radar_spoke,
          ri._preap_grace_until, ri._preap_parser_seen_valid, ri.track_id, sorted(ri.pts), sorted(ri.updated_messages),
          {a: (list(s.timestamps), s.vals) for a, s in rcp.message_states.items()},
          {a: dict(v) for a, v in rcp.vl.items() if isinstance(a, int)})


def run_pair(cp_fn, steps, gate=True):
  new, ref = RadarInterface(cp_fn()), AlwaysParse(cp_fn())
  if not gate:
    for ri in (new, ref):
      ri.preap_gate, ri.preap_radar_valid = None, True
  outs = []
  for k, can in enumerate(steps):
    a, b = new.update(can), ref.update(can)
    assert snapshot(a) == snapshot(b), f"step {k}: RadarData differs"
    if a is not None:
      outs.append((k, a))
    if any(f[0] == 0x36E and f[2] == 1 for _, fr in can for f in fr):   # trigger step: the only place can_valid reads the clock
      assert (new.rcp._last_update_nanos, new.rcp.last_nonempty_nanos) == (ref.rcp._last_update_nanos, ref.rcp.last_nonempty_nanos), \
        f"step {k}: parser clock differs on a trigger step"
    assert state(new) == state(ref), f"step {k}: interface state differs"
  return new, outs


@pytest.fixture(params=["ap1", "preap"])
def cp_fn(request, long_paths):
  if request.param == "ap1":
    return ap1_cp
  long_paths(True)
  store(radar=True)
  return preap_cp


def test_skip_really_skips_the_parser(monkeypatch):
  ri = RadarInterface(ap1_cp())
  calls = []
  real = ri.rcp.update
  monkeypatch.setattr(ri.rcp, "update", lambda s, *a, **k: calls.append(1) or real(s, *a, **k))
  steps = stream(700)
  for can in steps:
    ri.update(can)
  radar_steps = sum(1 for can in steps if any(f[2] == 1 and f[0] in ri.rcp.addresses for _, fr in can for f in fr))
  assert len(calls) == radar_steps < len(steps) // 2
  assert ri.update([]) is None and len(calls) == radar_steps          # CAN timeout step: nothing to parse
  assert not ri._radar_bus_has_frames([(1, [CHASSIS_FRAME, BUS1_CHASSIS_FRAME, (0x2B9, b"\x00" * 8, 2)])])
  assert not ri._radar_bus_has_frames([(1, [(0x310, b"\x00" * 8, 0)])])   # a radar id on another bus is not radar
  assert ri._radar_bus_has_frames((1, [(0x301, b"\x00" * 8, 1)]))         # single packet form, as CANParser.update takes


def test_healthy_radar_identical(cp_fn):
  run_pair(cp_fn, stream(2000))                      # Pre-AP: radar-valid gate on (no gateway echo here, so no points out)
  _, outs = run_pair(cp_fn, stream(2000), gate=False)
  assert outs and any(len(o.points) for _, o in outs)


def test_unsplit_cycles_identical(cp_fn):
  run_pair(cp_fn, stream(1500, split=False))


def test_radar_unplugged_mid_drive_and_back(cp_fn):
  # radar bus goes silent at 8 s for 3 s (unplugged / power loss), then comes back
  steps = stream(1600, radar_on=lambda k: not (800 <= k < 1100))
  ri, outs = run_pair(cp_fn, steps)
  before = [o for k, o in outs if k < 800]
  silent = [(k, o) for k, o in outs if 800 <= k < 1100]
  after = [o for k, o in outs if k >= 1100]
  assert before and after
  if ri.preap:
    # advisory: empty error-free RadarData every 5 steps once 0.5 s has passed, same steps as the old path (checked above)
    assert silent and all(not o.points and not any(o.errors.to_dict().values()) for _, o in silent)
  else:
    assert not silent                                    # AP1: nothing published while silent, so radard times out as before


def test_radar_unplugged_for_good(cp_fn):
  run_pair(cp_fn, stream(1500, radar_on=lambda k: k < 500))


def test_partial_frames_identical(cp_fn):
  # half the point table missing for 4 s: those messages time out and the parser goes invalid (canError)
  steps = stream(1500, points=lambda k: range(NUM_POINTS // 2, NUM_POINTS) if 300 <= k < 700 else range(NUM_POINTS))
  _, outs = run_pair(cp_fn, steps, gate=False)
  assert any(o.errors.canError for k, o in outs if 300 <= k < 760)
  assert not any(o.errors.canError for k, o in outs if k > 1000)


def test_sgu_timeout_identical(cp_fn):
  # TeslaRadarSguInfo stops while points keep coming: timeout -> canError, then recovery
  steps = stream(1500, sgu_on=lambda k: not (400 <= k < 900))
  _, outs = run_pair(cp_fn, steps, gate=False)
  assert any(o.errors.canError for k, o in outs if 400 <= k < 950)
  assert not any(o.errors.canError for k, o in outs if k > 1200)


def test_invalid_parser_trigger_only_identical(cp_fn):
  # only the trigger arrives: the rest never shows up and the parser stays invalid
  steps = stream(800, points=lambda k: [NUM_POINTS - 1])
  _, outs = run_pair(cp_fn, steps, gate=False)
  assert outs and outs[-1][1].errors.canError


def test_trigger_missing_identical(cp_fn):
  # cycles without the trigger for 2 s: nothing published on AP1, the Pre-AP silence path after 0.5 s
  run_pair(cp_fn, stream(1200, trigger_on=lambda k: not (300 <= k < 500)))


@pytest.mark.parametrize("sig", [{"RADC_HWFail": 1}, {"RADC_SGUFail": 1}, {"RADC_SensorDirty": 1}])
def test_radar_fault_identical(cp_fn, sig):
  steps = stream(1200, sgu_sig=lambda k: sig if 300 <= k < 600 else {})
  _, outs = run_pair(cp_fn, steps, gate=False)
  if cp_fn is ap1_cp:
    assert any(o.errors.radarFault for k, o in outs if 300 <= k < 620)


def test_gate_and_gaps_identical(cp_fn):
  # Pre-AP radar-valid gate on (default), with short random gaps of 1-30 steps on the radar bus
  import random
  rnd = random.Random(7)
  gaps = set()
  k = 0
  while k < 2500:
    k += rnd.randint(20, 200)
    gaps.update(range(k, k + rnd.randint(1, 30)))
  run_pair(cp_fn, stream(2500, radar_on=lambda k: k not in gaps))
