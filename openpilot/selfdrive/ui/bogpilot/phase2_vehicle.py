"""BogPilot > Vehicle Settings: editable active AP1 features only.

Split from ecac1eb56's panel. Vehicle Info belongs to the read-only lane.
No generic make/model overrides or stored-but-unconsumed preferences.
"""
from pathlib import Path

# Model S and Pre-AP rows. The AP1 Model X sees DisableOpenpilotLongitudinal (the same single longitudinal row as the Model S; the
# old AP1XOpenpilotLong row is always hidden), and RegenComfortBrake while its openpilot longitudinal is on.
AP1 = "TESLA_AP1_MODELS"
PREAP = "TESLA_PREAP_MODELS"
DOUBLE_PULL = "TeslaPreApDoublePull"
PEDAL_STATUS = "PedalStatus"
PEDAL_CALIBRATE = "PedalCalibrate"
BUILD_INFO = "PreApBuild"
PANDA_FIRMWARE = "PreApPandaFirmware"
LONG = "DisableOpenpilotLongitudinal"
CLUSTER = "EnableICIntegration"
CSC_ON_IC = "CSCOnIC"   # nested under Dash Cluster Integration, default on: CSC curve speed on the Tesla IC set digit
REGEN = "RegenComfortBrake"
X_LONG = "AP1XOpenpilotLong"
SIDE_CHECK = "AP1LeadSideCheck"
STOPPED_GATE = "AP1StoppedLeadGate"
AP1_X = "TESLA_AP1_MODELX"
AP2_CARS = ("TESLA_AP2_MODELS", "TESLA_AP2_MODELX")
AUTO_HEIGHT = "AutoHeight"                 # was LowerOnPark; the saved LowerOnPark / LowerOnParkHeight values carry over
AUTO_HEIGHT_PARK = "AutoHeightPark"
AUTO_HEIGHT_DRIVE = "AutoHeightDrive"
AIR_SUSPENSION_DETECTED = "AirSuspensionDetected"
AUTO_HEIGHT_PARK_TITLE = "Auto Height: Park"
AUTO_HEIGHT_PARK_DESCRIPTION = ("The height Auto Height asks for when you shift into Park: Low (default), Medium, High or Very High, "
                                "or None to leave the height alone in Park. Press to change. A height takes effect from the next "
                                "shift into Park; changing from None takes effect the next time the car starts.")
AUTO_HEIGHT_PARK_DESCRIPTION_X = ("The height Auto Height asks for when you shift into Park: Very Low, Low (default), Medium, High or "
                                  "Very High, or None to leave the height alone in Park. Press to change. A height takes effect from "
                                  "the next shift into Park; changing from None takes effect the next time the car starts.")
AUTO_HEIGHT_DRIVE_TITLE = "Auto Height: Drive"
AUTO_HEIGHT_DRIVE_DESCRIPTION = ("The height Auto Height asks for when you shift from Park into Drive: Medium (default), Low, High or "
                                 "Very High, for example for a slanted driveway that only clears at Medium, or None to leave the height "
                                 "alone in Drive. Starts at None if you used Lower on Park. Press to change. A height takes effect from "
                                 "the next shift into Drive; changing from None takes effect the next time the car starts.")
AUTO_HEIGHT_DRIVE_DESCRIPTION_X = ("The height Auto Height asks for when you shift from Park into Drive: Very Low, Low, Medium (default), "
                                   "High or Very High, for example for a slanted driveway that only clears at Medium, or None to leave "
                                   "the height alone in Drive. Starts at None if you used Lower on Park. Press to change. A height takes "
                                   "effect from the next shift into Drive; changing from None takes effect the next time the car starts.")
RADAR = "TeslaRadarEnabled"
RADAR_NOSECONE = "TeslaRadarBehindNosecone"
IBOOSTER = "TeslaHasIBooster"
AUTO_SPEED = "TeslaPreApAutoSpeed"
FROM_STOP = "TeslaPreApFromStopSpeed"
TINKLA_BUDDY = "EnableTinklaBuddy"   # Pre-AP only, default off: Tinkla Buddy instrument-cluster display frames (opendbc tesla_ap1/preap/buddy_hud.py)
RADAR_IGNORE_HW_FAIL = "TeslaRadarIgnoreHwFail"
RADAR_READ_VIN = "TeslaRadarReadVin"
RADAR_FLIP = "TeslaRadarUpsideDown"
RADAR_OFFSET = "TeslaRadarOffset"
RADAR_OFFSET_TITLE = "Pre-AP: Radar Offset"
RADAR_OFFSET_DESCRIPTION = ("Sideways correction for a radar that is not centered, in meters. Positive moves every radar track to the left, "
                            "negative to the right. Use - and + to change it by 0.01 m; it stops at -1.00 and 1.00. 0.00 is off. "
                            "Takes effect the next time the car starts.")
RADAR_OFFSET_STEP_M = 0.01
RADAR_OFFSET_MINUS = "-"   # ASCII U+002D, as the Alert Volume rows (phase2_sounds.MINUS_GLYPH): U+2212 can render as ? in the UI font
RADAR_OFFSET_PLUS = "+"
RADAR_DONOR_TYPE = "TeslaRadarDonorType"
RADAR_DONOR_TYPE_TITLE = "Pre-AP: Radar Donor Type"
RADAR_DONOR_TYPE_DESCRIPTION = ("The car the retrofit radar came from: Model S before the facelift, Model S after it, or Model X. "
                                "Press to change. Takes effect the next time the car starts.")
RADAR_DONOR_TYPE_NAMES = ("Model S pre-facelift", "Model S facelift", "Model X")
RADAR_EPAS_TYPE = "TeslaRadarEpasType"
RADAR_EPAS_TYPE_TITLE = "Pre-AP: Radar EPAS Type"
RADAR_EPAS_TYPE_DESCRIPTION = ("The steering rack (EPAS) of the car the retrofit radar came from. It must match that car, or the radar can "
                               "stop updating after about 5 seconds. Use - and + to change it; the default is Bosch L538. "
                               "Takes effect the next time the car starts.")
# NAP nap-dev labels (ui layouts/settings/nap.py "Donor EPAS Type"; wiki hardware/bosch-radar), in NAP's order.
RADAR_EPAS_TYPE_NAMES = ("Bosch L538", "Bosch L405", "Mando FGR64", "Mando VGR66", "Mando VGR66 Gen3")
RADAR_EPAS_TYPE_BUTTON_WIDTHS = (110, 340, 110)   # [-] [value] [+]: the longest label does not fit the usual 150
TRIM = "TeslaTrim"
TRIM_DETECTED = "TeslaTrimDetected"
TRIM_TITLE = "Trim"
TRIM_DESCRIPTION = ("Pick the battery and Ludicrous version of your car. The motors (single or dual, Performance rear) are read from the "
                    "car, so only trims that match it are listed. Auto keeps the base tune. The trim sets the mass the regen braking "
                    "math uses (Tesla curb weight plus 136 kg for people and cargo); steering and the safety limits are the same for "
                    "every trim. Takes effect the next time the car starts.")
TRIM_DETECTED_TITLE = "Detected"
TRIM_DETECTED_DESCRIPTION = ("What the car reported about its motors on the last drive: single or dual motor, and on a dual-motor car "
                             "whether the rear motor is the Performance one. Battery size and Ludicrous are not sent by the car.")
TRIM_MISMATCH = "does not match the car"
TRIM_BUTTON_WIDTHS = (110, 340, 110)   # [-] [value] [+]: "P100D Ludicrous" does not fit the usual 150
# AP1 Model X openpilot longitudinal: read once when the car starts (card CarParams + panda safety param), and every process that
# holds it (card, controlsd, selfdrived, plannerd, radard; pandad re-reads CarParams on each onroad transition) restarts with
# the ignition, so no reboot is needed. Car off: saved for the next start. Car on (driving, parked or engaged): queued, written
# when the car is turned off, the next start uses it.
# AP1 Model S and Model X: Disable openpilot Longitudinal Control is the single longitudinal row, and tesla_ap1/interface.py reads
# only it at car start. The old Model X file AP1XOpenpilotLong is not read by the car any more (a saved Off is carried over to
# Disable on at start, bogpilot_ap1_profile.merge_ap1x_long_into_disable), and its row is always hidden.
AP1_DISABLE_LONG_DESCRIPTION = ("Use the car's own cruise control (stock TACC) for speed, with openpilot steering, instead of "
                                "openpilot longitudinal control. Off (the default) lets openpilot control speed and braking. Takes "
                                "effect the next time the car starts.")
X_DISABLE_LONG_DESCRIPTION = AP1_DISABLE_LONG_DESCRIPTION   # old name, same text
PEDAL_EMERGENCY = "PedalEmergencyDisable"
PEDAL_EMERGENCY_TITLE = "Pedal Emergency Disable"
PEDAL_EMERGENCY_DESCRIPTION = ("One tap, any time, even while driving: pedal speed control stops now and the pedal calibration is cleared. "
                               "Steering is not affected. Disable Pedal Longitudinal is turned on so it stays off after the restart; "
                               "while the car is on that is applied when it is turned off. Calibrate the pedal again before using it.")
