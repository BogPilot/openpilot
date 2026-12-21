import os
import operator
import platform

from opendbc.car.structs import car
from openpilot.common.params import Params
from openpilot.common.hardware import PC, COMMA_HARDWARE
from openpilot.system.manager.process import PythonProcess, NativeProcess, DaemonProcess, RestartingPythonProcess
from openpilot import jetlink_adapter
from openpilot.system.bogpilot.osm.supervisor import manager_condition as bogpilot_mapd_wanted
from openpilot.system.bogpilot.log_upload.common import manager_condition as bogpilot_log_upload_wanted
from openpilot.system.manager.nologging import no_logging
from openpilot.system.manager.nouploads import no_uploads
from openpilot.system.manager.pairing import is_paired
from openpilot.system.manager.comma_consent import comma_allowed

WEBCAM = os.getenv("USE_WEBCAM") is not None

def driverview(started: bool, params: Params, CP: car.CarParams) -> bool:
  return started or params.get_bool("IsDriverViewEnabled")

def notcar(started: bool, params: Params, CP: car.CarParams) -> bool:
  return started and CP.notCar

def iscar(started: bool, params: Params, CP: car.CarParams) -> bool:
  return started and not CP.notCar

def logging(started: bool, params: Params, CP: car.CarParams) -> bool:
  run = (not CP.notCar) or not params.get_bool("DisableLogging")
  return started and run

# BogPilot: NoLogging gate, as BogPilot 0.9.7 allow_logging (process_config.py:50-51, :73-75, :80-82 @568fea947).
# NoLogging ON (under DeviceManagement): no loggerd (rlog/qlog), no encoderd (fcamera/ecamera/dcamera/qcamera),
# no proclogd/journald/logmessaged (procLog/androidLog/swaglog). Default OFF: every predicate is unchanged.
def logging_allowed(started: bool, params: Params, CP: car.CarParams) -> bool:
  return not no_logging(params)

def allow_logging(started: bool, params: Params, CP: car.CarParams) -> bool:
  return logging_allowed(started, params, CP) and logging(started, params, CP)

# BogPilot: the uploader runs only once the device is paired to a comma account AND the driver allowed uploads to that
# account on the device (comma_consent). On top of that, Disable Uploads (NoUploads, under DeviceManagement) stops it;
# Disable Onroad Only (DisableOnroadUploads) stops it only while driving. Either one holds it.
def uploads_allowed(started: bool, params: Params, CP: car.CarParams) -> bool:
  return comma_link_allowed(started, params, CP)

def ublox_available() -> bool:
  return os.path.exists('/dev/ttyHS0') and not os.path.exists('/persist/comma/use-quectel-gps')

def ublox(started: bool, params: Params, CP: car.CarParams) -> bool:
  use_ublox = ublox_available()
  if use_ublox != params.get_bool("UbloxAvailable"):
    params.put_bool("UbloxAvailable", use_ublox, block=True)
  return started and use_ublox

def joystick(started: bool, params: Params, CP: car.CarParams) -> bool:
  return started and params.get_bool("JoystickDebugMode")

def not_joystick(started: bool, params: Params, CP: car.CarParams) -> bool:
  return started and not params.get_bool("JoystickDebugMode")

def long_maneuver(started: bool, params: Params, CP: car.CarParams) -> bool:
  return started and params.get_bool("LongitudinalManeuverMode")

def lat_maneuver(started: bool, params: Params, CP: car.CarParams) -> bool:
  return started and params.get_bool("LateralManeuverMode")

def not_long_maneuver(started: bool, params: Params, CP: car.CarParams) -> bool:
  return started and not params.get_bool("LongitudinalManeuverMode")

def qcomgps(started: bool, params: Params, CP: car.CarParams) -> bool:
  return started and not ublox_available()

def always_run(started: bool, params: Params, CP: car.CarParams) -> bool:
  return True

# BogPilot: for the manager, a device paired to an account the driver has not allowed on the device counts as unpaired.
# Pairing itself needs no process here (the QR is made on the device).
def paired(started: bool, params: Params, CP: car.CarParams) -> bool:
  return is_paired(params) and comma_allowed(params)

