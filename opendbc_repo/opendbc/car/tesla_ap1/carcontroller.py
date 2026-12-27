from collections import deque

from opendbc.can import CANPacker
from opendbc.car import Bus, structs
from opendbc.car.can_definitions import CanData
from opendbc.car.carlog import carlog
from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.interfaces import CarControllerBase
from opendbc.car.tesla_ap1.actuator_plan import (
  ap1_standby_allowed,
  AP1_ENGAGE_SOFT_START_FRAMES,
  DAS_CONTROL_CHASSIS,
  DAS_CONTROL_POWERTRAIN,
  ap1_gas_neutral,
  ap1_hold_measured_angle,
  ap1_should_send_hold_clear,
  build_actuator_plan,
  longitudinal_command_allowed,
)
from opendbc.car.tesla_ap1.ap2_das_counter import Ap2DasCounter, due as ap2_das_due
from opendbc.car.tesla_ap1.cancel_hold import Ap1CancelHold
from opendbc.car.tesla_ap1.cluster import (
  CLUSTER_BUS, ClusterController, HudInputs, lead_distance_from_model_v2, path_from_model_v2,
)
from opendbc.car.tesla_ap1.engage_ramp import Ap1EngageSteerRamp
from opendbc.car.tesla_ap1.epas_gate import EAC_BLOCKING_STATUS, ERR4_EPB_FRESH_FRAMES, EpasGate, EpasTmpFaultRecovery
from opendbc.car.tesla_ap1.ic_lanes import IcLanes
from opendbc.car.tesla_ap1.hso import AP1_HANDS_ON_LEVEL, Ap1DriverYield, ap1_lat_active, ap1_steering_pressed
from opendbc.car.tesla_ap1.override import DriverOverrideDetector, read_sensitivity_level
from opendbc.car.tesla_ap1.long_smooth import Ap1AccelSmoother, Ap1BrakeLatencyGuard, Ap1JerkLimit, ap1_brake_urgent, ap1_fcw
from opendbc.car.tesla_ap1.steer_counter import Ap1SteerCounterSync
from opendbc.car.tesla_ap1.steer_handover import Ap1SteerHandover
from opendbc.car.tesla_ap1.steer_resync import Ap1SteerResync
from opendbc.car.tesla_ap1.teslacan import TeslaCAN
from opendbc.car.tesla_ap1 import ride_height
from opendbc.car.tesla_ap1.slc_raise import cruise_set_mph
from opendbc.car.tesla_ap1.toggles import csc_on_ic, enable_ic_integration
from opendbc.car.tesla_ap1.values import DBC, CANBUS, CAR, TeslaAp1SafetyFlags, is_ap1_family, is_ap2

VisualAlert = structs.CarControl.HUDControl.VisualAlert
AudibleAlert = structs.CarControl.HUDControl.AudibleAlert
GearShifter = structs.CarState.GearShifter
IC_TOGGLE_POLL_FRAMES = 100  # EnableICIntegration re-read: once a second at the 100 Hz control rate


