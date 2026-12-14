"""AP1 steering handover vs "Turn Exceeds Steering Limit" (steerSaturated).

Replay: a real AP1 Model S hand-back on an easy corner at 17-19 mph. The driver steered through a right turn, let go at
about -88 deg and the wheel self-centred; the plan wanted the next gentle left curve (52 deg, 1.6 m/s^2). The fixture is
the recorded car, EPAS and plan signals at 100 Hz (no IDs or position). The real AP1 CarController is run on them and
its output goes through the controlsd saturation gate, LatControlAngle's timer and selfdrived's alert gate. Before the
fix that chain raised the warning about 6 s in, right after the driver let go; with the handover window it does not.
Synthetic: a plan out of reach after the window (lateral-accel bound) must still warn after the unchanged timer.
"""
import csv
import os
from collections import deque
from types import SimpleNamespace

import pytest

from opendbc.car import structs
from opendbc.car.tesla_ap1.preap import params
from opendbc.car.tesla_ap1.tests.ap1_harness import make_controller
from opendbc.car.tesla_ap1.values import CAR
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.controls.lib.latcontrol_angle import LatControlAngle, angle_steer_limited_by_safety
from openpilot.selfdrive.selfdrived.selfdrived import steer_saturated_alert_allowed

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "ap1_handover_release_replay.csv")
EAC_STATUS = {0: "EAC_INHIBITED", 1: "EAC_AVAILABLE", 2: "EAC_ACTIVE", 3: "EAC_FAULT", 4: "SNA"}
EAC_ERROR = {0: "EAC_ERROR_IDLE", 1: "EAC_ERROR_MIN_SPEED", 2: "EAC_ERROR_MAX_SPEED", 3: "EAC_ERROR_HANDS_ON",
             4: "EAC_ERROR_TMP_FAULT", 5: "EAR_ERROR_MAX_STEER_DELTA", 6: "EAC_ERROR_HIGH_ANGLE_REQ",
             7: "EAC_ERROR_HIGH_ANGLE_RATE_REQ", 8: "EAC_ERROR_HIGH_ANGLE_SAFETY", 9: "EAC_ERROR_HIGH_ANGLE_RATE_SAFETY",
             10: "EAC_ERROR_HIGH_MMOT_SAFETY", 11: "EAC_ERROR_HIGH_TORSION_SAFETY", 12: "EAC_ERROR_LOW_ASSIST",
             13: "EAC_ERROR_PINION_VEL_DIFF", 14: "EAC_ERROR_EPB_INHIBIT", 15: "SNA"}


@pytest.fixture(autouse=True)
def _params_dir(tmp_path, monkeypatch):
  monkeypatch.setattr(params, "_params_dir", tmp_path)
  yield tmp_path


class Chain:
  """controlsd saturation gate -> LatControlAngle timer -> selfdrived alert gate, one 100 Hz step at a time."""

  def __init__(self, use_handover=True):
    CP = SimpleNamespace(steerLimitTimer=1.0, brand="tesla_ap1")   # AP1 interface value
    self.lac = LatControlAngle(CP, None, DT_CTRL)
    self.use_handover = use_handover
    self.limited = False           # controlsd computes it in publish(); the lateral update uses the previous step's value
    self.pressed_frames_ago = 10 ** 6

  def step(self, v_ego, pressed, request, output, handover, lat_des, lat_act):
    self.pressed_frames_ago = 0 if pressed else self.pressed_frames_ago + 1
    recent = self.pressed_frames_ago * DT_CTRL < 2.0
    CS = SimpleNamespace(vEgo=v_ego, steeringPressed=pressed)
    saturated = bool(self.lac._check_saturation(self.limited, CS, False, False))
    undershooting = abs(lat_des) / abs(1e-3 + lat_act) > 1.2
    turning = abs(lat_des) > 1.0
    alert = steer_saturated_alert_allowed(True, recent, False, undershooting, turning, saturated)
    self.limited = angle_steer_limited_by_safety(request, output, handover and self.use_handover)
    return alert


