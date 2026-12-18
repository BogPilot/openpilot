from cereal import car, custom
from openpilot.selfdrive.car.tesla.compat097 import get_safety_config, structs
from openpilot.selfdrive.car.interfaces import CarInterfaceBase
from openpilot.selfdrive.car.tesla.carcontroller import CarController
from openpilot.selfdrive.car.tesla.carstate import CarState
from openpilot.selfdrive.car.tesla.radar_interface import RadarInterface
from openpilot.selfdrive.car.tesla.modelx_fingerprint import s_contradicts_x
from openpilot.selfdrive.car.tesla import ride_height
from openpilot.selfdrive.car.tesla.safety_flags import dashcam_only_for_candidate, flags_for_candidate, flags_for_preap
from openpilot.selfdrive.car.tesla.preap.calib import pedal_can_bus
from openpilot.selfdrive.car.tesla.preap import params as preap_params
from openpilot.selfdrive.car.tesla.preap.carcontroller import PreApCarController
from openpilot.selfdrive.car.tesla.preap.carstate import PreApCarState
from openpilot.selfdrive.car.tesla.preap.vdas_constants import PEDAL_LONG_K_BP, PEDAL_LONG_KI_V
from openpilot.selfdrive.car.tesla.toggles import ap1_standstill_engage, disable_openpilot_long
from openpilot.selfdrive.car.tesla.preap.detection import ap1_camera_missing, pedal_present, preap_chassis_signature
from openpilot.selfdrive.car.tesla.hso import ap1_steering_pressed
from openpilot.selfdrive.car.tesla.values import (CAR, ForcedFingerprint, TeslaAp1Flags, is_preap, match_ap1_chassis, AP1_LONG_ACTUATOR_DELAY,
                                          PREAP_LONG_ACTUATOR_DELAY, AP1_S_STEER_ACTUATOR_DELAY, AP1_X_STEER_ACTUATOR_DELAY,
                                          PREAP_STEER_ACTUATOR_DELAY)


# The delays live in values.py (AP1_LONG_ACTUATOR_DELAY 0.35 for the Model S and Model X, PREAP_LONG_ACTUATOR_DELAY 0.4).
AP1_S_LONG_ACTUATOR_DELAY = AP1_LONG_ACTUATOR_DELAY  # old name, same value


