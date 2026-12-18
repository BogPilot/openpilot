"""AP1 engage cancel hold: a one or two frame cancel request from controlsd never puts the stalk cancel on the bus."""
from collections import defaultdict, deque
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.car.tesla.compat097 import structs
from openpilot.selfdrive.car.tesla.actuator_plan import build_actuator_plan
from openpilot.selfdrive.car.tesla.cancel_hold import AP1_CANCEL_HOLD_FRAMES, Ap1CancelHold
from openpilot.selfdrive.car.tesla.tests.ap1_harness import make_controller
from openpilot.selfdrive.car.tesla.values import CAR

STW_ACTN_RQ = 0x45


def _plan(frame, pcm_cancel, hands_on_fault=False):
  return build_actuator_plan(frame, False, hands_on_fault, False, False, False, 0.0, 0.0, 0.0, 10.0, 0.0,
                             acc_state=0, das_counters=deque(), pcm_cancel=pcm_cancel, chassis_das_only=True)


def _cs():
  return SimpleNamespace(
    out=SimpleNamespace(steeringAngleDeg=0.0, vEgo=3.0, vEgoRaw=3.0, gasPressed=False, standstill=False,
                        steeringTorque=0.0, steeringRateDeg=0.0, gearShifter=structs.CarState.GearShifter.drive),
    steer_warning="EAC_ERROR_IDLE", hands_on_level=0, eac_fault=False, eac_status="EAC_INHIBITED",
    acc_state=0, das_control_counters=deque(), msg_stw_actn_req=defaultdict(int), cluster_stock={},
    stock_steer_counters=[], stock_ap_active=False,
  )


def _run(controller, cancels, enabled=None):
  """One controller step per entry; returns the frames whose CAN had the stalk cancel, and how many 0x45 each."""
  sent = {}
  for i, cancel in enumerate(cancels):
    CC = structs.CarControl()
    CC.enabled = False if enabled is None else enabled[i]
    CC.cruiseControl.cancel = cancel
    frame = controller.frame
    _out, can = controller.update(CC, _cs(), 10_000_000 * (i + 1))
    n = sum(1 for msg in can if msg[0] == STW_ACTN_RQ)
    if n:
      sent[frame] = n
  return sent


def test_hold_counts_every_frame():
  hold = Ap1CancelHold()
  assert AP1_CANCEL_HOLD_FRAMES == 3
  assert [hold.update(c) for c in (True, True, False, True, True, True, True, False)] == \
         [False, False, False, False, False, True, True, False]


@pytest.mark.parametrize("fp", [CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX])
@pytest.mark.parametrize("n", [1, 2])
@pytest.mark.parametrize("phase", range(10))
def test_short_false_cancel_never_sent(fp, n, phase):
  # The first-engage race: controlsd asks for 1 or 2 frames (about 14 ms), at any frame % 10 phase.
  ctl = make_controller(long=False, fingerprint=fp)
  cancels = [False] * phase + [True] * n + [False] * 30
  assert _run(ctl, cancels) == {}


@pytest.mark.parametrize("fp", [CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX])
def test_three_frame_cancel_sent(fp):
  # Asked on frames 8, 9 and 10: frame 10 meets the hold and is a cancel frame.
  ctl = make_controller(long=False, fingerprint=fp)
  sent = _run(ctl, [False] * 8 + [True] * 3 + [False] * 20)
  assert sent == {10: 32}   # 16 counters on each of the two buses, as before


@pytest.mark.parametrize("phase", range(10))
def test_sustained_refusal_goes_out_20_to_110_ms_after_the_first_ask(phase):
  ctl = make_controller(long=False)
  start = 20 + phase
  sent = _run(ctl, [False] * start + [True] * 40)
  first = min(sent)
  assert first % 10 == 0
  assert 2 <= first - start <= 11
  assert all(f % 10 == 0 for f in sent) and len(sent) >= 3


def test_dropout_restarts_the_hold():
  ctl = make_controller(long=False)
  # 2 on, 1 off, 2 on around a cancel frame: never three in a row.
  assert _run(ctl, [False] * 7 + [True, True, False, True, True] + [False] * 20) == {}


def test_hands_on_fault_cancel_does_not_wait():
  # hands_on_fault sets the cancel inside build_actuator_plan, after the hold: the first cancel frame sends it.
  assert _plan(10, False, hands_on_fault=True).cancel
  assert _plan(0, False, hands_on_fault=True).cancel
  assert not _plan(11, False, hands_on_fault=True).cancel   # same frame % 10 cadence as before


def test_build_actuator_plan_unchanged():
  # The hold lives in CarController; build_actuator_plan keeps its old contract.
  assert _plan(20, True).cancel
  assert not _plan(21, True).cancel
  assert not _plan(20, False).cancel