PEDAL_EMERGENCY_QUESTION = "Stop pedal speed control now and clear the pedal calibration? Steering is not affected."
PEDAL_EMERGENCY_DONE = "Pedal speed control is off and the calibration is cleared. Restart the car to finish."
PEDAL_EMERGENCY_FLAG_FAILED = ("The calibration is cleared and pedal speed control is off, but Disable Pedal Longitudinal could not be saved. "
                               "Turn it on by hand.")
RADAR_TEST = "TeslaRadarTest"
RADAR_TEST_TITLE = "Pre-AP: Test Radar"
RADAR_TEST_DESCRIPTION = ("Shows the live radar points and the radar's health, so you can check the radar without driving. "
                          "Car on, in Park, not engaged. Display only: nothing is saved or sent.")
RADAR_CALIBRATE = "TeslaRadarCalibrate"
RADAR_CALIBRATE_TITLE = "Pre-AP: Calibrate Radar"
RADAR_CALIBRATE_DESCRIPTION = ("Aim the radar: put a car or a large metal object straight ahead and read how far to the left or right the "
                               "radar sees it. Aim until it reads 0.00 m, or use the Radar Offset it suggests. Car on, in Park, not engaged. "
                               "Display only: nothing is saved or sent.")
HW_RESET = "PreApHwReset"
HW_RESET_TITLE = "Pre-AP: Reset Hardware Settings"
HW_RESET_DESCRIPTION = ("Puts the pedal calibration, the pedal CAN bus and every Bosch radar setting (including Radar Offset and the donor "
                        "VIN) back to their defaults. Nothing else changes. Not available while engaged. Takes effect the next time the car starts.")
HW_RESET_CONFIRM = "Reset the pedal calibration, pedal CAN bus, all radar settings and the auto-detected AP1 retrofit stalk to their defaults?"
RADAR_READ_VIN_TITLE = "Pre-AP: Read Radar VIN"
RADAR_READ_VIN_DESCRIPTION = ("Reads the VIN stored in the retrofit radar (read only) and saves it as the donor VIN, used from the next car start. "
                              "Car on, in Park, not engaged.")
RADAR_DONOR_VIN = "TeslaRadarDonorVin"
RADAR_DONOR_VIN_TITLE = "Pre-AP: Donor VIN"
RADAR_DONOR_VIN_DESCRIPTION = ("The VIN the retrofit radar was learned to. Press to type it in; the panda shows the radar that VIN from the next car "
                               "start. Leave it empty to use this car's own VIN. Use this instead of Read Radar VIN when you already know the VIN, for "
                               "example a radar you VIN-learned yourself.")
RADAR_DONOR_VIN_PROMPT = "Donor VIN"
RADAR_DONOR_VIN_BAD = "A VIN is 17 letters or digits. Clear the box instead to use this car's own VIN."
TITLES = {LONG: "Disable openpilot Longitudinal Control",
          CLUSTER: "Tesla MCU2: Dash Cluster Integration",
          CSC_ON_IC: "CSC on IC",
          REGEN: "Tesla: Earlier, Gentler Regen Stops",
          SIDE_CHECK: "Tesla: Ignore Radar Cars to the Side (Experimental)",
          STOPPED_GATE: "Tesla: Brake for Stopped Cars the Radar Sees",
          X_LONG: "Tesla AP1 Model X: openpilot Longitudinal (Experimental)",
          AUTO_HEIGHT: "Tesla: Auto Height",
          DOUBLE_PULL: "Pre-AP: Double Pull to Engage Pedal Longitudinal",
          RADAR: "Pre-AP: Bosch Radar",
          RADAR_NOSECONE: "Pre-AP: Radar Behind Nosecone",
          IBOOSTER: "Pre-AP: iBooster Swap",
          AUTO_SPEED: "Pre AP Auto Speed",
          FROM_STOP: "Pre-AP: From-Stop Speed",
          RADAR_IGNORE_HW_FAIL: "Ignore Radar Hardware Fault (Pre-AP)",
          RADAR_FLIP: "Pre-AP: Flip Radar",
          TINKLA_BUDDY: "Pre-AP: Tinkla Buddy Instrument Cluster"}
# Pre-AP wording for the shared Disable row (AP1 keeps the stock text).
PREAP_LONG_TITLE = "Disable Pedal Longitudinal"
PREAP_LONG_DESCRIPTION = ("Turn on to disable Comma Pedal longitudinal (steering only). Leave it off so BogPilot can control your speed through a "
                          "detected, calibrated Comma Pedal. Takes effect the next time the car starts.")
PEDAL_STATUS_TITLE = "Comma Pedal"
PEDAL_STATUS_DESCRIPTION = ("Not detected: the car has not heard the pedal. Needs calibration: pedal heard, run Calibrate before "
                            "longitudinal. Recalibrate: the saved pedal scale is out of range, calibrate again. Calibrated: detected and calibrated.")
BUILD_TITLE = "Software"
BUILD_DESCRIPTION = ("The BogPilot version and the commit this build was made from. Quote both when reporting a problem.")
PANDA_FIRMWARE_TITLE = "Panda Firmware"
PANDA_FIRMWARE_DESCRIPTION = ("The firmware version the panda reported when the car last started. Quote it when reporting a problem. "
                              "Not reported yet: the panda has not answered since this build started.")
PANDA_FIRMWARE_UNKNOWN = "Not reported yet"
PEDAL_CALIBRATE_TITLE = "Calibrate Pedal"
PEDAL_CALIBRATE_DESCRIPTION = ("Guided calibration. Put the car in Park with the ignition on. Keep your foot off the accelerator and brake pedals, then follow the screen. "
                               "Cancel leaves the current calibration unchanged.")
DESCRIPTIONS = {
  LONG: AP1_DISABLE_LONG_DESCRIPTION,
  CLUSTER: ("Show openpilot information on the Tesla dash cluster (MCU2 cars with the Gen3 instrument cluster: AP1 and AP2 / AP2.5 "
           "Model S and Model X). Off leaves the cluster stock. Takes effect immediately."),
  CSC_ON_IC: ("On by default. While Curve Speed Control slows you for a curve, the set speed digit on the Tesla instrument cluster "
              "follows the curve speed down and back up. Turn this off to keep your normal set speed on that digit through curves. "
              "Display only: Curve Speed Control still slows the car the same way. Shown while Dash Cluster Integration is on. "
              "Takes effect within a second."),
  X_LONG: ("Not shown. On an AP1 Model X, Disable openpilot Longitudinal Control is the only longitudinal setting, as on the "
           "Model S; the car no longer reads this file."),
  AUTO_HEIGHT: ("Sets the air suspension height for you: once when you shift into Park, and once when you shift from Park into "
                "Drive, using the two heights below. The car's own location-based raise still works. Only while stopped and never "
                "while openpilot is engaged; tapping a height on the touchscreen cancels it. Shown only for an AP1 or AP2 / AP2.5 Model S or Model X with air suspension. "
                "Takes effect the next time the car starts."),
  SIDE_CHECK: ("Experimental, off by default. At 34 mph and up, a radar car more than about 8 ft to the side of the car the camera "
               "sees ahead is not used as your lead, so a car in the next lane does not slow you down. The camera's lead is used "
               "instead; nothing changes below 34 mph. AP1 and AP2 / AP2.5 Model S and Model X with openpilot longitudinal control. "
               "Takes effect the next time the car starts."),
  STOPPED_GATE: ("On by default. When the radar sees a stopped or nearly stopped car in your path and the camera sees something at the same distance, openpilot starts slowing even before the camera is sure it is a car: gently, at up to about 3.4 mph per second, until the camera agrees, then normally. It can slow you briefly for an overhead sign or a bridge. It only adds braking and never raises your set speed. Turn it off to go back to the camera deciding alone. AP1 and AP2 / AP2.5 Model S and Model X with openpilot longitudinal control. Takes effect the next time the car starts."),
  REGEN: "Start slowing gently (up to about 2 mph per second) for a slower car the radar sees. It only adds braking; following "
         "distance, emergency braking and cut-in response are unchanged. AP1 and AP2 / AP2.5 Model S and Model X, and Pre-AP, "
         "with openpilot longitudinal control. "
         "Takes effect the next time the planner starts (normally the next drive).",
  DOUBLE_PULL: "Hidden in this build: the saved setting is kept but not applied. A single pull engages steering only, and a "
               "double pull adds speed control. A pull or the brake while speed control is on goes back to steering only. "
               "Cancel (push the stalk away) ends everything.",
  RADAR: "Turn on only if a Tesla Bosch radar is fitted on the radar bus and the panda firmware supports it. Radar leads then feed "
         "pedal longitudinal and Human-Like Following. If the radar does not answer, openpilot will not engage and shows an alert. "
         "Takes effect the next time the car starts.",
  RADAR_NOSECONE: "Turn on if the radar is mounted behind the nosecone. Shown while Bosch Radar is on. "
                  "It no longer changes what the radar is told; Radar Donor Type does that. "
                  "Takes effect the next time the car starts.",
  IBOOSTER: "Turn on only if the car has an aftermarket iBooster fitted on the chassis bus. The brake bar on the driving screen "
            "then follows how far the brake pedal is pressed instead of showing full or empty. Display only. "
            "Takes effect the next time the car starts.",
  AUTO_SPEED: "Off: when you engage speed control, the set speed is your current speed, as NotAutopilot does, or the last set "
              "speed of this drive when you engage again; stalk up / down then change it. On: the Speed Limit Controller sets and changes the speed for you, as on AP1, using the posted limit "
              "and your offsets. With no posted limit it uses Experimental Mode's planned speed, capped by your set speed. "
              "Review the Speed Limit Controller settings before turning this on. "
              "Takes effect the next time the car starts.",
  FROM_STOP: "Off: engaging speed control while stopped keeps the last set speed of this drive (or 0 if there is none, as "
             "NotAutopilot does); the car stays stopped until you press the accelerator. On: engaging while stopped sets your "
             "AP1 Standstill Tap Speed instead. Experimental. Shown while Pre AP Auto Speed is off. "
             "Takes effect the next time the car starts.",
  RADAR_IGNORE_HW_FAIL: "Turn this on if the retrofit radar keeps showing Radar Error: Restart the Car even though the radar is "
                        "working. Openpilot can then engage and uses camera leads; radar points stay out of speed control and a "
                        "Radar not ready - using camera lead warning still shows. Other radar faults are unchanged. "
                        "Takes effect immediately.",
  RADAR_FLIP: "Turn on if the radar is mounted upside down, so objects on your left show on the right. Flips every radar track left to "
              "right. Shown while Bosch Radar is on. Takes effect the next time the car starts.",
  TINKLA_BUDDY: "For a Pre-AP Model S with an MCU1 screen and a Tinkla Buddy. When on, BogPilot sends the Autopilot display "
                "messages (driving state, set speed, speed limit, lane path, lead cars) on the chassis bus so the Tinkla Buddy can "
                "show them on the instrument cluster. Display only: it never steers, accelerates or brakes. Off by default. "
                "Takes effect the next time the car starts.",
}


