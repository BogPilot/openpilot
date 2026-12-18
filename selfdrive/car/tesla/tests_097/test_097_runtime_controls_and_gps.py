"""0.9.7 runtime wiring tests: TrafficModeHold, PendingExperimental, PreapHeldBrake, car GPS, radard, ap1_planning."""
from __future__ import annotations

from pathlib import Path

from cereal import car
from openpilot.common.traffic_mode_hold import ONROAD_TRAFFIC_HOLD, TrafficModeHold
from openpilot.selfdrive.car.tesla.phase3_stalk_controls import PendingExperimental
from openpilot.selfdrive.controls.lib.ap1_planning import AP1_CRUISE_GAIN, AP1_CRUISE_J_SCALE, Ap1Planning
from openpilot.selfdrive.selfdrived.preap_brake import PreapHeldBrake, brake_disengages, panda_controls_dropped_on_purpose

ROOT = Path(__file__).resolve().parents[4]


def test_cereal_bogpilot_car_state_has_car_gps_ok_and_brand():
  cs = car.CarState.new_message()
  assert cs.bogpilot.carGpsOk is False
  cs.bogpilot.carGpsOk = True
  assert cs.bogpilot.carGpsOk is True

  cp = car.CarParams.new_message()
  cp.brand = "tesla_ap1"
  assert cp.brand == "tesla_ap1"


def test_traffic_mode_hold_1s_and_stalk_latch():
  assert ONROAD_TRAFFIC_HOLD == 1.0
  tmh = TrafficModeHold()
  assert tmh.enabled is False

  tmh.update_button(True, 0.0)
  tmh.update_button(True, 0.9)
  assert tmh.enabled is False
  tmh.update_button(True, 1.05)
  assert tmh.enabled is True
  tmh.update_button(False, 1.2)

  tmh.apply_stalk(False)
  assert tmh.enabled is False
  tmh.update_button(True, 2.0)
  tmh.update_button(True, 3.1)
  assert tmh.enabled is True
  tmh.apply_stalk(False)  # unchanged stalk command -> hold sticks
  assert tmh.enabled is True
  tmh.apply_stalk(True)   # stalk changed -> latch updates
  assert tmh.enabled is True


def test_pending_experimental_holds_against_param_rereads():
  from types import SimpleNamespace
  now = [0.0]
  holder = SimpleNamespace(experimental_mode=False)
  pe = PendingExperimental(clock=lambda: now[0])
  pe.flip_into(True, holder, "experimental_mode")
  assert holder.experimental_mode is True
  pe.resolve_into(False, holder, "experimental_mode")
  assert holder.experimental_mode is True   # stale param re-read does not stomp flip
  pe.resolve_into(True, holder, "experimental_mode")
  assert holder.experimental_mode is True


def test_preap_brake_panda_controls_dropped_on_purposeion():
  cs = car.CarState.new_message()
  cs.brakePressed = True
  cs.bogpilot.preapLatOnly = True
  cs.bogpilot.preapSteerLatch = True
  assert panda_controls_dropped_on_purpose(cs) is True
  cs_prev = car.CarState.new_message()
  assert brake_disengages(cs, cs_prev, preap_brake_held=False) is False

  cs.bogpilot.preapLatOnly = False
  assert panda_controls_dropped_on_purpose(cs) is False
  assert brake_disengages(cs, cs_prev, preap_brake_held=False) is True
  cp = car.CarParams.new_message(carFingerprint='TESLA_PREAP_MODELS')
  assert isinstance(PreapHeldBrake(cp), PreapHeldBrake)


def test_097_controlsd_frogpilot_card_planner_and_radard_wiring():
  controlsd_src = (ROOT / "selfdrive/controls/controlsd.py").read_text()
  assert "from openpilot.common.traffic_mode_hold import ONROAD_TRAFFIC_HOLD" in controlsd_src
  assert "panda_controls_dropped_on_purpose(CS)" in controlsd_src
  assert "self.experimental_pending.resolve_into(" in controlsd_src

  fcard_src = (ROOT / "frogpilot/controls/frogpilot_card.py").read_text()
  assert "self.traffic_mode_hold" in fcard_src
  assert "self.car_gps_live" in fcard_src
  assert "carState.bogpilot.carGpsOk" in fcard_src
  assert "LastCarGPSPosition" in fcard_src
  assert "is_ap1_family(self.car.CP.carFingerprint)" in fcard_src

  fplan_src = (ROOT / "frogpilot/controls/frogpilot_planner.py").read_text()
  assert 'sm["carState"].bogpilot.carGpsOk' in fplan_src
  assert "LastCarGPSPosition" in fplan_src

  radard_src = (ROOT / "selfdrive/controls/radard.py").read_text()
  assert '("TESLA_AP1_MODELS", "TESLA_AP1_MODELX")' in radard_src
  assert "RI.preap_v_ego = float(sm['carState'].vEgo)" in radard_src


def test_ap1_planning_constants_and_construction():
  assert AP1_CRUISE_GAIN == 0.30
  assert AP1_CRUISE_J_SCALE == 0.40
  cp = car.CarParams.new_message(carFingerprint="TESLA_AP1_MODELS", openpilotLongitudinalControl=True)
  planner = Ap1Planning(cp, dt=0.05)
  assert planner.active is True
  assert planner is not None
