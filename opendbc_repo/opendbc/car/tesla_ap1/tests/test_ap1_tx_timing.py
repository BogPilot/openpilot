"""Tests for startup 0x2b9 safety-mode hold and 0x308 elapsed-time burst pacing."""
from collections import deque
from types import SimpleNamespace

from opendbc.car import structs
from opendbc.car.tesla_ap1 import ride_height
from opendbc.car.tesla_ap1.tests.ap1_harness import make_controller


def test_0x2b9_held_until_tesla_safety_active():
  ctl = make_controller(long=True, raw=True)
  ctl.cluster = None
  CC = structs.CarControl()
  CC.enabled = True
  CC.latActive = True
  CC.longActive = True
  CC.actuators.accel = 0.0
  CS = SimpleNamespace(
    out=SimpleNamespace(steeringAngleDeg=0.0, vEgo=15.0, gasPressed=False, standstill=False),
    steer_warning="EAC_ERROR_IDLE", hands_on_level=0, eac_fault=False, eac_status="EAC_ACTIVE",
    acc_state=4, das_control_counters=deque([0]), msg_stw_actn_req={}, cluster_stock={},
  )
  ctl.tesla_safety_active = False
  _, can_held = ctl.update(CC, CS, 10_000_000)
  assert not any(m[0] == 0x2b9 for m in can_held)
  ctl.tesla_safety_active = True
  CS.das_control_counters = deque([1])
  _, can_sent = ctl.update(CC, CS, 20_000_000)
  assert any(m[0] == 0x2b9 for m in can_sent)


def test_0x308_burst_paced_at_least_20ms_under_jitter():
  src = bytes([ride_height.IDLE_BYTE0, 0, 0, 0, 0, 0, 0, 0])
  lop = ride_height.LowerOnPark()
  lop.update(in_park=False, gear_known=True, can_tx=True, controls_active=False, v_ego=0.0,
             source=src, source_age_s=0.05, prefs=lambda: (True, ride_height.LEVEL_LOW), now_s=1.000)
  t = 1.010
  sent_ts = []
  for dt in [0.0, 0.005, 0.006, 0.005, 0.005, 0.008, 0.007, 0.006, 0.010, 0.012, 0.005, 0.015]:
    t += dt
    frame = lop.update(in_park=True, gear_known=True, can_tx=True, controls_active=False, v_ego=0.0,
                       source=src, source_age_s=0.05, prefs=lambda: (True, ride_height.LEVEL_LOW), now_s=t)
    if frame is not None:
      sent_ts.append(t)
  assert len(sent_ts) >= 3
  for a, b in zip(sent_ts, sent_ts[1:]):
    assert b - a >= ride_height.BURST_MIN_GAP_S - 1e-6
    assert b - a >= 0.015