def supported(cp):
  return (cp is not None and str(cp.carFingerprint) in (AP1, PREAP)
          and not getattr(cp, "dashcamOnly", True))


def is_ap2_car(cp):
  """AP2 / AP2.5 Model S or Model X picked in Car Selection (never a dashcam-only or unknown car)."""
  return cp is not None and str(cp.carFingerprint) in AP2_CARS and not getattr(cp, "dashcamOnly", True)


def is_x(cp):
  """Strictly detected AP1 Model X (never a dashcam-only or unknown car)."""
  return cp is not None and str(cp.carFingerprint) == AP1_X and not getattr(cp, "dashcamOnly", True)


def is_preap(cp):
  return supported(cp) and str(cp.carFingerprint) == PREAP


class VehicleSettings:
  """Reads/writes use the consumers themselves; every write rechecks live guards.

  cp and offroad are callables, deliberately not captured snapshots. A confirmation
  may outlive its car or offroad state. Optional paths are for isolated native tests.

  `offroad` is the edit gate. Since 0.9.7 onroad parity the UI passes onroad_policy.editor("vehicle_controls") (REBOOT
  class: editable while driving, then the reboot prompt), so it is True onroad too. `started`, when given, says the car
  is on: Disable openpilot Longitudinal Control is then staged (onroad_policy.stage) instead of written, because the
  planners read it live; it is applied when the car turns off or just before Reboot Now. read() shows the staged value.
  """
  def __init__(self, params, cp, offroad, file_dir=None, params_file=None, started=None, on_change=None):
    from opendbc.car.tesla_ap1 import toggles, regen_brake
    self.params, self.cp, self.offroad = params, cp, offroad
    self.started = started or (lambda: False)
    self.on_change = on_change or (lambda key: None)
    self.toggles, self.regen = toggles, regen_brake
    self.file_dir = Path(file_dir) if file_dir is not None else toggles.IC_INTEGRATION_DIR
    self.params_file = Path(params_file) if params_file is not None else toggles.DISABLE_OP_LONG_PATHS[1]
    self.cluster_path = self.file_dir / CLUSTER if file_dir is not None else toggles._ic_integration_path
    self.csc_on_ic_path = self.file_dir / CSC_ON_IC if file_dir is not None else toggles._csc_on_ic_path
    self.regen_path = self.file_dir / REGEN if file_dir is not None else regen_brake._regen_comfort_path
    self.x_long_path = self.file_dir / X_LONG if file_dir is not None else toggles._ap1x_op_long_path
    from opendbc.car.tesla_ap1 import ride_height
    self.ride_height = ride_height
    self.ah_path = self.file_dir / AUTO_HEIGHT if file_dir is not None else ride_height._enable_path
    self.park_height_path = self.file_dir / AUTO_HEIGHT_PARK if file_dir is not None else ride_height._height_path
    self.air_detected_path = self.file_dir / AIR_SUSPENSION_DETECTED if file_dir is not None else ride_height._detected_path
    self.drive_height_path = self.file_dir / AUTO_HEIGHT_DRIVE if file_dir is not None else ride_height._drive_height_path
    from opendbc.car.tesla_ap1 import lead_side_check
    self.side_check = lead_side_check
    self.side_check_path = self.file_dir / SIDE_CHECK if file_dir is not None else lead_side_check._side_check_path
    from openpilot.selfdrive.controls.lib import stopped_lead_gate
    self.stopped_gate = stopped_lead_gate
    self.stopped_gate_path = self.file_dir / STOPPED_GATE if file_dir is not None else stopped_lead_gate.STOPPED_LEAD_GATE_PATH
    self._custom_dir = file_dir is not None

  def visible(self, key):
    cp = self.cp()
    ap2 = is_ap2_car(cp)
    if key in (TRIM, TRIM_DETECTED):
      return supported(cp) or is_x(cp) or ap2  # AP1 S/X, AP2 S/X and Pre-AP
    if key == X_LONG:
      # Never shown: on the AP1 Model X, Disable openpilot Longitudinal Control is the single longitudinal row, as on the Model S.
      return False
    if key == LONG and (is_x(cp) or ap2):
      # AP1 Model X and AP2 S/X: the same Disable row as the Model S, so drivers can pick stock TACC with openpilot steering.
      return not getattr(cp, "alphaLongitudinalAvailable", False)
    if key == AUTO_HEIGHT:
      # AP1 and AP2 / AP2.5 Model S and Model X with air suspension (0x398, written by car state), and only when this build's
      # panda allows the 0x308 request. Pre-AP and unknown cars never see it.
      ap1_car = is_x(cp) or ap2 or (supported(cp) and not is_preap(cp))
      return (ap1_car and self.ride_height.PANDA_TX_SUPPORTED
              and self.ride_height.air_suspension_detected(path=self.air_detected_path))
    if key == CSC_ON_IC:
      # Nested under Dash Cluster Integration: offered only where that row is shown and switched on, and only while
      # openpilot longitudinal is on (CP.openpilotLongitudinalControl). Hidden when Disable openpilot Longitudinal Control
      # is on. Hiding it never writes it.
      op_long = cp is not None and bool(getattr(cp, "openpilotLongitudinalControl", False))
      return op_long and self.visible(CLUSTER) and self.read(CLUSTER)
    if key == AUTO_HEIGHT_PARK:
      return self.visible(AUTO_HEIGHT) and self.read(AUTO_HEIGHT)
    if key == AUTO_HEIGHT_DRIVE:
      # Also needs this build's panda to have the Drive-at-standstill rule.
      return self.visible(AUTO_HEIGHT) and self.read(AUTO_HEIGHT) and self.ride_height.PANDA_DRIVE_TX_SUPPORTED
    if key in (SIDE_CHECK, STOPPED_GATE):
      # AP1 and AP2 / AP2.5 Model S and Model X with openpilot longitudinal. Never Pre-AP.
      op_long = bool(getattr(cp, "openpilotLongitudinalControl", False))
      return op_long and (is_x(cp) or ap2 or (supported(cp) and not is_preap(cp)))
    if key == REGEN and (is_x(cp) or ap2):
      return bool(cp.openpilotLongitudinalControl)   # AP1 Model X and AP2 S/X: with openpilot longitudinal, as on the Model S
    if key == CLUSTER and (is_x(cp) or ap2):
      return True                      # AP1 Model X and AP2 S/X: the same cluster frames as the Model S, long on or off
    if not supported(cp):
      return False
    if key == LONG:
      # This consumer exists only for tesla_ap1 (AP1 and Pre-AP), not generic CP long support.
      return not getattr(cp, "alphaLongitudinalAvailable", False)
    if key == CLUSTER:
      return not is_preap(cp)          # AP1 cluster frames: Pre-AP never sends them
    if key == REGEN:
      return bool(cp.openpilotLongitudinalControl)   # AP1 Model S and Pre-AP (comfort regen v2); the AP1 Model X is handled above
    if key == DOUBLE_PULL:
      # Hidden (never an inert switch) while Always On Lateral is unavailable. The saved TeslaPreApDoublePull value is kept
      # and not applied; NAP-style double pull is always on (opendbc tesla_ap1/preap/engagement.py).
      from opendbc.car.tesla_ap1.preap import params as preap_params
      from openpilot.selfdrive.car import preap_aol
      if not (is_preap(cp) and bool(cp.openpilotLongitudinalControl)):
        return False
      preap_aol.install(cp)
      return preap_params.aol_available()
    if key == RADAR:
      return is_preap(cp)              # Pre-AP retrofit only; AP1 has its own radar and never shows the row
    if key == IBOOSTER:
      return is_preap(cp)              # Pre-AP swap only; AP1 cars have the factory iBooster (0x39D brake level)
    if key == AUTO_SPEED:
      return is_preap(cp) and bool(cp.openpilotLongitudinalControl)   # pedal longitudinal only; AP1 never shows the row
    if key == FROM_STOP:
      # pedal longitudinal only, and only while Pre AP Auto Speed is off (Auto Speed on always uses the from-stop speed)
      from opendbc.car.tesla_ap1.preap import params as preap_params
      return is_preap(cp) and bool(cp.openpilotLongitudinalControl) and not preap_params.get_bool(AUTO_SPEED)
    if key == RADAR_IGNORE_HW_FAIL:
      from opendbc.car.tesla_ap1.preap import params as preap_params
      # Pre-AP only, and only while Bosch Radar is on. Hidden while the car is unknown (no fingerprint yet).
      return is_preap(cp) and preap_params.get_bool(RADAR)
    if key == RADAR_NOSECONE:
      # Hidden: the radar position now comes from Radar Donor Type (NAP NAPRadarPosition), so this row has no effect.
      # The stored TeslaRadarBehindNosecone value is kept as is (not deleted or migrated); it still only sets flag 128.
      return False
    if key in (RADAR_READ_VIN, RADAR_DONOR_TYPE, RADAR_EPAS_TYPE, RADAR_DONOR_VIN, RADAR_FLIP, RADAR_OFFSET):
      from opendbc.car.tesla_ap1.preap import params as preap_params
      return is_preap(cp) and preap_params.get_bool(RADAR)
    if key in (BUILD_INFO, PANDA_FIRMWARE):
      return is_preap(cp)              # read-only support info: shown for every Pre-AP car, pedal longitudinal on or off
    if key in (PEDAL_STATUS, PEDAL_CALIBRATE, PEDAL_EMERGENCY):
      # Pedal rows matter only while pedal longitudinal is on for this car.
      return is_preap(cp) and bool(cp.openpilotLongitudinalControl)
    if key in (RADAR_TEST, RADAR_CALIBRATE):
      from opendbc.car.tesla_ap1.preap import params as preap_params
      return is_preap(cp) and preap_params.get_bool(RADAR)       # the screens read the Bosch radar: shown while it is on
    if key == HW_RESET:
      return is_preap(cp)
    if key == TINKLA_BUDDY:
      return is_preap(cp)              # Pre-AP MCU1 cars with a Tinkla Buddy; AP1 has its own cluster frames
    return False

  def enabled(self, key):
    if key == PEDAL_CALIBRATE:
      return self.visible(key) and self.calibrate_allowed()
    if key == PEDAL_EMERGENCY:
      return self.visible(key)         # a safety stop: never behind the edit gate, works while driving (NAP Emergency Disable)
    if key in (RADAR_TEST, RADAR_CALIBRATE):
      return self.visible(key)         # the tap says why when the car is not parked (radar_screen_blocked)
    if key == HW_RESET:
      return self.visible(key) and bool(self.offroad()) and not self.engaged()
    if key == TRIM_DETECTED:
      return False                     # read-only line
    return self.visible(key) and bool(self.offroad())

  # ---- Auto Height heights (opendbc tesla_ap1/ride_height.py), read at each shift into Park / from Park into Drive ----
  def _very_low(self):
    """Very Low is offered only on a detected (or selected) AP1 Model X, and only once the panda allows it."""
    return self.ride_height.very_low_offered(is_x(self.cp()) or (is_ap2_car(self.cp()) and str(self.cp().carFingerprint) == 'TESLA_AP2_MODELX'))

  def park_description(self):
    return AUTO_HEIGHT_PARK_DESCRIPTION_X if self._very_low() else AUTO_HEIGHT_PARK_DESCRIPTION

  def drive_description(self):
    return AUTO_HEIGHT_DRIVE_DESCRIPTION_X if self._very_low() else AUTO_HEIGHT_DRIVE_DESCRIPTION

  def park_height(self):
    return self.ride_height.shown_height(self.ride_height.height(path=self.park_height_path), is_x(self.cp()) or (is_ap2_car(self.cp()) and str(self.cp().carFingerprint) == 'TESLA_AP2_MODELX'))

  def park_height_text(self):
    return self.ride_height.HEIGHT_LABELS[self.park_height()]

  def next_park_height(self):
    """Pressed: the next choice this build's panda allows in Park (Low -> Medium -> High -> Very High -> None -> Low; the Model X
    adds Very Low before Low). Refused unless shown and the edit gate allows. Returns the stored value ("none" for None) or None
    when refused."""
    if not self.enabled(AUTO_HEIGHT_PARK):
      return None
    return self._step_height(self.ride_height.park_choices(is_x(self.cp()) or (is_ap2_car(self.cp()) and str(self.cp().carFingerprint) == 'TESLA_AP2_MODELX')), self.park_height(), self.ride_height.set_height,
                             self.park_height_path, AUTO_HEIGHT_PARK)

  def drive_height(self):
    return self.ride_height.shown_height(self.ride_height.drive_height(path=self.drive_height_path), is_x(self.cp()))

  def drive_height_text(self):
    return self.ride_height.HEIGHT_LABELS[self.drive_height()]

  def next_drive_height(self):
    """Pressed: Low -> Medium -> High -> Very High -> None -> Low (the Model X adds Very Low before Low). Refused unless shown
    and the edit gate allows."""
    if not self.enabled(AUTO_HEIGHT_DRIVE):
      return None
    return self._step_height(self.ride_height.drive_choices(is_x(self.cp())), self.drive_height(), self.ride_height.set_drive_height,
                             self.drive_height_path, AUTO_HEIGHT_DRIVE)

  def _step_height(self, choices, current, setter, path, key):
    if not choices:
      return None
    value = choices[(choices.index(current) + 1) % len(choices)] if current in choices else choices[0]
    setter(value, path=path)
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    onroad_policy.notify_change(self.on_change, key, current, value)
    return value

  # ---- Trim (opendbc tesla_ap1/trims.py): one picker, filtered by what CAN detected; read once at car start ----
  def _trims(self):
    from opendbc.car.tesla_ap1 import trims
    return trims

  def trim_path(self):
    return self.file_dir / TRIM if getattr(self, "_custom_dir", False) else self._trims()._trim_path

  def detected_path(self):
    return self.file_dir / TRIM_DETECTED if getattr(self, "_custom_dir", False) else self._trims()._detected_path

  def trim_fingerprint(self):
    cp = self.cp()
    return str(cp.carFingerprint) if (supported(cp) or is_x(cp) or is_ap2_car(cp)) else ""

  def detection(self):
    return self._trims().read_detected(path=self.detected_path())

  def trim(self):
    try:
      stored = self.trim_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
      stored = ""
    return self._trims().read_trim(stored)

  def trim_keys(self):
    return self._trims().picker_keys(self.trim_fingerprint(), self._det_for_car(), self.trim())

  def _det_for_car(self):
    trims = self._trims()
    det = self.detection()
    chassis = trims.chassis_of(self.trim_fingerprint())
    return det if det.chassis == chassis else trims.Detected(chassis)

  def trim_mismatch(self):
    trims = self._trims()
    t = trims.TRIM_BY_KEY.get(self.trim())
    return t is not None and not trims.consistent(t, self._det_for_car())

  def trim_text(self):
    label = self._trims().trim_label(self.trim())
    return f"{label} ({TRIM_MISMATCH})" if self.trim_mismatch() else label

  def detected_text(self):
    return self._trims().detected_text(self._det_for_car(), self.trim_fingerprint())

  def step_trim(self, steps):
    """Pressed - (steps=-1) or + (steps=+1): the previous / next trim in the filtered list, clamped (no wrap). Refused unless
    visible and the edit gate allows. Returns the stored key or None. Read when the car starts (reboot-prompt class)."""
    if not self.enabled(TRIM):
      return None
    keys = self.trim_keys()
    cur = self.trim()
    i = keys.index(cur) if cur in keys else 0
    key = keys[max(0, min(len(keys) - 1, i + int(steps)))]
    if key == cur:
      return key
    self._trims().write_trim(key, path=self.trim_path())
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    onroad_policy.notify_change(self.on_change, TRIM, cur, key)
    return key

  # ---- Pre-AP Donor VIN typed by hand (opendbc tesla_ap1/preap/radar_donor.py) ----
  def set_donor_vin(self, text):
    """Save a hand-typed donor VIN. Returns None on success, or the reason it was refused.

    Empty / separators only clears it (empty = 17 spaces = this car, no substitution). Anything else must normalize to a
    17-character VIN, the same check the 0x560 stream applies, so a half-typed VIN can never reach the radar. Gated like
    Radar Donor Type (the edit gate; while the car is on that is the reboot-prompt class): the value is read once when
    the car starts, so a change made while driving applies at the next start. The VIN itself is never logged or returned
    in a reason string.
    """
    if not self.enabled(RADAR_DONOR_VIN):
      return "Turn on Bosch Radar first." if not self.visible(RADAR_DONOR_VIN) else "Turn the car off first."
    from opendbc.car.tesla_ap1.preap import params as preap_params
    from opendbc.car.tesla_ap1.preap.radar_donor import normalize_radar_donor_vin
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    old = self.donor_vin_stored()
    raw = "" if text is None else str(text)
    if not any(ch.isalnum() for ch in raw):
      preap_params.set_str(preap_params.PreApParamKeys.RADAR_DONOR_VIN, "")
      onroad_policy.notify_change(self.on_change, RADAR_DONOR_VIN, old, "")
      return None
    vin = normalize_radar_donor_vin(raw)
    if not vin:
      return RADAR_DONOR_VIN_BAD
    preap_params.set_str(preap_params.PreApParamKeys.RADAR_DONOR_VIN, vin)
    onroad_policy.notify_change(self.on_change, RADAR_DONOR_VIN, old, vin)
    return None

  def donor_vin_stored(self):
    """The saved donor VIN as stored, or "" — the starting text for the keyboard. Device UI only."""
    from opendbc.car.tesla_ap1.preap import params as preap_params
    from opendbc.car.tesla_ap1.preap.radar_donor import normalize_radar_donor_vin
    return normalize_radar_donor_vin(preap_params.get_str(preap_params.PreApParamKeys.RADAR_DONOR_VIN))

  # ---- Pre-AP Read Radar VIN (opendbc tesla_ap1/preap/radar_vin_read.py) ----
  def read_vin_blocked(self, started, engaged):
    """Why the button cannot start a read now, or None. Started = car on (the reader runs in card)."""
    if not self.visible(RADAR_READ_VIN):
      return "Turn on Bosch Radar first."
    if engaged:
      return "Disengage first."
    if not started:
      return "Turn the car on (in Park) first."
    return None

  def request_read_vin(self, started, engaged):
    reason = self.read_vin_blocked(started, engaged)
    if reason is None:
      from opendbc.car.tesla_ap1.preap import params as preap_params
      preap_params.set_str(preap_params.PreApParamKeys.RADAR_VIN_READ_STATUS, "")
      preap_params.set_bool(preap_params.PreApParamKeys.RADAR_READ_VIN, True)
    return reason

  def read_vin_status(self):
    from opendbc.car.tesla_ap1.preap import params as preap_params
    if preap_params.get_bool(preap_params.PreApParamKeys.RADAR_READ_VIN):
      return "READING"
    status = preap_params.get_str(preap_params.PreApParamKeys.RADAR_VIN_READ_STATUS).strip()
    return status[:24].upper() if status else "READ"

  # ---- Pre-AP Radar Donor Type (NAP NAPRadarPosition): 0 / 1 / 2, read once at car start (edit gate: self.offroad) ----
  def donor_type(self):
    from opendbc.car.tesla_ap1.preap import params as preap_params
    return preap_params.radar_donor_type()

  def donor_type_text(self):
    return RADAR_DONOR_TYPE_NAMES[self.donor_type()]

  def next_donor_type(self):
    """Pressed: the next type (0 -> 1 -> 2 -> 0). Refused unless visible and the edit gate allows. Returns the stored value or None."""
    if not self.enabled(RADAR_DONOR_TYPE):
      return None
    from opendbc.car.tesla_ap1.preap import params as preap_params
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    old = self.donor_type()
    value = (old + 1) % 3
    preap_params.set_int(preap_params.PreApParamKeys.RADAR_DONOR_TYPE, value)
    onroad_policy.notify_change(self.on_change, RADAR_DONOR_TYPE, old, value)
    return value

  # ---- Pre-AP Radar EPAS Type (NAP NAPRadarEpasType): 0..4 from the row, no wrap, read once at car start (edit gate: self.offroad) ----
  def epas_type(self):
    from opendbc.car.tesla_ap1.preap import params as preap_params
    return preap_params.radar_epas_type()

  def epas_type_text(self):
    return RADAR_EPAS_TYPE_NAMES[self.epas_type()]

  def step_epas_type(self, steps):
    """Pressed - (steps=-1) or + (steps=+1): one type, clamped to 0..4 (no wrap). Refused unless visible and the edit gate allows.
    Returns the stored value or None. Read once when the car starts (the reboot-prompt class, as Radar Donor Type)."""
    if not self.enabled(RADAR_EPAS_TYPE):
      return None
    from opendbc.car.tesla_ap1.preap import params as preap_params
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    old = self.epas_type()
    value = preap_params.clamp_radar_epas_type(old + int(steps))
    preap_params.set_int(preap_params.PreApParamKeys.RADAR_EPAS_TYPE, value)
    onroad_policy.notify_change(self.on_change, RADAR_EPAS_TYPE, old, value)
    return value

  # ---- Pre-AP Radar Offset (Tinkla TinklaRadarOffset): -1.00 .. 1.00 m in 0.05 steps from the row, default 0, read at car start ----
  def radar_offset(self):
    from opendbc.car.tesla_ap1.preap import params as preap_params
    return round(preap_params.radar_offset_m(), 2)

  def radar_offset_text(self):
    """Two decimals and the unit, e.g. 0.25 m, -0.05 m (ASCII minus), 0.00 m."""
    value = self.radar_offset()
    return f"{abs(value):.2f} m" if value == 0 else f"{RADAR_OFFSET_MINUS if value < 0 else ''}{abs(value):.2f} m"

  def step_radar_offset(self, steps):
    """Pressed - (steps=-1) or + (steps=+1): move by 0.01 m, clamped to -1.00..1.00 (no wrap), kept on whole hundredths.
    Refused unless visible and the edit gate allows. Returns the stored value or None."""
    if not self.enabled(RADAR_OFFSET):
      return None
    from opendbc.car.tesla_ap1.preap import params as preap_params
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    old = self.radar_offset()
    limit = int(round(preap_params.RADAR_OFFSET_LIMIT_M * 100))
    cents = max(-limit, min(limit, int(round(old * 100)) + int(steps)))
    value = cents / 100
    preap_params.set_float(preap_params.PreApParamKeys.RADAR_OFFSET, value)
    onroad_policy.notify_change(self.on_change, RADAR_OFFSET, old, value)
    return value

  def donor_vin_text(self):
    """Device UI only: the saved donor VIN, or Not set. Kept out of log text."""
    from opendbc.car.tesla_ap1.preap import params as preap_params
    from opendbc.car.tesla_ap1.preap.radar_donor import normalize_radar_donor_vin
    vin = normalize_radar_donor_vin(preap_params.get_str(preap_params.PreApParamKeys.RADAR_DONOR_VIN))
    return vin or "Not set"

  # ---- Pre-AP Pedal Emergency Disable (NAP Emergency Disable): works while driving, needs a restart for the flag ----
  def emergency_disable_pedal(self):
    """Clear the pedal calibration (the live stop) and turn Disable Pedal Longitudinal on (staged while the car is on, as the
    row itself does). Returns None on success or the reason it was refused / what did not finish. Never behind the edit gate."""
    if not self.enabled(PEDAL_EMERGENCY):
      return "Pedal longitudinal is not on for this car."
    from opendbc.car.tesla_ap1.preap.hw_tools import clear_pedal_calibration
    clear_pedal_calibration()                       # first: pedal_long_allowed() is False from the next params refresh
    try:
      flagged = self._write_long(True)
    except Exception:
      flagged = False
    self.on_change(PEDAL_EMERGENCY)                 # reboot prompt while the car is on
    return None if flagged else PEDAL_EMERGENCY_FLAG_FAILED

  # ---- Pre-AP Reset Hardware Settings (NAP Reset to Defaults, pedal / radar / offset only) ----
  def hw_reset_defaults(self):
    from opendbc.car.tesla_ap1.preap.hw_tools import hw_reset_defaults
    return hw_reset_defaults()

  def write_hw_default(self, key, value):
    """The reset writer: refuses a key outside the table, and refuses while engaged or locked (rechecked at every write)."""
    if not self.enabled(HW_RESET):
      raise PermissionError("Reset Hardware Settings is locked now")
    from opendbc.car.tesla_ap1.preap.hw_tools import write_default
    write_default(key, value)

  def finish_hw_reset(self):
    from opendbc.car.tesla_ap1.preap import hw_tools
    hw_tools.clear_calibration_runtime()            # a calibration that was running is cancelled
    self.on_change(HW_RESET)

  # ---- Pre-AP Test Radar / Calibrate Radar (preap_radar_tools.py) ----
  def radar_screen_blocked(self, started, engaged):
    """Why a radar screen cannot open now, or None. Parked only: Bosch Radar on, car on in Park, not engaged."""
    from openpilot.selfdrive.ui.bogpilot import preap_radar_tools as tools
    return tools.blocked_reason(self.visible(RADAR_TEST), bool(started), bool(engaged), self.moving()) or None

  # ---- Pre-AP pedal rows ----
  def calibrate_allowed(self):
    """Parked (or offroad with the pedal still heard). Moving blocks it; an unheard pedal blocks it with a message."""
    from openpilot.selfdrive.ui.bogpilot import preap_pedal_cal as cal
    return not cal.blocked_reason(cal.read_snapshot(self.wall()).live, self.moving())

  def wall(self):
    import time
    return getattr(self, "wall_fn", time.time)()

  def moving(self):
    mv = getattr(self, "moving_fn", None)
    return bool(mv()) if mv is not None else False

  def engaged(self):
    """openpilot engaged (fails closed: an engaged_fn that raises counts as engaged). No engaged_fn = not engaged."""
    eng = getattr(self, "engaged_fn", None)
    if eng is None:
      return False
    try:
      return bool(eng())
    except Exception:
      return True

  def pedal_status(self):
    from openpilot.selfdrive.ui.bogpilot import preap_pedal_cal as cal
    return cal.status_text(cal.read_snapshot(self.wall()))

  def build_text(self):
    """"<version> (<commit>)" of the running build; "+ local edits" when the tree was modified; "unknown" if it cannot be read."""
    cached = getattr(self, "_build_text", None)
    if cached is None:
      try:
        from openpilot.common.version import get_build_metadata
        meta = get_build_metadata().openpilot
        cached = f"{meta.version} ({str(meta.git_commit)[:9]})" + (" + local edits" if getattr(meta, "is_dirty", False) else "")
      except Exception:
        cached = "unknown"
      self._build_text = cached
    return cached

  def panda_firmware_text(self):
    from opendbc.car.tesla_ap1.preap import params as preap_params
    return preap_params.get_str(preap_params.PreApParamKeys.PANDA_FIRMWARE) or PANDA_FIRMWARE_UNKNOWN

  def title(self, key):
    return PREAP_LONG_TITLE if (key == LONG and is_preap(self.cp())) else TITLES[key]

  def description(self, key):
    if key == LONG and is_preap(self.cp()):
      return PREAP_LONG_DESCRIPTION
    if key == LONG and is_x(self.cp()):
      return X_DISABLE_LONG_DESCRIPTION
    return DESCRIPTIONS[key]

  def read(self, key):
    if key == LONG:
      from openpilot.selfdrive.ui.bogpilot import onroad_policy
      staged = onroad_policy.pending(LONG)
      if staged is not None:
        return bool(staged)
      x = is_x(self.cp())
      staged_x = onroad_policy.pending(X_LONG) if x else None
      if staged_x is not None:
        return not bool(staged_x)                          # an older queued Model X row change: shown as this row
      return self.toggles.disable_openpilot_long(paths=(self.file_dir / LONG, self.params_file))
    if key in (DOUBLE_PULL, RADAR, RADAR_NOSECONE, IBOOSTER, RADAR_IGNORE_HW_FAIL, RADAR_FLIP, AUTO_SPEED, FROM_STOP):
      from opendbc.car.tesla_ap1.preap import params as preap_params
      return preap_params.get_bool(key)
    if key == TINKLA_BUDDY:
      from opendbc.car.tesla_ap1.preap.buddy_hud import tinkla_buddy_enabled
      return tinkla_buddy_enabled(PREAP, path=self.file_dir / TINKLA_BUDDY)   # default off
    if key == AUTO_HEIGHT:
      return self.ride_height.enabled(path=self.ah_path)           # default off; a saved LowerOnPark carries over
    if key == SIDE_CHECK:
      return self.side_check.side_check_enabled(path=self.side_check_path)    # default off
    if key == CSC_ON_IC:
      return self.toggles.csc_on_ic(path=self.csc_on_ic_path)                 # default on
    if key == STOPPED_GATE:
      # default on; the row is only shown for the AP1 Model S / X with openpilot longitudinal, so read it as that car
      return self.stopped_gate.stopped_lead_gate_enabled("TESLA_AP1_MODELS", True, path=self.stopped_gate_path)
    if key == X_LONG:
      from openpilot.selfdrive.ui.bogpilot import onroad_policy
      staged = onroad_policy.pending(X_LONG)
      if staged is not None and is_x(self.cp()):
        return bool(staged)                                    # queued while driving: show what the car will start with
      try:
        stored = self.x_long_path.read_text(encoding="utf-8", errors="replace")
      except OSError:
        stored = ""
      return self.toggles.ap1x_op_long(AP1_X if is_x(self.cp()) else "", stored=stored)   # default on (X only)
    # Missing/unreadable files have the consumer's default-on semantics.
    path = self.cluster_path if key == CLUSTER else self.regen_path
    try:
      stored = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
      stored = ""
    if key == CLUSTER:
      cp = self.cp()
      fp = str(cp.carFingerprint) if (supported(cp) or is_x(cp) or is_ap2_car(cp)) else ""
      return self.toggles.enable_ic_integration(fp, stored=stored)
    if key == REGEN:
      cp = self.cp()
      fp = str(cp.carFingerprint) if (supported(cp) or is_x(cp) or is_ap2_car(cp)) else ""
      return self.regen.regen_comfort_brake_enabled(fp, stored=stored)
    raise KeyError(key)

  def write(self, key, state):
    if not self.enabled(key):
      return False
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    old = self.read(key)
    state = bool(state)
    if key in (DOUBLE_PULL, RADAR, RADAR_NOSECONE, IBOOSTER, RADAR_IGNORE_HW_FAIL, RADAR_FLIP, AUTO_SPEED, FROM_STOP):
      from opendbc.car.tesla_ap1.preap import params as preap_params
      preap_params.set_bool(key, state)
      onroad_policy.notify_change(self.on_change, key, old, state)
      return True
    if key == LONG:
      done = self._write_long(state)
      if done:
        onroad_policy.notify_change(self.on_change, key, old, state)
      return done
    elif key == AUTO_HEIGHT:
      self.ride_height.set_enabled(state, path=self.ah_path)
    elif key == X_LONG:
      self.toggles.set_ap1x_op_long(state, path=self.x_long_path)
    elif key == CLUSTER:
      self.toggles.set_enable_ic_integration(state, path=self.cluster_path)
    elif key == CSC_ON_IC:
      self.toggles.set_csc_on_ic(state, path=self.csc_on_ic_path)
    elif key == REGEN:
      self.regen.set_regen_comfort_brake(state, path=self.regen_path)
    elif key == SIDE_CHECK:
      self.side_check.set_side_check(state, path=self.side_check_path)
    elif key == STOPPED_GATE:
      self.stopped_gate.set_stopped_lead_gate(state, path=self.stopped_gate_path)
    elif key == TINKLA_BUDDY:
      from opendbc.car.tesla_ap1.preap.buddy_hud import set_tinkla_buddy
      set_tinkla_buddy(state, path=self.file_dir / TINKLA_BUDDY)
    onroad_policy.notify_change(self.on_change, key, old, state)
    return True


  def _write_long(self, state):
    """Disable Longitudinal: staged while the car is on (the planners read it live, it must not flip mid-drive; applied with the
    car off), otherwise the normal write. No visibility / edit-gate check here: callers do their own. Returns True when stored."""
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    state = bool(state)
    x = is_x(self.cp())
    if self.started():
      done = bool(onroad_policy.stage(LONG, state))
      if done and x:
        onroad_policy.clear_pending(X_LONG)              # this row replaces any older queued Model X row change
      return done
    onroad_policy.clear_pending(LONG)
    if x:
      onroad_policy.clear_pending(X_LONG)
    # Existing override has priority over Params. Do not create a new override.
    self.params.put_bool(LONG, state, block=True)
    override = self.file_dir / LONG
    if override.is_file():
      override.write_text("1" if state else "0")
    if x:
      # A choice made on this row is final: the once-only Model X migration (bogpilot_ap1_profile.force_ap1x_op_long_on_once)
      # must never clear it later, even where it has not run yet, and an old AP1XOpenpilotLong value must never be carried over
      # on top of it (merge_ap1x_long_into_disable), so the retired file is removed.
      from openpilot.common.bogpilot_ap1_profile import mark_ap1x_long_force_done
      mark_ap1x_long_force_done(self.file_dir)
      try:
        self.x_long_path.unlink()
      except OSError:
        pass
    return True