def ap1_cs(t, v, wheel, rate, torque, hands, status, error):
  out = SimpleNamespace(steeringAngleDeg=wheel, steeringTorque=torque, steeringRateDeg=rate, vEgo=v, gasPressed=False,
                        standstill=False)
  return SimpleNamespace(out=out, steer_warning=error, hands_on_level=hands, eac_fault=False, eac_status=status, acc_state=4,
                         das_control_counters=deque(), msg_stw_actn_req={}, cluster_stock={},
                         stock_steer_counters=[(t // 2) % 16], stock_ap_active=False)


def replay(use_handover):
  rows = list(csv.DictReader(open(FIXTURE)))
  ctl = make_controller(long=True, fingerprint=CAR.TESLA_AP1_MODELS)
  chain = Chain(use_handover)
  handover_prev = False
  res = []
  for i, r in enumerate(rows):
    CC = structs.CarControl()
    CC.enabled = r["enabled"] == "1"
    CC.latActive = r["lat_active"] == "1"
    CC.actuators.steeringAngleDeg = float(r["request_deg"])
    cs = ap1_cs(i, float(r["v_ego"]), float(r["wheel_deg"]), float(r["wheel_rate_dps"]), float(r["torque_nm"]),
                int(r["hands_level"]), EAC_STATUS[int(r["eac_status"])], EAC_ERROR[int(r["eac_error"])])
    out, _can = ctl.update(CC.as_reader(), cs, i * 10_000_000)
    # carState.bogpilot carries the previous CarController step's window (interface.update runs before CarController)
    alert = chain.step(float(r["v_ego"]), r["steering_pressed"] == "1", float(r["request_deg"]), out.steeringAngleDeg,
                       handover_prev, float(r["lat_accel_desired"]), float(r["lat_accel_actual"]))
    handover_prev = ctl.ap1_steer_handover.active
    res.append(dict(t=float(r["t_s"]), alert=alert, handover=handover_prev, gap=abs(float(r["request_deg"]) - out.steeringAngleDeg),
                    logged_gap=abs(float(r["request_deg"]) - float(r["logged_output_deg"]))))
  return res


def test_replay_reproduces_the_hold_and_the_old_warning():
  res = replay(use_handover=False)
  # the controller held the wheel on purpose while the driver handed back, as on the car (25-34 deg behind the plan)
  assert max(r["gap"] for r in res if 4.0 < r["t"] < 6.4) > 20.0
  assert max(r["logged_gap"] for r in res if 4.0 < r["t"] < 6.4) > 20.0
  alerts = [r["t"] for r in res if r["alert"]]
  assert alerts, "without the handover window the replay must raise Turn Exceeds Steering Limit"
  assert 5.8 < alerts[0] < 6.6     # the car raised it 6.07 s into the fixture


def test_replay_with_handover_window_has_no_warning():
  res = replay(use_handover=True)
  assert not any(r["alert"] for r in res)
  # the window covered the hand-back and ended once the wheel had caught up
  assert any(r["handover"] for r in res if 4.0 < r["t"] < 6.4)
  assert not res[-1]["handover"]


def _settled_car(v_ego=8.5):
  ctl = make_controller(long=False, fingerprint=CAR.TESLA_AP1_MODELS)
  state = SimpleNamespace(t=0, wheel=0.0, hands=0, torque=0.0, rate=0.0)

  def step(plan):
    CC = structs.CarControl()
    CC.enabled = True
    CC.latActive = True
    CC.actuators.steeringAngleDeg = plan
    out, _ = ctl.update(CC.as_reader(), ap1_cs(state.t, v_ego, state.wheel, state.rate, state.torque, state.hands,
                                                "EAC_ACTIVE", "EAC_ERROR_IDLE"), state.t * 10_000_000)
    state.t += 1
    return out.steeringAngleDeg, ctl.ap1_steer_handover.active
  return ctl, state, step


def test_real_saturation_after_the_window_still_warns():
  """Settled, no driver: a 200 deg plan at 19 mph is beyond the lateral-accel bound (129 deg), so the output stays short."""
  _ctl, state, step = _settled_car()
  for _ in range(300):
    out, _h = step(0.0)
    state.wheel = out
  chain = Chain(use_handover=True)
  prev = False
  alerts = []
  for i in range(300):
    out, h = step(200.0)
    assert h is False
    state.wheel = out
    alerts.append(chain.step(8.5, False, 200.0, out, prev, 4.0, 2.2))
    prev = h
  first = alerts.index(True)
  # the gap passes 2.5 deg on the first frames; then the unchanged 1.0 s timer
  assert 95 <= first <= 115


def test_saturation_that_starts_in_a_hand_back_warns_once_the_window_ends():
  _ctl, state, step = _settled_car()
  for _ in range(300):
    out, _h = step(0.0)
    state.wheel = out
  # override, then let go with a plan out of reach
  state.hands, state.torque = 2, 3.0
  for _ in range(40):
    step(0.0)
  state.hands, state.torque = 0, 0.0
  chain = Chain(use_handover=True)
  prev = False
  alerts, flags = [], []
  for _ in range(600):
    out, h = step(200.0)
    state.wheel = out
    alerts.append(chain.step(8.5, False, 200.0, out, prev, 4.0, 2.2))
    flags.append(h)
    prev = h
  end = flags.index(False)
  assert True in alerts
  first = alerts.index(True)
  assert not any(alerts[:end])
  assert end + 95 <= first <= end + 120