# BogPilot: everything that goes to the comma account (the uploader and the athena link, which can also send files on
# the account's request) waits for the driver's on-device OK for the account the device is paired to now. A used device
# still paired to its previous user sends nothing. Disable Uploads holds both too.
def comma_link_allowed(started: bool, params: Params, CP: car.CarParams) -> bool:
  return comma_allowed(params) and not no_uploads(params, started)

def only_onroad(started: bool, params: Params, CP: car.CarParams) -> bool:
  return started

def only_offroad(started: bool, params: Params, CP: car.CarParams) -> bool:
  return not started

def livestream(started: bool, params: Params, CP: car.CarParams) -> bool:
  # BogPilot: a live stream is for the comma account too, so it also needs the driver's OK (only read while one is asked for)
  return params.get_bool("IsLiveStreaming") and comma_link_allowed(started, params, CP)

def or_(*fns):
  return lambda *args: operator.or_(*(fn(*args) for fn in fns))

def and_(*fns):
  return lambda *args: operator.and_(*(fn(*args) for fn in fns))

procs = [
  DaemonProcess("manage_athenad", "openpilot.system.athena.manage_athenad", "AthenadPid", condition=comma_link_allowed),

  NativeProcess("loggerd", "openpilot/system/loggerd", ["./loggerd"], allow_logging),
  NativeProcess("encoderd", "openpilot/system/loggerd", ["./encoderd"], and_(only_onroad, logging_allowed)),
  NativeProcess("stream_encoderd", "openpilot/system/loggerd", ["./encoderd", "--stream"], or_(livestream, notcar)),
  PythonProcess("logmessaged", "openpilot.system.logmessaged", and_(always_run, logging_allowed)),

  NativeProcess("camerad", "openpilot/system/camerad", ["./camerad"], or_(driverview, livestream), enabled=not WEBCAM),
  PythonProcess("webcamerad", "openpilot.system.camerad.webcam.camerad", driverview, enabled=WEBCAM),
  PythonProcess("proclogd", "openpilot.system.proclogd", and_(only_onroad, logging_allowed), enabled=platform.system() != "Darwin"),
  PythonProcess("journald", "openpilot.system.journald", and_(only_onroad, logging_allowed), platform.system() != "Darwin"),
  PythonProcess("micd", "openpilot.system.micd", iscar),
  PythonProcess("timed", "openpilot.system.timed", always_run, enabled=not PC),

  # BogPilot Driving Model selector: stock modeld unless a validated model is selected (falls back to stock on any failure)
  PythonProcess("modeld", "openpilot.common.bogpilot_models.launcher", only_onroad),
  # Jetlink gadget daemon: runs only while the Jetlink setting is on (should_run reads one file, and is False with it off)
  RestartingPythonProcess(jetlink_adapter.DAEMON, "openpilot.jetlink_adapter", jetlink_adapter.should_run),
  PythonProcess("dmonitoringmodeld", "openpilot.selfdrive.modeld.dmonitoringmodeld", driverview, enabled=(WEBCAM or not PC)),

  PythonProcess("sensord", "openpilot.system.sensord.sensord", only_onroad, enabled=not PC),
  PythonProcess("ui", "openpilot.selfdrive.ui.ui", always_run),
  PythonProcess("soundd", "openpilot.selfdrive.ui.soundd", driverview),
  PythonProcess("locationd", "openpilot.selfdrive.locationd.locationd", only_onroad),
  NativeProcess("_pandad", "openpilot/selfdrive/pandad", ["./pandad"], always_run, enabled=False),
  PythonProcess("calibrationd", "openpilot.selfdrive.locationd.calibrationd", only_onroad),
  PythonProcess("torqued", "openpilot.selfdrive.locationd.torqued", only_onroad),
  PythonProcess("controlsd", "openpilot.selfdrive.controls.controlsd", and_(not_joystick, iscar)),
  PythonProcess("joystickd", "openpilot.tools.joystick.joystickd", or_(joystick, notcar)),
  PythonProcess("selfdrived", "openpilot.selfdrive.selfdrived.selfdrived", only_onroad),
  PythonProcess("card", "openpilot.selfdrive.car.card", only_onroad),
  # BogPilot: DriveHistory ledger + BogPilotStats
  PythonProcess("bogpilot_trackd", "openpilot.system.bogpilot.drive_tracking", only_onroad),
  # BogPilot: OSM Map Data (mapd v1.12.0) supervisor. Exists only when the Phase3MapDataEnabled marker is set,
  # a region is selected and the pinned binary verifies: never on a default install. Runs offroad too (region downloads, as 0.9.7).
  PythonProcess("bogpilot_mapd", "openpilot.system.bogpilot.osm.supervisor", bogpilot_mapd_wanted),
  PythonProcess("deleter", "openpilot.system.loggerd.deleter", always_run),
  # BogPilot Log Upload (not the comma uploader above): runs only offroad AND with Developer > BogPilot Log Upload on
  # (off by default); sends only what the driver queued, cleaned on the device, Wi-Fi only. Its own switch: it does not
  # follow comma pairing or NoUploads / DisableOnroadUploads (comma connect uploads). docs/tesla/DIVERGENCES_log_upload.md
  PythonProcess("bogpilot_log_uploadd", "openpilot.system.bogpilot.log_upload.uploaderd", bogpilot_log_upload_wanted),
  PythonProcess("dmonitoringd", "openpilot.selfdrive.monitoring.dmonitoringd", driverview, enabled=(WEBCAM or not PC)),
  PythonProcess("qcomgpsd", "openpilot.system.qcomgpsd.qcomgpsd", qcomgps, enabled=COMMA_HARDWARE),
  PythonProcess("pandad", "openpilot.selfdrive.pandad.pandad", always_run),
  PythonProcess("paramsd", "openpilot.selfdrive.locationd.paramsd", only_onroad),
  PythonProcess("lagd", "openpilot.selfdrive.locationd.lagd", only_onroad),
  PythonProcess("ubloxd", "openpilot.system.ubloxd.ubloxd", ublox, enabled=COMMA_HARDWARE),
  PythonProcess("pigeond", "openpilot.system.ubloxd.pigeond", ublox, enabled=COMMA_HARDWARE),
  PythonProcess("plannerd", "openpilot.selfdrive.controls.plannerd", not_long_maneuver),
  PythonProcess("maneuversd", "openpilot.tools.longitudinal_maneuvers.maneuversd", long_maneuver),
  PythonProcess("lateral_maneuversd", "openpilot.tools.lateral_maneuvers.lateral_maneuversd", lat_maneuver),
  PythonProcess("radard", "openpilot.selfdrive.controls.radard", only_onroad),
  PythonProcess("hardwared", "openpilot.system.hardware.hardwared", always_run),
  PythonProcess("modem", "openpilot.common.hardware.comma.modem", always_run, enabled=COMMA_HARDWARE),
  PythonProcess("tombstoned", "openpilot.system.tombstoned", always_run, enabled=not PC),
  # BogPilot: updated also runs onroad (as BogPilot 0.9.7, always_run), so CHECK / DOWNLOAD work while the car is on in
  # Park. updated itself does the gating: onroad it only acts on a CHECK / DOWNLOAD tap, and only while in Park; it never
  # installs or reboots (the swap happens in launch_chffrplus.sh at the next boot, and Install stays offroad only).
  PythonProcess("updated", "openpilot.system.updated.updated", always_run, enabled=not PC),
  PythonProcess("uploader", "openpilot.system.loggerd.uploader", uploads_allowed),

  # debug procs
  NativeProcess("bridge", "openpilot/cereal/messaging", ["./bridge"], notcar),
  PythonProcess("webrtcd", "openpilot.system.webrtc.webrtcd", or_(livestream, notcar)),
  PythonProcess("joystick", "openpilot.tools.joystick.joystick_control", and_(joystick, iscar)),
]

managed_processes = {p.name: p for p in procs}