def apply_staged_x_long(value) -> bool:
  """onroad_policy applier for a Model X row change queued by an older build (the row is now hidden): applied as the single
  Disable row with the car off (value On = Disable off). Only while the persisted car is still an AP1 Model X."""
  from openpilot.common.params import Params
  from openpilot.selfdrive.ui.ui_state import ui_state
  if not is_x(ui_state.CP):
    return False
  return VehicleSettings(Params(), lambda: ui_state.CP, lambda: True).write(LONG, not bool(value))


def apply_staged_long(value) -> bool:
  """onroad_policy applier for a Disable Longitudinal change staged while the car was on: the normal offroad write
  (Params plus an existing override file), re-checked against the persisted car (refused if it no longer has the row)."""
  from openpilot.common.params import Params
  from openpilot.selfdrive.ui.ui_state import ui_state
  return VehicleSettings(Params(), lambda: ui_state.CP, lambda: True).write(LONG, bool(value))


def _safe(fn):
  try:
    return bool(fn())
  except Exception:
    return False


def create_vehicle_settings_layout(params=None):
  """Lazy UI factory for historical BogPilot -> Vehicle Settings navigation.

  Parent owns the navigation/back button and separate Vehicle Info submenu.
  No top-level settings wiring is changed by this lane.
  """
  from openpilot.common.params import Params
  from openpilot.selfdrive.ui.ui_state import ui_state
  from openpilot.system.ui.lib.application import gui_app
  from openpilot.system.ui.lib.multilang import tr
  from openpilot.system.ui.widgets import DialogResult, Widget
  from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog, alert_dialog
  from openpilot.system.ui.widgets.keyboard import Keyboard
  from openpilot.system.ui.widgets.list_view import toggle_item
  from openpilot.system.ui.widgets.scroller_tici import Scroller
  from openpilot.selfdrive.ui.bogpilot.toggle_help import attach_help
  from openpilot.system.ui.widgets.list_view import button_item, text_item
  from openpilot.selfdrive.ui.bogpilot.gated_actions import gated_value_step_item, reset_section_item
  from openpilot.selfdrive.ui.bogpilot import preap_pedal_cal as cal
  from openpilot.selfdrive.ui.bogpilot import onroad_policy

  class VehicleSettingsLayout(Widget):
    def __init__(self):
      super().__init__()
      # REBOOT class (0.9.7 Vehicles panel): editable while driving; the first change while the car is on shows the
      # reboot prompt, and Disable Longitudinal is staged until the car is off. Calibrate / Read VIN keep their own
      # parked / not-engaged gates.
      self.model = VehicleSettings(params if params is not None else Params(), lambda: ui_state.CP,
                                   onroad_policy.editor("vehicle_controls"), started=onroad_policy.is_started,
                                   on_change=onroad_policy.on_change("vehicle_controls"))
      # Speed and gear, not carState.standstill: on Pre-AP that is the DI cruise standstill state (see cal.car_moving).
      self.model.moving_fn = lambda: cal.car_state_moving(ui_state.started, ui_state.sm["carState"])
      self.model.engaged_fn = lambda: ui_state.engaged
      self._status_cache = (0.0, "")
      self.rows = {key: toggle_item(lambda k=key: tr(self.model.title(k)), lambda k=key: tr(self.model.description(k)), False,
                                   callback=lambda state, k=key: self.set_value(k, state),
                                   enabled=lambda k=key: self.model.enabled(k)) for key in TITLES}
      for key, row in self.rows.items():
        attach_help(row, key)
      # Pre-AP pedal rows: a live status (refreshed every frame from the car's published state) and the guided Calibrate button.
      self.status_row = text_item(lambda: tr(PEDAL_STATUS_TITLE), lambda: tr(self._status()), lambda: tr(PEDAL_STATUS_DESCRIPTION))
      self.calibrate_row = button_item(lambda: tr(PEDAL_CALIBRATE_TITLE), lambda: tr("CALIBRATE"), lambda: tr(PEDAL_CALIBRATE_DESCRIPTION),
                                       callback=self.start_calibration, enabled=lambda: self.model.enabled(PEDAL_CALIBRATE))
      self.build_row = text_item(lambda: tr(BUILD_TITLE), lambda: self.model.build_text(), lambda: tr(BUILD_DESCRIPTION))
      self.panda_row = text_item(lambda: tr(PANDA_FIRMWARE_TITLE), lambda: self._panda_firmware(), lambda: tr(PANDA_FIRMWARE_DESCRIPTION))
      attach_help(self.build_row, BUILD_INFO)
      attach_help(self.panda_row, PANDA_FIRMWARE)
      attach_help(self.status_row, PEDAL_STATUS)
      attach_help(self.calibrate_row, PEDAL_CALIBRATE)
      self.rows[PEDAL_STATUS] = self.status_row
      self.rows[PEDAL_CALIBRATE] = self.calibrate_row
      # Emergency Disable: one tap, a confirm, works while driving (NAP Emergency Disable). Red slider on the comma 4 ("clear").
      self.emergency_row = button_item(lambda: tr(PEDAL_EMERGENCY_TITLE), lambda: tr("DISABLE"), lambda: tr(PEDAL_EMERGENCY_DESCRIPTION),
                                       callback=self.start_emergency_disable, enabled=lambda: self.model.enabled(PEDAL_EMERGENCY))
      attach_help(self.emergency_row, PEDAL_EMERGENCY)
      self.rows[PEDAL_EMERGENCY] = self.emergency_row
      self.rows[BUILD_INFO] = self.build_row
      self.rows[PANDA_FIRMWARE] = self.panda_row
      self.read_vin_row = button_item(lambda: tr(RADAR_READ_VIN_TITLE), lambda: tr(self.model.read_vin_status()),
                                      lambda: tr(RADAR_READ_VIN_DESCRIPTION) + " " + tr("Donor VIN:") + " " + self.model.donor_vin_text(),
                                      callback=self.start_read_vin, enabled=lambda: self.model.visible(RADAR_READ_VIN))
      attach_help(self.read_vin_row, RADAR_READ_VIN, extra=lambda: tr("Donor VIN:") + " " + self.model.donor_vin_text())
      self.rows[RADAR_READ_VIN] = self.read_vin_row
      self.donor_type_row = button_item(lambda: tr(RADAR_DONOR_TYPE_TITLE), lambda: tr(self.model.donor_type_text()).upper(),
                                        lambda: tr(RADAR_DONOR_TYPE_DESCRIPTION),
                                        callback=self.model.next_donor_type, enabled=lambda: self.model.enabled(RADAR_DONOR_TYPE))
      attach_help(self.donor_type_row, RADAR_DONOR_TYPE)
      self.rows[RADAR_DONOR_TYPE] = self.donor_type_row
      # Radar EPAS Type: the shared [-] [value] [+] stepper (Alert Volume rows), right under Radar Donor Type.
      self.epas_type_row = gated_value_step_item(lambda: tr(RADAR_EPAS_TYPE_TITLE), lambda: tr(RADAR_EPAS_TYPE_DESCRIPTION),
                                                 lambda: tr(self.model.epas_type_text()),
                                                 on_minus=lambda: self.model.step_epas_type(-1),
                                                 on_plus=lambda: self.model.step_epas_type(1),
                                                 minus=RADAR_OFFSET_MINUS, plus=RADAR_OFFSET_PLUS, selected_index=1,
                                                 button_width=RADAR_EPAS_TYPE_BUTTON_WIDTHS[0],
                                                 button_widths=RADAR_EPAS_TYPE_BUTTON_WIDTHS,
                                                 enabled=lambda: self.model.enabled(RADAR_EPAS_TYPE),
                                                 default_text=RADAR_EPAS_TYPE_NAMES[0], is_default=lambda: self.model.epas_type() == 0,
                                                 translate=tr)
      attach_help(self.epas_type_row, RADAR_EPAS_TYPE)
      self.rows[RADAR_EPAS_TYPE] = self.epas_type_row
      # Donor VIN typed by hand. The action text is the saved VIN (device only), so the row shows at a glance
      # what the radar will be told without opening the help.
      self.donor_vin_row = button_item(lambda: tr(RADAR_DONOR_VIN_TITLE), lambda: self.model.donor_vin_text().upper(),
                                       lambda: tr(RADAR_DONOR_VIN_DESCRIPTION),
                                       callback=self.edit_donor_vin, enabled=lambda: self.model.enabled(RADAR_DONOR_VIN))
      attach_help(self.donor_vin_row, RADAR_DONOR_VIN)
      self.rows[RADAR_DONOR_VIN] = self.donor_vin_row
      self.rows[RADAR_FLIP] = self.rows.pop(RADAR_FLIP)       # Flip Radar and Radar Offset sit right under Radar Donor Type
      # Same shared [-] [value] [+] row as the Alert Volume rows (gated_actions.gated_value_step_item, phase2_sounds.py).
      self.offset_row = gated_value_step_item(lambda: tr(RADAR_OFFSET_TITLE), lambda: tr(RADAR_OFFSET_DESCRIPTION),
                                              lambda: self.model.radar_offset_text(),
                                              on_minus=lambda: self.model.step_radar_offset(-1),
                                              on_plus=lambda: self.model.step_radar_offset(1),
                                              minus=RADAR_OFFSET_MINUS, plus=RADAR_OFFSET_PLUS, selected_index=1, button_width=150,
                                              enabled=lambda: self.model.enabled(RADAR_OFFSET),
                                              default_text="0.00 m", is_default=lambda: self.model.radar_offset() == 0.0,
                                              translate=tr)
      attach_help(self.offset_row, RADAR_OFFSET)
      self.rows[RADAR_OFFSET] = self.offset_row
      # Parked-only radar screens (preap_radar_tools.py). Tapping while the car is not parked says why instead of opening.
      self.radar_test_row = button_item(lambda: tr(RADAR_TEST_TITLE), lambda: tr("OPEN"), lambda: tr(RADAR_TEST_DESCRIPTION),
                                        callback=lambda: self.open_radar_tool("test"), enabled=lambda: self.model.enabled(RADAR_TEST))
      attach_help(self.radar_test_row, RADAR_TEST)
      self.rows[RADAR_TEST] = self.radar_test_row
      self.radar_cal_row = button_item(lambda: tr(RADAR_CALIBRATE_TITLE), lambda: tr("OPEN"), lambda: tr(RADAR_CALIBRATE_DESCRIPTION),
                                       callback=lambda: self.open_radar_tool("calibrate"), enabled=lambda: self.model.enabled(RADAR_CALIBRATE))
      attach_help(self.radar_cal_row, RADAR_CALIBRATE)
      self.rows[RADAR_CALIBRATE] = self.radar_cal_row
      # Reset Hardware Settings: pedal calibration / bus and the radar settings only. Asks first; locked while engaged.
      self.reset_row = reset_section_item(self.model.hw_reset_defaults, self.model.write_hw_default, title=lambda: tr(HW_RESET_TITLE),
                                          description=lambda: tr(HW_RESET_DESCRIPTION), enabled=lambda: self.model.enabled(HW_RESET),
                                          confirm_text=tr(HW_RESET_CONFIRM), on_done=self.model.finish_hw_reset)
      attach_help(self.reset_row, HW_RESET)
      self.rows[HW_RESET] = self.reset_row
      # Trim: a read-only Detected line, then the shared [-] [value] [+] stepper (Alert Volume rows). First on the page.
      self.detected_row = text_item(lambda: tr(TRIM_DETECTED_TITLE), lambda: tr(self.model.detected_text()),
                                    lambda: tr(TRIM_DETECTED_DESCRIPTION))
      attach_help(self.detected_row, TRIM_DETECTED)
      self.trim_row = gated_value_step_item(lambda: tr(TRIM_TITLE), lambda: tr(TRIM_DESCRIPTION),
                                            lambda: tr(self.model.trim_text()),
                                            on_minus=lambda: self.model.step_trim(-1),
                                            on_plus=lambda: self.model.step_trim(1),
                                            minus=RADAR_OFFSET_MINUS, plus=RADAR_OFFSET_PLUS, selected_index=1,
                                            button_width=TRIM_BUTTON_WIDTHS[0], button_widths=TRIM_BUTTON_WIDTHS,
                                            enabled=lambda: self.model.enabled(TRIM),
                                            default_text="Auto", is_default=lambda: self.model.trim() == "Auto",
                                            translate=tr)
      attach_help(self.trim_row, TRIM)
      self.rows = {TRIM_DETECTED: self.detected_row, TRIM: self.trim_row, **self.rows}
      # Auto Height: the Park and Drive height buttons right under the Auto Height switch (shown only while it is on).
      self.park_height_row = button_item(lambda: tr(AUTO_HEIGHT_PARK_TITLE), lambda: tr(self.model.park_height_text()).upper(),
                                         lambda: tr(self.model.park_description()),
                                         callback=self.model.next_park_height, enabled=lambda: self.model.enabled(AUTO_HEIGHT_PARK))
      attach_help(self.park_height_row, AUTO_HEIGHT_PARK)
      self.drive_height_row = button_item(lambda: tr(AUTO_HEIGHT_DRIVE_TITLE), lambda: tr(self.model.drive_height_text()).upper(),
                                          lambda: tr(self.model.drive_description()),
                                          callback=self.model.next_drive_height, enabled=lambda: self.model.enabled(AUTO_HEIGHT_DRIVE))
      attach_help(self.drive_height_row, AUTO_HEIGHT_DRIVE)
      # CSC on IC sits right under Dash Cluster Integration, indented (nesting.py). Its visibility already follows the saved
      # parent value (VehicleSettings.visible), so the helper only indents; turning the parent off hides it, never rewrites it.
      from openpilot.selfdrive.ui.bogpilot.nesting import indent_under
      indent_under(self.rows[CLUSTER], self.rows[CSC_ON_IC])
      ordered = {}
      for key, row in self.rows.items():
        ordered[key] = row
        if key == AUTO_HEIGHT:
          ordered[AUTO_HEIGHT_PARK] = self.park_height_row
          ordered[AUTO_HEIGHT_DRIVE] = self.drive_height_row
      self.rows = ordered
      # An empty or short page says why (no car / wrong car / longitudinal control off) instead of showing nothing.
      from openpilot.selfdrive.ui.bogpilot import menu_locks
      from openpilot.selfdrive.ui.bogpilot.vehicle_settings import disable_long_effective
      note = menu_locks.cached(lambda: menu_locks.page_note(ui_state.CP, "vehicle_controls", _safe(disable_long_effective)))
      self.note_row = menu_locks.note_row(note, "Not all rows are shown")
      self.scroller = Scroller([self.note_row, *self.rows.values()], line_separator=True, spacing=0)

    def _status(self):
      import time
      t, text = self._status_cache
      if time.monotonic() - t > 0.5:
        text = self.model.pedal_status()
        self._status_cache = (time.monotonic(), text)
      return text

    def _panda_firmware(self):
      import time
      t, text = getattr(self, "_fw_cache", (0.0, ""))
      if time.monotonic() - t > 1.0:
        text = self.model.panda_firmware_text()
        self._fw_cache = (time.monotonic(), text)
      return text

    def start_calibration(self):
      """Calibrate pressed: blocked reasons show as an alert; otherwise the full intro, then the guided screen."""
      snap = cal.read_snapshot(self.model.wall())
      reason = cal.blocked_reason(snap.live, self.model.moving())
      if reason or not self.model.visible(PEDAL_CALIBRATE):
        gui_app.push_widget(alert_dialog(tr(reason or "Calibration is not available for this car.")))
        return

      def started(result):
        if result == DialogResult.CONFIRM:
          session = cal.PedalCalSession(moving=self.model.moving)
          gui_app.push_widget(cal.create_calibration_screen(session))
      gui_app.push_widget(cal.create_intro_dialog(started))

    def start_emergency_disable(self):
      """Pedal Emergency Disable pressed: one confirm, then the calibration is cleared at once. Works while driving."""
      if not self.model.visible(PEDAL_EMERGENCY):
        gui_app.push_widget(alert_dialog(tr("Pedal longitudinal is not on for this car.")))
        return

      def confirmed(result):
        if result != DialogResult.CONFIRM:
          return
        problem = self.model.emergency_disable_pedal()      # live guards rechecked; clears the calibration first
        if problem:
          gui_app.push_widget(alert_dialog(tr(problem)))
        elif not ui_state.started:
          gui_app.push_widget(alert_dialog(tr(PEDAL_EMERGENCY_DONE)))
        self.refresh()
      gui_app.push_widget(ConfirmDialog(tr(PEDAL_EMERGENCY_QUESTION), tr("Disable"), callback=confirmed))

    def open_radar_tool(self, mode):
      """Test Radar / Calibrate Radar pressed: refused with a reason unless parked, else the live screen."""
      reason = self.model.radar_screen_blocked(ui_state.started, ui_state.engaged)
      if reason:
        gui_app.push_widget(alert_dialog(tr(reason)))
        return
      from opendbc.car.tesla_ap1.preap import params as preap_params
      from openpilot.selfdrive.ui.bogpilot import preap_radar_tools as tools
      offset, flip = preap_params.radar_offset_m(), preap_params.get_bool(RADAR_FLIP)
      session = tools.RadarToolSession(mode, tools.CanRadarSource(tools.RawRadarReader(offset_m=offset, flip=flip)),
                                       radar_on=lambda: self.model.visible(RADAR_TEST), started=lambda: ui_state.started,
                                       engaged=lambda: ui_state.engaged, moving=self.model.moving, offset_m=offset, flip=flip)
      gui_app.push_widget(tools.create_radar_screen(session))

    def start_read_vin(self):
      """Read Radar VIN pressed: refused while engaged / car off / radar off, else a confirm, then the request file."""
      reason = self.model.read_vin_blocked(ui_state.started, ui_state.engaged)
      if reason:
        gui_app.push_widget(alert_dialog(tr(reason)))
        return

      def confirmed(result):
        if result == DialogResult.CONFIRM:
          later = self.model.request_read_vin(ui_state.started, ui_state.engaged)   # live guards rechecked
          if later:
            gui_app.push_widget(alert_dialog(tr(later)))
      gui_app.push_widget(ConfirmDialog(tr("Read the VIN stored in the radar? Read only: nothing is written to the radar."),
                                        tr("Read"), callback=confirmed))

    def edit_donor_vin(self):
      """Donor VIN pressed: a keyboard with the saved VIN in it. Confirm saves it, an empty box clears it.

      Refused with a reason while the radar is off or the edit gate refuses. The value is read once at car start, so a
      change saved while driving (reboot-prompt class) changes the radar contract only at the next start. The guards
      are rechecked in the model when the keyboard closes.
      """
      reason = None if self.model.enabled(RADAR_DONOR_VIN) else (
        "Turn on Bosch Radar first." if not self.model.visible(RADAR_DONOR_VIN) else "Turn the car off first.")
      if reason:
        gui_app.push_widget(alert_dialog(tr(reason)))
        return

      keyboard = Keyboard(max_text_size=24, min_text_size=0)   # 17 VIN characters, plus room for typed separators
      keyboard.set_title(tr(RADAR_DONOR_VIN_PROMPT))
      keyboard.set_text(self.model.donor_vin_stored())

      def done(result):
        if result != DialogResult.CONFIRM:
          return
        refused = self.model.set_donor_vin(keyboard.text)
        if refused:
          gui_app.push_widget(alert_dialog(tr(refused)))
        self.refresh()

      keyboard.set_callback(done)
      gui_app.push_widget(keyboard)

    def set_value(self, key, state):
      if not self.model.enabled(key):
        self.refresh()
        return
      if key != LONG or not state:
        self.model.write(key, state)
        self.refresh()
        return
      original_cp = ui_state.CP

      def done(result):
        # Reject a stale confirmation even if another supported car is now loaded.
        if result == DialogResult.CONFIRM and ui_state.CP is original_cp:
          self.model.write(key, state)
        self.refresh()
      question = "Disable pedal longitudinal control on the next car start?" if is_preap(ui_state.CP) else "Disable openpilot longitudinal control on the next car start?"
      gui_app.push_widget(ConfirmDialog(tr(question), tr("Disable"), callback=done))

    def refresh(self):
      for key, row in self.rows.items():
        row.set_visible(self.model.visible(key))
        if key in TITLES:                      # toggles; the Pre-AP status / calibrate rows read live and have no switch
          row.action_item.set_state(self.model.read(key))

    def show_event(self):
      super().show_event()
      self.scroller.show_event()
      self.refresh()

    def _render(self, rect):
      # CP can arrive/change while the panel stays open.
      self.refresh()
      self.scroller.render(rect)

  return VehicleSettingsLayout()