class CarController(CarControllerBase):
  def __init__(self, dbc_names, CP):
    super().__init__(dbc_names, CP)
    self.apply_angle_last = 0
    self.packer = CANPacker(dbc_names[Bus.chassis])
    self.pt_packer = CANPacker(DBC[CP.carFingerprint][Bus.pt])
    self.tesla_can = TeslaCAN(self.packer, self.pt_packer)
    # Auto Height (ride_height.py), Park part: AP1 Model S / X only. Pre-AP and every other car never build a 0x308.
    self.lower_on_park = ride_height.LowerOnPark() if is_ap1_family(CP.carFingerprint) else None
    # Auto Height, Drive part: same cars, one burst per shift from Park into Drive at standstill.
    self.height_on_drive = ride_height.HeightOnDrive() if is_ap1_family(CP.carFingerprint) else None
    # AP1 Model S and Model X. Dash cluster substitution (0x399 / 0x389 / 0x239); Pre-AP never sends cluster frames.
    # AP2 and AP2.5: no cluster substitution until a capture shows the AP2 computer's own cluster frames.
    self.cluster = ClusterController() if is_ap1_family(CP.carFingerprint) else None
    # IC set digit (DAS_accSpeedLimit): the Model X with stock TACC (openpilot longitudinal off) keeps the stock
    # value, since the car's own cruise owns the set speed there. The Model S keeps its existing behavior.
    self.cluster_set_overlay = not (CP.carFingerprint in (CAR.TESLA_AP1_MODELX, CAR.TESLA_AP2_MODELS, CAR.TESLA_AP2_MODELX) and not CP.openpilotLongitudinalControl)
    # modelV2 path for the cluster lanes. opendbc cannot subscribe to messaging,
    # so openpilot's card sets this to a callable returning the latest modelV2
    # (or None). Unset or failing: build_das_lanes falls back to actuator
    # curvature + 50 m, exactly like the 0.9.7 messaging-unavailable path.
    self.model_v2_provider = None
    # AP1 Model S and Model X. ICLanes (ic_lanes.py): engaged 0x239 path from the near lane
    # lines in cluster units. Default on; /data/params_bogpilot/ICLanes = 0/false/off
    # restores the shipped mapping. None after any failure (shipped mapping again).
    self.ic_lanes = IcLanes(CP.carFingerprint) if is_ap1_family(CP.carFingerprint) else None
    # EnableICIntegration lives in a file: read it on the first step and then once a second (IC_TOGGLE_POLL_FRAMES),
    # not on every 100 Hz step. Turning the cluster off from Settings takes effect within a second.
    self.ic_on = False
    self.ic_poll_left = 0
    # CSC on IC (file /data/params_bogpilot/CSCOnIC, default on), read on the same once-a-second poll. Off: the IC set digit
    # shows the display set without the CSC curve drop (card.py ic_set_no_csc_kph). Display only.
    self.csc_ic_on = True
    self.ic_set_no_csc_kph = None   # set by card.py each step: the IC set without the CSC curve drop (kph), or None
    # Model-derived cluster inputs (planned path, ICLanes fit, lead distance). modelV2 arrives at 20 Hz while this runs at
    # 100 Hz, so they are worked out once per new modelV2 message and reused until the next one. The frames carry the same
    # values as before; only the repeated numpy work between model updates is gone.
    self.ic_model = None
    self.ic_model_path = None
    self.ic_model_lead = None
    # AP1 engage soft-start: hold measured ANGLE for ~300 ms after enable.
    self.ap1_prev_enabled = False
    self.ap1_engage_frame = None
    # AP1 hands pause + resume hold (hso.Ap1DriverYield). Read by the
    # interface for the steerOverride event so the border stays grey.
    self.ap1_yield = Ap1DriverYield()
    # Independent override detector (override.py) and the angle of the last ANGLE
    # frame sent (None when the last frame was not an active command).
    self.ap1_override = DriverOverrideDetector(read_sensitivity_level())   # Override Sensitivity, read once per drive
    self.ap1_cmd_deg = None
    self.ap1_epas_gate = EpasGate()
    # Latched EAC_ERROR_TMP_FAULT: bounded measured-wheel ANGLE request while engaged (epas_gate.py).
    self.ap1_tmp_fault = EpasTmpFaultRecovery()
    self.ap1_prev_lat_session = False
    # AP1 Model S and Model X: the stalk cancel goes out only after controlsd has asked for it 3 frames in a row
    # (cancel_hold.py), so the 1 to 2 frame first-engage race cannot drop the engage. Pre-AP has its own controller.
    self.ap1_cancel_hold = Ap1CancelHold() if is_ap1_family(CP.carFingerprint) else None
    # Structural AP1 (Model S and Model X): engage blend from the measured wheel.
    self.ap1_steer_ramp = Ap1EngageSteerRamp() if is_ap1_family(CP.carFingerprint) else None
    # Structural AP1: quiet-hands wait, soft-start and engage ramp (+0.5 s), for controlsd's saturation check only.
    self.ap1_steer_handover = Ap1SteerHandover() if is_ap1_family(CP.carFingerprint) else None
    # Structural AP1: 0x488 phase and counter follow the stock DAS (steer_counter.py).
    self.ap1_steer_sync = Ap1SteerCounterSync() if is_ap1_family(CP.carFingerprint) else None
    # Structural AP1: after a card stall or a 0x488 gap (the panda forwarded the stock DAS), send nothing until the
    # stock stream is live again, then restart from the measured wheel (steer_resync.py).
    self.ap1_steer_resync = Ap1SteerResync() if is_ap1_family(CP.carFingerprint) else None
    # AP2 with the second panda: DAS_control goes out on the powertrain bus only (the second safety config), with our own counter
    # (ap2_das_counter.py); the chassis copy is not sent.
    self.ap2_powertrain_das = bool(is_ap2(CP.carFingerprint) and CP.openpilotLongitudinalControl and len(CP.safetyConfigs) > 1)
    self.ap2_das_counter = Ap2DasCounter() if self.ap2_powertrain_das else None
    # Accel slew and comfort-band jerk limits: Model S, a Model X only while openpilot longitudinal is on (so the X never sends
    # raw planner accel with the +-8 default jerk), and AP2 only with its second panda. All are off on a lateral-only car.
    long_tuned = (CP.carFingerprint == CAR.TESLA_AP1_MODELS or (CP.carFingerprint == CAR.TESLA_AP1_MODELX and bool(CP.openpilotLongitudinalControl))
                  or self.ap2_powertrain_das)
    self.ap1_accel_smoother = Ap1AccelSmoother() if long_tuned else None
    self.ap1_jerk_limit = Ap1JerkLimit() if long_tuned else None
    self.ap1_brake_guard = Ap1BrakeLatencyGuard() if long_tuned else None
    # Standstill engage follows the safety param: Model S, and Model X only with openpilot long (the X sets the bit only then).
    configs = list(getattr(CP, "safetyConfigs", []) or [])
    standstill_car = (CP.carFingerprint == CAR.TESLA_AP1_MODELS or
                      (CP.carFingerprint in (CAR.TESLA_AP1_MODELX, CAR.TESLA_AP2_MODELS, CAR.TESLA_AP2_MODELX)
                       and bool(CP.openpilotLongitudinalControl)))
    self.ap1_standstill = (standstill_car and len(configs) > 0 and
                           bool(int(getattr(configs[0], "safetyParam", 0)) & TeslaAp1SafetyFlags.STANDSTILL))

  def update(self, CC, CS, now_nanos):
    actuators = CC.actuators

    # Structural AP1 (Model S and Model X): hands pause, no hands-on cancel,
    # chassis DAS only, and the lateral session. Longitudinal messages still
    # follow openpilotLongitudinalControl, which is false on Model X while Disable openpilot Longitudinal Control is on.
    ap1 = is_ap1_family(self.CP.carFingerprint)
    hands_on_fault = (not ap1) and CS.steer_warning == "EAC_ERROR_HANDS_ON" and CS.hands_on_level >= 3
    # AP1 longitudinal is chassis 0x2b9. AP2 with its second panda plans powertrain 0x2bf only (powertrain_das below).
    # chassis_das_only also carries the AP1 steering and gas handling, so AP2 keeps it.
    chassis_das_only = ap1
    soft_start = False
    driver_yield = False
    epas_yield = False
    tmp_fault_probe = False
    lat_session = None
    resync_hold = False
    # AP1 lateral session: engaged, or Always On Lateral steering while not engaged. controlsd only
    # sets latActive without enabled when bogpilotCarState.alwaysOnLateralEnabled is true, so with
    # AOL off steer_session == CC.enabled and nothing below changes.
    steer_session = bool(CC.enabled) or (ap1 and bool(CC.latActive))
    if ap1:
      enabled = steer_session
      # Hands >= 2 starts it; hands 1 or 0 with low torque and wheel rate for AP1_RESUME_HOLD_S ends it. Only
      # during a lateral session, so it never holds off disengage or a new engage.
      override_signal = self.ap1_override.update(
        enabled, CS.hands_on_level, getattr(CS.out, "steeringTorque", 0.0), getattr(CS.out, "steeringRateDeg", 0.0),
        CS.out.steeringAngleDeg, self.ap1_cmd_deg)
      driver_yield = self.ap1_yield.update(enabled, CS.hands_on_level, override_signal, self.ap1_override.quiet)
      if enabled and not self.ap1_prev_enabled:
        self.ap1_engage_frame = self.frame
      # EPAS refusal gate (epas_gate.py): INHIBITED, FAULT, SNA or a blocking error code stops commanding on
      # this frame. Both the end of that block and a new latActive start the measured-angle soft-start.
      lat_session = bool(CC.latActive)
      epas_yield = self.ap1_epas_gate.update(lat_session, CS.eac_status, CS.steer_warning, bool(CS.eac_fault))
      # Latched code 4 / code 7 recovery: every rule is in epas_gate.EpasTmpFaultRecovery. Engaged only (CC.enabled,
      # not Always On Lateral). Like the panda it needs a recent 0x214: missing or stale is passed as None.
      was_probe, probe_n = self.ap1_tmp_fault.active, self.ap1_tmp_fault.probes
      epb_age = getattr(CS, "epb_eac_allow_age", None)
      epb_fresh = epb_age is not None and epb_age <= ERR4_EPB_FRESH_FRAMES
      tmp_fault_probe = self.ap1_tmp_fault.update(bool(CC.enabled), lat_session, CS.eac_status, CS.steer_warning,
                                                  CS.hands_on_level, getattr(CS, "epb_eac_allow", None) if epb_fresh else None,
                                                  bool(CS.eac_fault), driver_yield, v_ego=float(CS.out.vEgo))
      if tmp_fault_probe and not was_probe:
        carlog.warning(f"tesla ap1 epas latched {CS.steer_warning}: measured-angle request {self.ap1_tmp_fault.probes}")
      elif was_probe and not tmp_fault_probe:
        carlog.warning(f"tesla ap1 epas latched code: request {probe_n} ended {self.ap1_tmp_fault.last_result}")
      # 0x488 restart after a stall: no frame while it holds; its end resumes like an engage (fresh counter, soft-start).
      was_resync = self.ap1_steer_resync.active
      resync_hold = self.ap1_steer_resync.update(getattr(CS, "stock_steer_counters", ()), self.frame, now_nanos)
      if resync_hold and not was_resync:
        carlog.warning(f"tesla ap1 0x488 stall ({self.ap1_steer_resync.last_reason}): holding until the stock stream is live")
      if self.ap1_steer_resync.resumed:
        self.ap1_steer_sync.forget()
        carlog.warning("tesla ap1 0x488 stall: resuming from the measured wheel")
      if (self.ap1_yield.resumed or self.ap1_epas_gate.resumed or self.ap1_steer_resync.resumed or
          (lat_session and not self.ap1_prev_lat_session)):
        # Resume from the measured wheel through the engage soft-start.
        self.ap1_engage_frame = self.frame
      self.ap1_prev_lat_session = lat_session
      if not enabled:
        self.ap1_engage_frame = None
      self.ap1_prev_enabled = enabled
      if self.ap1_engage_frame is not None:
        soft_start = (self.frame - self.ap1_engage_frame) < AP1_ENGAGE_SOFT_START_FRAMES
    if ap1:
      lat_active = ap1_lat_active(CC.latActive, CS.hands_on_level) and not driver_yield
    else:
      lat_active = CC.latActive
    requested_angle = actuators.steeringAngleDeg
    if self.ap1_steer_ramp is not None:
      # Planner path this step: same gate as build_actuator_plan's lkas branch
      # (hands pause / yield, EAC fault and soft-start hold take other branches).
      epas_blocked = epas_yield or CS.eac_status in EAC_BLOCKING_STATUS
      hands_pause = CS.hands_on_level >= AP1_HANDS_ON_LEVEL or driver_yield or epas_blocked
      held = ap1_hold_measured_angle(True, steer_session, bool(CS.eac_fault), hands_pause,
                                     CS.eac_status, CS.steer_warning, soft_start,
                                     lat_session=lat_session, epas_blocked=epas_blocked,
                                     tmp_fault_probe=tmp_fault_probe)
      path_active = (steer_session and lat_active and not hands_on_fault and not hands_pause and
                     not bool(CS.eac_fault) and not held)
      requested_angle = self.ap1_steer_ramp.update(path_active, CS.out.steeringAngleDeg, actuators.steeringAngleDeg)
    if self.ap1_steer_handover is not None:
      ramp_active = self.ap1_steer_ramp is not None and self.ap1_steer_ramp.active
      self.ap1_steer_handover.update(steer_session, driver_yield, soft_start, ramp_active)
    accel = actuators.accel
    jerk_limits = {}
    if self.ap1_accel_smoother is not None:
      gas_pressed = bool(getattr(CS.out, "gasPressed", False))
      long_allowed_now = longitudinal_command_allowed(self.CP.openpilotLongitudinalControl, CC.enabled, CC.longActive)
      gas_neutral = ap1_gas_neutral(chassis_das_only, self.CP.openpilotLongitudinalControl, CC.enabled, gas_pressed)
      # FCW or the LongControl stopping state: braking passes through unramped.
      urgent = ap1_brake_urgent(CC)
      fcw = ap1_fcw(CC)
      accel = self.ap1_accel_smoother.update(actuators.accel, long_allowed_now, CS.out.vEgo, gas_neutral=gas_neutral,
                                             urgent=urgent, fcw=fcw,
                                             a_ego=getattr(CS.out, "aEgo", None), gas_pressed=gas_pressed)
      # Last stage before DAS_control: positive accel may not outlast a braking request by more than 0.12 s.
      accel = self.ap1_brake_guard.update(actuators.accel, accel, long_allowed_now and not gas_neutral)
      if self.ap1_brake_guard.clamped:
        self.ap1_accel_smoother.cap_last(accel)
      jerk_min, jerk_max = self.ap1_jerk_limit.update(accel, long_allowed_now, CS.out.vEgo, gas_neutral=gas_neutral,
                                                      urgent=urgent, fcw=fcw)
      jerk_limits = {"jerk_min": jerk_min, "jerk_max": jerk_max}
    steer_tick = None
    if self.ap1_steer_sync is not None:
      steer_tick = self.ap1_steer_sync.update(getattr(CS, "stock_steer_counters", ()), self.frame)
    # Every frame, so the count is consecutive frames. A hands-on fault still cancels at once: build_actuator_plan sets
    # its cancel after this filter.
    pcm_cancel = bool(CC.cruiseControl.cancel)
    if self.ap1_cancel_hold is not None:
      pcm_cancel = self.ap1_cancel_hold.update(pcm_cancel)
    # AP2 / AP2.5 with the second panda: one DAS_control per 25 Hz period with our own counter (ap2_das_counter.py), not the
    # chassis copy's counters (all zeros on AP2). The plan only decides whether a frame goes out on a due step.
    das_counters = CS.das_control_counters
    if self.ap2_das_counter is not None:
      das_counters = deque([0]) if ap2_das_due(self.frame) else deque()
    plan = build_actuator_plan(
      self.frame,
      lat_active,
      hands_on_fault,
      self.CP.openpilotLongitudinalControl,
      CC.enabled,
      CC.longActive,
      CS.out.steeringAngleDeg,
      requested_angle,
      self.apply_angle_last,
      CS.out.vEgo,
      accel,
      CS.stock_acc_state if self.ap2_das_counter is not None else CS.acc_state,
      das_counters,
      pcm_cancel,
      chassis_das_only=chassis_das_only,
      # Code 6 is AP1-only. Model 3/Y still treats it as a temporary fault
      # and does not take the measured-angle ANGLE fallback.
      epas_error=CS.steer_warning if ap1 else None,
      eac_fault=bool(CS.eac_fault) if ap1 else False,
      hands_on_level=CS.hands_on_level if ap1 else 0,
      eac_status=CS.eac_status if ap1 else None,
      soft_start=soft_start,
      driver_yield=driver_yield,
      epas_yield=epas_yield,
      tmp_fault_probe=tmp_fault_probe,
      lat_session=lat_session if ap1 else None,
      # AP1: neutral DAS_control while the driver presses the accelerator.
      gas_pressed=bool(getattr(CS.out, "gasPressed", False)) if ap1 else False,
      steer_tick=steer_tick,
      powertrain_das=self.ap2_powertrain_das,
      steer_session=steer_session if ap1 else None,
      standby=ap1_standby_allowed(self.ap1_standstill, self.CP.openpilotLongitudinalControl, CC.enabled,
                                  CS.out.gearShifter == GearShifter.drive,
                                  bool(getattr(CS, "stock_ap_active", False))) if (ap1 and self.ap1_standstill) else False,
      v_ego_raw=float(getattr(CS.out, "vEgoRaw", CS.out.vEgo)),  # lateral-accel bound input (stage 1)
      angle_session_start=ap1 and self.ap1_cmd_deg is None,   # last 0x488 was not ANGLE: start at the measured wheel
    )
    self.apply_angle_last = plan.apply_angle_last
    steer = plan.steer
    if resync_hold:
      # Nothing on 0x488 while resyncing; the next command starts from the wheel.
      steer = None
      self.apply_angle_last = CS.out.steeringAngleDeg
      self.ap1_cmd_deg = None
    if steer is not None:
      self.ap1_cmd_deg = steer.angle_deg if steer.enabled else None
    elif not steer_session:
      self.ap1_cmd_deg = None
    if steer is not None and self.ap1_steer_sync is not None:
      self.ap1_steer_sync.commit(steer.counter, self.frame)
    if steer is not None and self.ap1_steer_resync is not None:
      self.ap1_steer_resync.sent(self.frame, now_nanos)

    can_sends = []

    if steer is not None:
      can_sends.append(self.tesla_can.create_steering_control(steer.angle_deg, steer.enabled, steer.counter))

    # Longitudinal control (in sync with stock message, about 40Hz)
    chassis_only = DAS_CONTROL_POWERTRAIN not in plan.longitudinal_addrs
    powertrain_only = DAS_CONTROL_CHASSIS not in plan.longitudinal_addrs
    if self.ap2_das_counter is not None and ap2_das_due(self.frame) and not plan.longitudinal:
      self.ap2_das_counter.reset()       # a gap in our frames: the next run is seeded from the stock counter again
    for cmd in plan.longitudinal:
      jl = jerk_limits if cmd.jerk_min is None else {"jerk_min": cmd.jerk_min, "jerk_max": cmd.jerk_max}
      counter = cmd.counter
      if self.ap2_das_counter is not None:
        counter = self.ap2_das_counter.take(CS.ap2_stock_counter, CS.ap2_stock_age)
      can_sends.extend(self.tesla_can.create_longitudinal_commands(cmd.acc_state, cmd.target_speed, cmd.min_accel, cmd.max_accel,
                                                                   counter, chassis_only=chassis_only,
                                                                   powertrain_only=powertrain_only, **jl))

    # Cancel on user steering override, since there is no steering torque blending
    if plan.cancel:
      # Spam every possible counter value, otherwise it might not be accepted
      for counter in range(16):
        can_sends.append(self.tesla_can.create_action_request(CS.msg_stw_actn_req, True, CANBUS.chassis, counter))
        can_sends.append(self.tesla_can.create_action_request(CS.msg_stw_actn_req, True, CANBUS.autopilot_chassis, counter))

    # AP1 Hold clear. Tinkla HUD_module zeros DAS_gas_to_resume (bit 1 of
    # 0x349 byte 0) and sends the frame. Not sent unless longitudinal is allowed, and only while the stock 0x349 shows the
    # resume prompt (actuator_plan.ap1_should_send_hold_clear).
    long_allowed = longitudinal_command_allowed(
      self.CP.openpilotLongitudinalControl, CC.enabled, CC.longActive)
    if ap1_should_send_hold_clear(chassis_das_only, long_allowed, CS.acc_state,
                                   getattr(CS, "stock_resume_prompt", None)):
      can_sends.append(self.tesla_can.create_ap1_hold_clear())

    # Auto Height (ride_height.py): one 2 s 0x308 burst per Park entry, never while engaged. Not an actuator frame.
    rh = self.lower_on_park_frame(CC, CS)
    # Auto Height, Drive part: one 2 s burst per shift from Park into Drive at standstill. Park and Drive never overlap, so at most one
    # 0x308 per step.
    if rh is None:
      rh = self.height_on_drive_frame(CC, CS)
    if rh is not None:
      can_sends.append(self.tesla_can.create_ride_height_request(rh))

    # AP1 cluster frames. Added after every actuator frame and never read by the actuator plan above.
    # Not display only: the AP1 drive inverter enforces DAS_accSpeedLimit (0x389, the IC set digit) as an upper
    # acceleration ceiling about 1 mph above that value, overriding the accel request. So the set digit
    # (vCruiseCluster / hudControl.setSpeed) must never drop below the speed the car is actively commanded to hold.
    if self.cluster is not None:
      can_sends.extend(self.cluster_frames(CC, CS, now_nanos))

    new_actuators = actuators.as_builder()
    new_actuators.steeringAngleDeg = float(self.apply_angle_last)
    if self.ap1_accel_smoother is not None:
      new_actuators.accel = float(accel)

    self.frame += 1
    return new_actuators, can_sends

  def lower_on_park_frame(self, CC, CS):
    """The 0x308 payload to send this step, or None. AP1 Model S / X only; inert unless the panda allows it this drive."""
    if self.lower_on_park is None:
      return None
    try:
      param = int(self.CP.safetyConfigs[0].safetyParam)
    except (AttributeError, IndexError, TypeError, ValueError):
      param = 0
    # The panda flag is fixed at car start, so without it no burst can start this drive: skip the step entirely.
    if not ride_height.tx_supported(param):
      return None
    gear = getattr(CS.out, "gearShifter", GearShifter.unknown)
    return self.lower_on_park.update(
      in_park=gear == GearShifter.park, gear_known=gear != GearShifter.unknown,
      can_tx=True,
      controls_active=bool(CC.enabled or CC.latActive or CC.longActive), v_ego=getattr(CS.out, "vEgo", 0.0),
      source=getattr(CS, "ride_height_last", None), source_age_s=getattr(CS, "ride_height_age_s", float("inf")),
      new_sources=getattr(CS, "ride_height_frames", ()),
      prefs=lambda: (ride_height.enabled(),
                     ride_height.level_for(model_x=ride_height.very_low_tx_supported(
                       self.CP.carFingerprint in (CAR.TESLA_AP1_MODELX, CAR.TESLA_AP2_MODELX), param))))

  def height_on_drive_frame(self, CC, CS):
    """The Auto Height Drive 0x308 payload to send this step, or None. Inert unless the panda allows it this drive."""
    if self.height_on_drive is None:
      return None
    try:
      param = int(self.CP.safetyConfigs[0].safetyParam)
    except (AttributeError, IndexError, TypeError, ValueError):
      param = 0
    if not ride_height.drive_tx_supported(param):
      return None
    gear = getattr(CS.out, "gearShifter", GearShifter.unknown)
    name = {GearShifter.park: "park", GearShifter.drive: "drive", GearShifter.neutral: "neutral",
            GearShifter.reverse: "reverse"}.get(gear, "unknown")
    return self.height_on_drive.update(
      gear=name, can_tx=True,
      controls_active=bool(CC.enabled or CC.latActive or CC.longActive), v_ego=getattr(CS.out, "vEgo", 0.0),
      gas_pressed=bool(getattr(CS.out, "gasPressed", False)),
      source=getattr(CS, "ride_height_last", None), source_age_s=getattr(CS, "ride_height_age_s", float("inf")),
      new_sources=getattr(CS, "ride_height_frames", ()),
      prefs=lambda: (ride_height.enabled(),
                     ride_height.drive_level_for(model_x=ride_height.very_low_tx_supported(
                       self.CP.carFingerprint in (CAR.TESLA_AP1_MODELX, CAR.TESLA_AP2_MODELX), param))))

  def _ic_integration_on(self):
    """EnableICIntegration, read at most once a second (the first call reads it)."""
    if self.ic_poll_left <= 0:
      self.ic_on = enable_ic_integration(self.CP.carFingerprint)
      self.csc_ic_on = csc_on_ic()
      self.ic_poll_left = IC_TOGGLE_POLL_FRAMES
    self.ic_poll_left -= 1
    return self.ic_on

  def _cluster_model(self, enabled, ic_on):
    """The latest modelV2 for the cluster this step, or None (off, not engaged, no provider, stale).

    One provider call per step for the path, the ICLanes fit and the lead. A provider that raises is dropped for the drive,
    as before: the path and the lanes then use the actuator-curvature fallback.
    """
    if not ic_on or not enabled or self.model_v2_provider is None:
      return None
    try:
      model = self.model_v2_provider()
    except Exception:
      self.model_v2_provider = None
      return None
    if model is not self.ic_model:
      # New modelV2 message (or it went stale): recompute the model-derived values once.
      self.ic_model = model
      self.ic_model_path = None
      self.ic_model_lead = None
      if model is not None:
        try:
          self.ic_model_path = path_from_model_v2(model)
        except Exception:
          # A bad model message: fallback, and stop asking.
          self.model_v2_provider = None
          self.ic_model = None
          return None
        try:
          self.ic_model_lead = lead_distance_from_model_v2(model)
        except Exception:
          self.ic_model_lead = None
    return model

  def _model_path_for_cluster(self, enabled, ic_on, model=None):
    """modelV2 path only while the toggle is on and engaged.

    Stale/absent modelV2 returns None so build_das_lanes falls back to
    actuator curvature + 50 m. Substitution itself is not stopped.
    """
    if not ic_on or not enabled or model is None:
      return None
    return self.ic_model_path

  def _lead_dist_for_cluster(self, enabled, ic_on, model=None):
    """modelV2 lead distance for the engaged lane reach, None when off / not engaged / no lead. A failure only drops the
    lead term (the lane still reaches the stock range and the floor); it never turns the cluster frames off."""
    if not ic_on or not enabled or model is None:
      return None
    return self.ic_model_lead

  def _ic_lanes_poly(self, enabled, ic_on, curvature, model=None):
    """Lane polynomial while engaged and ICLanes is on, else None.

    modelV2 comes from the same provider as the shipped path. A failure turns
    ICLanes off for the drive; the shipped mapping then goes on. Display only.
    """
    if self.ic_lanes is None:
      return None
    try:
      self.ic_lanes.poll()
      if not (ic_on and enabled and self.ic_lanes.on):
        return None
      return self.ic_lanes.poly(model, curvature)[0]
    except Exception:
      carlog.exception("tesla ap1 ic lanes disabled")
      self.ic_lanes = None
      return None

  def _ic_set_speed_ms(self, hud):
    """Set speed (m/s) packed on the IC set digit. hudControl.setSpeed, unless CSC on IC is off and the card computed the
    display set without the CSC curve drop for this step (self.ic_set_no_csc_kph). Only this digit changes."""
    if not self.csc_ic_on:
      no_csc_kph = self.ic_set_no_csc_kph
      if no_csc_kph is not None:
        try:
          return float(no_csc_kph) * CV.KPH_TO_MS
        except (TypeError, ValueError):
          pass
    return float(hud.setSpeed)

  def cluster_frames(self, CC, CS, now_nanos):
    """Cluster frames for this step. A failure here turns them off for the
    rest of the drive (stock frames then flow through the panda). It must not
    stop the steering and longitudinal frames already built."""
    try:
      ic_on = self._ic_integration_on()
      enabled = bool(CC.enabled)
      model = self._cluster_model(enabled, ic_on)
      model_path = self._model_path_for_cluster(enabled, ic_on, model)
      lane_poly = self._ic_lanes_poly(enabled, ic_on, float(CC.actuators.curvature), model)
      hud = CC.hudControl
      h = HudInputs(
        enabled=enabled,
        fcw=hud.visualAlert == VisualAlert.fcw,
        steer_required=hud.visualAlert == VisualAlert.steerRequired,
        audible=hud.audibleAlert != AudibleAlert.none,
        human_steering=ap1_steering_pressed(CS.hands_on_level),
        left_lane_depart=bool(hud.leftLaneDepart),
        right_lane_depart=bool(hud.rightLaneDepart),
        left_blinker=bool(CC.leftBlinker),
        right_blinker=bool(CC.rightBlinker),
        curvature=float(CC.actuators.curvature),
        ic_integration=ic_on,
        model_path=model_path,
        lane_poly=lane_poly,
        lead_dist_m=self._lead_dist_for_cluster(enabled, ic_on, model),
        # hudControl.setSpeed is the OP cruise target (m/s); may already include
        # the AP1 SLC raise via controlsd's cluster_display_kph lift. Packed
        # with DBC factor 0.4 so IC dig matches (not 2× from legacy 0.2).
        # None keeps the stock digit: always on a Model X with stock TACC (cluster_set_overlay False).
        cruise_set_mph=cruise_set_mph(self._ic_set_speed_ms(hud)) if (enabled and self.cluster_set_overlay) else None,
      )
      frames = self.cluster.update(h, CS.cluster_stock, now_nanos)
      return [CanData(addr, dat, CLUSTER_BUS) for addr, dat in frames]
    except Exception:
      carlog.exception("tesla ap1 cluster frames disabled")
      self.cluster = None
      return []
