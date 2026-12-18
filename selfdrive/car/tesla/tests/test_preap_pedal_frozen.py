"""Pre-AP Comma Pedal frozen-value detector (preap/pedal_feedback.py PEDAL_FROZEN_MS).

The pedal sends the raw ADC of both sensor channels in every GAS_SENSOR frame. A counter that keeps advancing while both channels
stay bit-identical for longer than PEDAL_FROZEN_MS makes the pedal unavailable, the same way a counter that stops does
(PEDAL_TIMEOUT_MS): PedalAuthority never enables and carState.bogpilot.preapPedalNotResponding is raised. A single quiet channel,
a short identical run, or a stopped counter is not a frozen pedal. Readings that move again clear it.
"""
from openpilot.selfdrive.car.tesla.preap.pedal_authority import PedalAuthority, PedalCommandAction
from openpilot.selfdrive.car.tesla.preap.pedal_feedback import PEDAL_FROZEN_MS, PEDAL_TIMEOUT_MS, PedalFeedback
from openpilot.selfdrive.car.tesla.tests.test_preap_carstate_controller import CLOCK, _params_dir  # noqa: F401  (autouse fixture)
from openpilot.selfdrive.car.tesla.tests.test_preap_pedal_alert import PedalRig

LSB2 = 0.1015936256   # one raw step of INTERCEPTOR_GAS2 (tesla_ap1_can.dbc GAS_SENSOR)


def _msg(idx, g1=10.0, g2=20.0, state=0):
  return {"INTERCEPTOR_GAS": g1, "INTERCEPTOR_GAS2": g2, "STATE": state, "IDX": idx % 16}


def _run(pf, ms, *, t0=0, step_ms=10, value=lambda n: (10.0, 20.0), idx0=1):
  """Feed one frame per step with an advancing counter; returns the time after the last step."""
  t = t0
  for n in range(ms // step_ms):
    g1, g2 = value(n)
    pf.update(_msg(idx0 + n, g1, g2), t)
    t += step_ms
  return t


def test_live_noise_is_never_frozen():
  pf = PedalFeedback()
  _run(pf, 60_000, value=lambda n: (10.0 + 0.05 * (n % 3), 20.0 + LSB2 * (n % 2)))
  assert pf.available and not pf.timeout and not pf.frozen


def test_both_channels_identical_trips_after_the_window_not_before():
  pf = PedalFeedback()
  t = _run(pf, PEDAL_FROZEN_MS)                    # identical for exactly the window
  assert not pf.frozen and pf.available
  _run(pf, 30, t0=t, idx0=200)
  assert pf.frozen and pf.timeout and not pf.available


def test_one_quiet_channel_is_not_frozen():
  for value in (lambda n: (10.0, 20.0 + LSB2 * (n % 2)), lambda n: (10.0 + 0.05 * (n % 2), 20.0)):
    pf = PedalFeedback()
    _run(pf, 5 * PEDAL_FROZEN_MS, value=value)
    assert not pf.frozen and pf.available


def test_frozen_clears_when_the_readings_move_again():
  pf = PedalFeedback()
  t = _run(pf, 2 * PEDAL_FROZEN_MS)
  assert pf.frozen
  pf.update(_msg(7, 11.0, 20.0), t)
  assert not pf.frozen and pf.available


def test_a_stopped_counter_is_a_timeout_not_frozen():
  pf = PedalFeedback()
  t = _run(pf, 200, value=lambda n: (10.0, 20.0 + LSB2 * (n % 2)))
  for _ in range(200):                              # same frame repeated: counter does not move
    pf.update(_msg(20), t)
    t += 10
  assert t > PEDAL_TIMEOUT_MS and pf.timeout and not pf.available and not pf.frozen


def test_every_frame_of_an_update_is_seen():
  """Two frames in one update: the older one moving is enough to reset the window."""
  pf = PedalFeedback()
  t = 0
  for n in range(300):
    frames = ((10.0, 20.0 + LSB2), (10.0, 20.0))  # the newest pair never changes, the one before it does
    pf.update(_msg(n), t, frames)
    t += 20
  assert not pf.frozen and pf.available


def test_without_frames_the_newest_frame_counts_only_when_the_counter_moves():
  pf = PedalFeedback()
  t = 0
  for n in range(150):            # 100 Hz updates, 50 Hz pedal: every other update repeats the same frame
    pf.update(_msg(n // 2, 10.0, 20.0 + LSB2 * ((n // 2) % 2)), t)
    t += 10
  assert not pf.frozen and pf.available


def test_authority_never_enables_on_a_frozen_pedal():
  pf = PedalFeedback()
  _run(pf, 2 * PEDAL_FROZEN_MS)
  assert pf.frozen
  auth = PedalAuthority()
  actions = {auth.update(True, pf) for _ in range(20)}
  assert PedalCommandAction.ENABLE not in actions and PedalCommandAction.ACQUIRE not in actions


def test_carstate_flags_a_frozen_pedal_and_recovers():
  r = PedalRig()
  r.idx = 0
  # live: the second channel moves by one raw step every frame
  frame = r.pedal_frame

  def live(advance=True, **extra):
    frame(advance=advance, INTERCEPTOR_GAS2=10.0 + LSB2 * (r.idx % 2), **extra)

  r.pedal_frame = live
  out = r.run_ms(3000)
  assert not out.bogpilot.preapPedalNotResponding and out.bogpilot.preapPedalDetected
  r.pedal_frame = lambda advance=True, **extra: frame(advance=advance, INTERCEPTOR_GAS2=10.0, **extra)   # frozen, counter still moving
  out = r.run_ms(PEDAL_FROZEN_MS - 100)
  assert not out.bogpilot.preapPedalNotResponding
  out = r.run_ms(200)
  assert out.bogpilot.preapPedalNotResponding and out.bogpilot.preapPedalDetected and not r.cs.pedal.available
  r.pedal_frame = live
  out = r.run_ms(100)
  assert not out.bogpilot.preapPedalNotResponding and r.cs.pedal.available
