"""Jetlink early warp: the row timing calibration (jetlink/openpilot/ahead.py Calibration) finds the readout on a
comma 3X, whose sensor reads out in 14.7 ms, as well as on a comma four, whose sensor takes 32.1 ms.

The probes used to be spread over a fixed 3 to 36 ms, so on a comma 3X most of them landed after the frame was
already written and too few caught the readout at a row. Pure Python: a simulated sensor, no cameras."""
import numpy as np
import pytest

ahead = pytest.importorskip("jetlink.openpilot.ahead")

MS = 1_000_000
# (height, ns to row 0, ns the readout takes): the 3X narrow camera is 1928x1208, the comma four's 1344x760
COMMA_3X = (1208, 0.5 * MS, 14_697_000)
COMMA_3X_LATE_ROW0 = (1208, 1.0 * MS, 14_697_000)
COMMA_FOUR = (760, 1_010_000, 42_295 * 760)


class Sensor:
  """A buffer the ISP fills row by row: sampled row r differs from the frame before once r has landed."""

  def __init__(self, height, row0, readout, seed=0, wake_late_ns=0, glitches=None):
    self.rows = np.arange(0, height, ahead.SAMPLE_EVERY)
    self.row0, self.line = row0, readout / height
    self.rng = np.random.default_rng(seed)
    self.wake_late_ns = wake_late_ns
    self.glitches = dict(glitches or {})   # frame -> 'all' (every row reads changed) or 'none' (none does)
    self.frame = 0

  def look(self, offset):
    at_time = offset + (int(self.rng.integers(0, self.wake_late_ns)) if self.wake_late_ns else 0)
    before = np.zeros((len(self.rows), 6), np.uint8)
    at = before.copy()
    at[at_time >= self.row0 + self.line * self.rows] = 1
    glitch = self.glitches.get(self.frame)
    if glitch is not None:
      at[:] = 1 if glitch == 'all' else 0
    self.frame += 1
    return at_time, before, at


def run(spec, **kw):
  height, row0, readout = spec
  sensor = Sensor(height, row0, readout, **kw)
  cal = ahead.Calibration(height)
  probes = []
  for _ in range(ahead.CALIBRATION_FRAMES):
    offset = cal.offset()
    probes.append(offset)
    cal.add(*sensor.look(offset), sensor.rows)
  return cal, probes


@pytest.mark.parametrize("spec,least", [(COMMA_3X, 35), (COMMA_3X_LATE_ROW0, 35), (COMMA_FOUR, 40)])
def test_the_readout_is_caught_on_both_sensors(spec, least):
  height, row0, readout = spec
  cal, _ = run(spec)
  assert len(cal.points) >= least
  timing = cal.fit()
  line = readout / height
  assert abs(timing.row0 - row0) < 0.3 * MS
  assert abs(timing.line - line) < 0.02 * line


@pytest.mark.parametrize("spec", [COMMA_3X, COMMA_FOUR])
def test_a_late_wake_still_calibrates(spec):
  cal, _ = run(spec, seed=3, wake_late_ns=1 * MS)
  assert len(cal.points) >= ahead.CALIBRATION_MIN_POINTS
  cal.fit()


@pytest.mark.parametrize("dead", ['none', 'all'])
@pytest.mark.parametrize("spec", [COMMA_3X, COMMA_FOUR])
def test_a_sensor_that_never_shows_an_edge_fails_cleanly(spec, dead):
  height = spec[0]
  sensor = Sensor(height, spec[1], spec[2], glitches=dict.fromkeys(range(ahead.CALIBRATION_FRAMES), dead))
  cal = ahead.Calibration(height)
  for _ in range(ahead.CALIBRATION_FRAMES):
    cal.add(*sensor.look(cal.offset()), sensor.rows)
  assert cal.points == []
  assert cal.lo_ns < cal.hi_ns
  with pytest.raises(ValueError, match="showed the readout at a row"):
    cal.fit()


@pytest.mark.parametrize("spec,least", [(COMMA_3X, 35), (COMMA_FOUR, 40)])
@pytest.mark.parametrize("glitch", ['all', 'none'])
@pytest.mark.parametrize("frame", [0, 2, 7])
def test_one_frame_that_reads_wrong_does_not_shut_the_window(spec, least, glitch, frame):
  cal, _ = run(spec, glitches={frame: glitch})
  assert len(cal.points) >= least
  cal.fit()
  # the window still covers the readout: from before its middle to past its last sampled row
  height, row0, readout = spec
  assert cal.lo_ns < row0 + readout / 2
  assert cal.hi_ns > row0 + readout * 0.9


def test_the_window_never_closes_and_stays_inside_its_start():
  for spec in (COMMA_3X, COMMA_FOUR):
    cal, probes = run(spec)
    assert ahead.CALIBRATION_PROBE_LO_NS <= cal.lo_ns < cal.hi_ns <= ahead.CALIBRATION_PROBE_HI_NS
    assert cal.hi_ns - cal.lo_ns >= ahead.CALIBRATION_PROBE_MIN_SPAN_NS
    assert min(probes) >= ahead.CALIBRATION_PROBE_LO_NS and max(probes) <= ahead.CALIBRATION_PROBE_HI_NS


def test_the_comma_3x_window_narrows_to_its_short_readout():
  cal, _ = run(COMMA_3X)
  assert cal.hi_ns < 20 * MS
