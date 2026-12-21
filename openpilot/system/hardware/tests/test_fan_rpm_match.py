import numpy as np

from openpilot.system.hardware.fan_rpm_match import (DETECT_HOLD_S, PANDA_MIN_DUTY, SETTLE_S, FanRpmMatch, panda_duty,
                                                     stock_rpm)

RATE = 2
DT = 1. / RATE

# high-speed clone fan, steady duty medians (open-loop duty, RPM), scaled to the newer measurements at 30 %
CLONE_DUTY = [0., 18., 22., 23., 24., 25., 26., 27., 28., 29., 30., 32., 100.]
CLONE_RPM = [0., 1979., 2741., 2950., 3043., 3245., 3371., 3518., 3681., 3921., 4093., 4434., 12000.]
CLONE_SCALE = 4300. / 4093.


def clone_plant(duty):
  return float(np.interp(duty, CLONE_DUTY, CLONE_RPM)) * CLONE_SCALE


def stock_plant(duty):
  return stock_rpm(duty) if duty > 0 else 0.


class Fan:
  """First-order fan with the panda's duty clamp; tau about 1.5 s."""
  def __init__(self, plant, tau=1.5, noise=0., seed=0):
    self.plant, self.alpha, self.noise = plant, DT / (tau + DT), noise
    self.rpm = 0.
    self.rng = np.random.default_rng(seed)

  def step(self, percent):
    self.rpm += self.alpha * (self.plant(panda_duty(percent)) - self.rpm)
    return self.rpm * (1. + self.noise * self.rng.standard_normal())


def run(m, fan, percents):
  outs, rpms = [], []
  rpm = None
  for p in percents:
    out = m.update(p, rpm)
    rpm = fan.step(out)
    outs.append(out)
    rpms.append(rpm)
  return outs, rpms


def mixed_profile():
  # boot at the onroad floor, ramps, offroad zeros, low offroad percents, overheat 100
  seq = [30] * 1200 + list(range(30, 101)) * 4 + [100] * 200 + list(range(100, 29, -1)) * 4
  seq += [0] * 100 + list(range(0, 31)) * 6 + [30] * 600 + [5] * 120 + [19] * 120 + [45] * 300
  return seq


class TestFanRpmMatch:
  def test_disabled_is_identity(self):
    m = FanRpmMatch(RATE, enabled=False)
    seq = mixed_profile()
    outs, _ = run(m, Fan(clone_plant), seq)
    assert outs == seq and not m.detected

  def test_stock_fan_bit_identical(self):
    for noise in (0., 0.02, 0.05):
      m = FanRpmMatch(RATE, enabled=True)
      seq = mixed_profile()
      outs, _ = run(m, Fan(stock_plant, noise=noise, seed=3), seq)
      assert outs == seq
      assert not m.detected

  def test_somewhat_faster_stock_fan_not_detected(self):
    m = FanRpmMatch(RATE, enabled=True)
    seq = mixed_profile()
    outs, _ = run(m, Fan(lambda d: 1.3 * stock_plant(d), noise=0.03, seed=1), seq)
    assert outs == seq and not m.detected

  def test_clone_detected_and_matches_stock_at_floor(self):
    m = FanRpmMatch(RATE, enabled=True)
    outs, rpms = run(m, Fan(clone_plant), [30] * int(180 * RATE))
    assert m.detected
    first = outs.index(next(o for o in outs if o != 30))
    assert first * DT <= SETTLE_S + DETECT_HOLD_S + 2.
    tail = rpms[-int(60 * RATE):]
    assert abs(np.mean(tail) - stock_rpm(30)) < 200.
    assert min(outs) >= PANDA_MIN_DUTY

  def test_clone_tracks_stock_at_higher_percents(self):
    m = FanRpmMatch(RATE, enabled=True)
    run(m, Fan(clone_plant), [30] * int(120 * RATE))
    fan = Fan(clone_plant)
    for p in (40, 50, 60):
      _, rpms = run(m, fan, [p] * int(120 * RATE))
      assert abs(np.mean(rpms[-40:]) - stock_rpm(p)) < 250., p

  def test_clone_never_above_request_or_below_panda_min(self):
    m = FanRpmMatch(RATE, enabled=True)
    seq = mixed_profile()
    outs, _ = run(m, Fan(clone_plant, noise=0.02, seed=2), seq)
    assert m.detected
    for p, o in zip(seq, outs, strict=True):
      if p == 0:
        assert o == 0
      else:
        assert PANDA_MIN_DUTY <= panda_duty(o) <= panda_duty(p)

  def test_clone_low_percent_uses_panda_min(self):
    m = FanRpmMatch(RATE, enabled=True)
    run(m, Fan(clone_plant), [30] * int(120 * RATE))
    outs, _ = run(m, Fan(clone_plant), [25] * int(60 * RATE))
    assert outs[-1] == PANDA_MIN_DUTY  # even the panda minimum spins above the stock RPM: closest is the minimum

  def test_missing_rpm_gives_stock_output(self):
    m = FanRpmMatch(RATE, enabled=True)
    run(m, Fan(clone_plant), [30] * int(120 * RATE))
    assert m.detected
    assert m.update(30, None) == 30
    assert m.trim == 0.

  def test_stalled_fan_unwinds_to_stock(self):
    m = FanRpmMatch(RATE, enabled=True)
    run(m, Fan(clone_plant), [30] * int(120 * RATE))
    outs, _ = run(m, Fan(lambda d: 0.), [30] * int(120 * RATE))
    assert outs[-1] == 30

  def test_no_detection_without_steady_duty(self):
    m = FanRpmMatch(RATE, enabled=True)
    seq = ([30] * int((SETTLE_S - 1) * RATE) + [31] * int((SETTLE_S - 1) * RATE)) * 20
    outs, _ = run(m, Fan(clone_plant), seq)
    assert outs == seq and not m.detected


def test_hardwared_forced_full_fan_is_applied_after_the_match():
  import inspect
  from openpilot.system.hardware import hardwared
  src = inspect.getsource(hardwared.hardware_thread)
  i_match = src.index("fan_rpm_match.update(")
  i_stale = src.index("if thermal_age.stale or not have_temps:")
  i_alert = src.index("if show_alert:")
  assert i_match < i_stale < i_alert
  assert 'enabled=device_type == "tizi"' in src