class CarInterface(CarInterfaceBase):
  CarState = CarState
  CarController = CarController
  RadarInterface = RadarInterface

  def __init__(self, CP, FPCP=None, CarController_=None, CarState_=None):
    # One brand, two cars: the Pre-AP Model S has its own CarState / CarController (no Autopilot ECU to follow).
    if is_preap(CP.carFingerprint):
      self.CarState = PreApCarState
      self.CarController = PreApCarController
    # 0.9.7 builds the interface as (CP, FPCP, CarController, CarState); tests may pass CP only.
    if FPCP is None:
      FPCP = custom.FrogPilotCarParams.new_message()
    super().__init__(CP, FPCP, self.CarController, self.CarState)

  @staticmethod
  def _get_params(ret: structs.CarParams, candidate, fingerprint, car_fw, alpha_long, docs, frogpilot_toggles=None) -> structs.CarParams:
    ret.carName = "tesla"  # 0.9.7 name (0.11.2: brand "tesla_ap1"); radard imports selfdrive.car.<carName>
    ret.brand = "tesla_ap1"

    if is_preap(candidate):
      return CarInterface._get_preap_params(ret, candidate, fingerprint, docs)

    ret.enableBsm = candidate in (CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX)

    # There is no safe way to do steer blending with user torque, so the
    # steering behaves like autopilot. AP1 is an explicit user exception for
    # the Mobileye chassis port (HSO pause instead of blending).
    # A user-fixed model is not re-checked against the live bus (0.9.7 behavior); a detected one must match the AP1 chassis.
    # One exception: a fixed AP1 model on a bus with the chassis signature and no Mobileye frame at all on bus 2 (a Pre-AP car,
    # or an AP1 car without its camera) is dashcam only, with AP1_NO_CAMERA so selfdrived names the cause.
    fixed = isinstance(fingerprint, ForcedFingerprint)
    no_camera = fixed and not docs and ap1_camera_missing(fingerprint)
    ret.dashcamOnly = (dashcam_only_for_candidate(candidate) or (not docs and not fixed and not match_ap1_chassis(fingerprint))
                       or no_camera)
    if no_camera:
      ret.flags |= int(TeslaAp1Flags.AP1_NO_CAMERA)
    if candidate == CAR.TESLA_AP1_MODELX:
      # S-only CAN on a manually selected Model X stays dashcam (no output).
      ret.dashcamOnly = ret.dashcamOnly or s_contradicts_x(fingerprint)

    ret.steerControlType = structs.CarParams.SteerControlType.angle

    # AP1 reads the blind spot from the Mobileye/radar path (blindspot.py), as in 367e1fe.

    # AP1 Model S and Model X: 0.35 s. Logged AP1 Model S drives measure about 0.2 s median command-to-accel lag
    # (0.27 s over a whole drive). A closed-loop replay of those drives at 0.35 s kept the same following gap and stop
    # gaps as 0.5 s with about 21% less jerk and 9% fewer accel reversals (3 to 4% less jerk with the AP1 slew in the
    # loop), for about 1 s more firm braking per 48 min. The Model X has no openpilot-speed logs to measure yet, so it
    # takes the Model S value until there are. Pre-AP (pedal) sets its own 0.4 s below.
    ret.longitudinalActuatorDelay = AP1_LONG_ACTUATOR_DELAY  # s

    # 0.9.7: openpilot long = not DisableOpenpilotLongitudinal (default off, so
    # long is ON). Chassis 0x2b9 only, no 0x2bf powertrain DAS. AP1StandstillEngage
    # only matters with openpilot long on.
    # Model X: Tinkla's X long path also sends AP2-style DAS_control on powertrain bus 4, which needs a second panda this tree does
    # not have. This tree uses the Model S chassis-only path on the X too. Both cars use the same single setting,
    # DisableOpenpilotLongitudinal (default off, so openpilot long is on), read once here at car start, for a car that is not
    # dashcam-only. It sets both layers together: openpilotLongitudinalControl and the AP1 safety LONG_CONTROL flag. Standstill
    # engage (AP1StandstillEngage) follows openpilot long on both cars, so the X engages from 0 mph like the S. The old Model X
    # file AP1XOpenpilotLong is no longer read here: a saved Off is carried over to Disable on at start
    # (bogpilot_ap1_profile.merge_ap1x_long_into_disable).
    long_wanted = not ret.dashcamOnly and not disable_openpilot_long()
    s_long = candidate == CAR.TESLA_AP1_MODELS and long_wanted
    x_long = candidate == CAR.TESLA_AP1_MODELX and long_wanted
    long_on = s_long or x_long
    standstill = long_on and ap1_standstill_engage(candidate)
    # Auto Height (ride_height.py): read once here at car start, like the other file-backed car settings. The Park bit (1024) is
    # set only while Auto Height is on with a Park height, and the Drive bit (2048) only with a Drive height and once this tree's
    # panda has the Drive rule. A height set to None leaves its bit off, so with both None the panda refuses every 0x308.
    ap1_car = candidate in (CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX) and not ret.dashcamOnly and ride_height.PANDA_TX_SUPPORTED
    safety_params = flags_for_candidate(candidate, fingerprint, standstill=standstill, x_long=x_long, s_long=s_long,
                                        ride_height=ap1_car and ride_height.park_burst_wanted(),
                                        ride_height_drive=(ap1_car and ride_height.PANDA_DRIVE_TX_SUPPORTED
                                                           and ride_height.drive_burst_wanted()),
                                        ride_height_very_low=(ap1_car and candidate == CAR.TESLA_AP1_MODELX
                                                              and ride_height.PANDA_VERY_LOW_SUPPORTED))
    ret.openpilotLongitudinalControl = long_on
    if ret.dashcamOnly:
      ret.safetyConfigs = [get_safety_config(structs.CarParams.SafetyModel.noOutput)]
    else:
      ret.safetyConfigs = [get_safety_config(structs.CarParams.SafetyModel.tesla, safety_params[0])]

    ret.steerLimitTimer = 1.0
    # Model X: lagd measured 0.34-0.36 s total lateral lag on a real AP1 Model X drive (status estimated, std <= 0.03),
    # which is steerActuatorDelay 0.15 under lagd's "steerActuatorDelay + 0.2" start value. Model S keeps 0.25.
    ret.steerActuatorDelay = AP1_X_STEER_ACTUATOR_DELAY if candidate == CAR.TESLA_AP1_MODELX else AP1_S_STEER_ACTUATOR_DELAY
    return ret

  @staticmethod
  def preap_no_pedal(fingerprint, docs=False) -> bool:
    """True when the car-start fingerprint is a real Pre-AP chassis bus (the AP1 chassis signature on bus 0) with no Comma Pedal
    GAS_SENSOR (0x552, 6 bytes) on bus 0 or 2. A Pre-AP car without a pedal is only ever a user-selected model (detection needs
    the pedal). An empty or unknown fingerprint (docs, tests, replays without CAN) is never "no pedal": the old behaviour."""
    if docs or not isinstance(fingerprint, dict):
      return False
    try:
      return preap_chassis_signature(fingerprint) and not pedal_present(fingerprint)
    except Exception:
      return False

  @staticmethod
  def _get_preap_params(ret: structs.CarParams, candidate, fingerprint=None, docs=False) -> structs.CarParams:
    """Pre-AP Model S. Lateral always. Longitudinal only when the user wants openpilot long (DisableOpenpilotLongitudinal
    off); whether the pedal is then actually driven is gated at CarController time (detected + calibrated + longActive).
    Radar only with the Bosch radar retrofit toggle (default off, read once here at car start)."""
    ret.dashcamOnly = False
    ret.steerControlType = structs.CarParams.SteerControlType.angle
    radar_on = preap_params.get_bool(preap_params.PreApParamKeys.RADAR_ENABLED)
    nosecone = radar_on and preap_params.get_bool(preap_params.PreApParamKeys.RADAR_BEHIND_NOSECONE)
    ret.radarUnavailable = not radar_on  # NotAutopilot preap/interface.py:54@cc39c7fa
    long_wanted = not disable_openpilot_long()
    # No Comma Pedal on the bus at car start: run the no-pedal mode for this drive instead of pedal long. The pedal safety mode
    # requires the 0x552 stream (its RX check), so pedal long without a pedal could never steer either, and cruiseState stayed
    # unavailable (wrongCarMode on every pull). The no-pedal mode is the existing PREAP safety mode, unchanged: a pull is steering
    # only, the second pull arms stock cruise. Read once here, like the rest of CarParams; the next car start checks again.
    no_pedal = long_wanted and CarInterface.preap_no_pedal(fingerprint, docs)
    long_on = long_wanted and not no_pedal
    if no_pedal:
      ret.flags |= int(TeslaAp1Flags.PREAP_NO_PEDAL)
    ret.openpilotLongitudinalControl = long_on
    ret.pcmCruise = not long_on          # pedal long: openpilot owns the engage state (PreAPEngagement)
    safety_param = flags_for_preap(pedal=long_on, radar=radar_on, behind_nosecone=nosecone)
    ret.safetyConfigs = [get_safety_config(structs.CarParams.SafetyModel.tesla, safety_param)]
    ret.steerLimitTimer = 0.4
    ret.steerActuatorDelay = PREAP_STEER_ACTUATOR_DELAY
    ret.longitudinalActuatorDelay = PREAP_LONG_ACTUATOR_DELAY
    if long_on:
      # Planner accel passes 1:1 into VirtualDAS (it does its own feedback); the stock PID adds nothing.
      ret.longitudinalTuning.kiBP = list(PEDAL_LONG_K_BP)
      ret.longitudinalTuning.kiV = list(PEDAL_LONG_KI_V)
    return ret

  def apply(self, c, now_nanos, frogpilot_toggles):
    # 0.9.7 card packs sendcan from [addr, busTime, dat, bus] lists (pandad can_list_to_can_capnp).
    # The ported Tesla controller builds (addr, dat, bus) tuples, which the tests read directly,
    # so convert only at this 0.9.7 boundary.
    new_actuators, can_sends = self.CC.update(c, self.CS, now_nanos, frogpilot_toggles)
    can_sends = [[int(m[0]), 0, bytes(m[1]), int(m[2])] if len(m) == 3 else m for m in can_sends]
    return new_actuators, can_sends

  def _update(self, c, frogpilot_toggles):
    # 0.9.7 contract: card calls update(c, can_strings, frogpilot_toggles), which calls this and expects (ret, fp_ret).
    ret, fp_ret = self.CS.update(self.cp, self.cp_cam, frogpilot_toggles)
    bp = ret.bogpilot

    # Hands pause / resume hold from CarController's last step (0.11.2 publishes these on CarState.bogpilot;
    # 0.9.7 keeps its own steerOverride event below and carries the flags on the BogPilot state bridge).
    bp.ap1DriverYield = bool(getattr(getattr(self.CC, "ap1_yield", None), "active", False))
    bp.ap1OverrideSignal = (int(getattr(getattr(self.CC, "ap1_yield", None), "signal", 0)) or
                            int(getattr(getattr(self.CC, "ap1_epas_gate", None), "signal", 0)))
    # Steering handover window from CarController's last step (steer_handover.py).
    bp.ap1SteerHandover = bool(getattr(getattr(self.CC, "ap1_steer_handover", None), "active", False))

    events = self.create_common_events(ret)
    if self.CP.carFingerprint == CAR.TESLA_AP1_MODELS:
      if self._ap1_driver_yield_active():
        # Resume hold: hands are back at 0 but 0x488 is still NONE. Keep
        # controlsd in overriding so the border stays grey until lat resumes.
        events.add(car.CarEvent.EventName.steerOverride)
      events = self._ap1_hso_events(events)
      events = self._ap1_epas_inhibit_alert(events, c, ret)
    ret.events = events.to_msg()

    return ret, fp_ret

  def _ap1_epas_inhibit_alert(self, events, c, ret):
    """Quiet non-disengage alert when EPAS stays INHIBITED while we want lat.

    controlsd clears steerTempUnavailableSilent when steerFaultTemporary is
    false unless CS.events still requests it; we keep adding it here.
    """
    from openpilot.common.realtime import DT_CTRL
    EventName = car.CarEvent.EventName
    # ~1 s at controlsd rate. card/_update runs at the same 100 Hz.
    inhibit_frames = int(1.0 / DT_CTRL)
    want_lat = bool(c.enabled) and bool(getattr(c, "latActive", False))
    # The hands pause sends NONE on purpose (EPAS goes INHIBITED at level 3);
    # that is the driver steering, not EPAS refusing control.
    want_lat = want_lat and not ap1_steering_pressed(self.CS.hands_on_level) and not self._ap1_driver_yield_active()
    inhibited = self.CS.eac_status == "EAC_INHIBITED"
    if want_lat and inhibited and not ret.steerFaultPermanent:
      self.ap1_inhibit_alert_frames = getattr(self, "ap1_inhibit_alert_frames", 0) + 1
    else:
      self.ap1_inhibit_alert_frames = 0
    if self.ap1_inhibit_alert_frames >= inhibit_frames:
      events.add(EventName.steerTempUnavailableSilent)
    return events

  def _ap1_driver_yield_active(self):
    """CarController's hands pause / resume hold from the last step."""
    y = getattr(getattr(self, "CC", None), "ap1_yield", None)
    return bool(getattr(y, "active", False))

  def _ap1_hso_events(self, events):
    """Tinkla HSO: a temporary steer warning does not soft-disable or block entry.

    steerUnavailable from EAC_FAULT is not rewritten.
    """
    from openpilot.selfdrive.controls.lib.events import Events
    EventName = car.CarEvent.EventName
    by_raw = {int(v): k for k, v in EventName.schema.enumerants.items()}
    names = ap1_hso_event_names([by_raw[int(name)] for name in events.names])
    rebuilt = Events()
    for name in names:
      rebuilt.add(getattr(EventName, name))
    return rebuilt
