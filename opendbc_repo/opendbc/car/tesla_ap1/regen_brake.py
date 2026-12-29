"""Legacy Tesla regen braking setting (RegenComfortBrake).

On AP1 and AP2 / AP2.5 Model S and Model X (with openpilot longitudinal), the setting
controls the merged lead regen candidate (opendbc tesla_ap1/regen_aware.py
LeadRegenController, wired through ap1_planning.py) that competes in the planner's
lowest-wins min() before arbitration using the measured regen capacity model.

On Pre-AP Model S (with openpilot longitudinal, iBooster included), the setting
controls the Pre-AP-only comfort regen v2 layer (openpilot/selfdrive/controls/lib/comfort_regen.py).

Stock COMFORT_BRAKE (2.5 m/s^2), the stock lead gap and MPC constraints are unchanged
in both states.

File-backed under /data/params_bogpilot/RegenComfortBrake (the July prebuilt
params_pyx.so cannot store new Tesla* keys). Absent file on AP1 S/X, AP2 S/X or Pre-AP
=> on. Explicit 0/false/off => off. Other cars => always off.

The retired hidden RegenAwareStop file is still honored when saved off (0/false/off) on
AP1/AP2 so anyone who turned either feature off stays off until they re-enable
RegenComfortBrake (which clears the retired file).

Change on device:
  echo 0 > /data/params_bogpilot/RegenComfortBrake   # off (stock)
  echo 1 > /data/params_bogpilot/RegenComfortBrake   # on
then restart openpilot.

Not applied to CarParams, panda safety, or the ACCEL_MIN braking floor.
"""

from pathlib import Path

STOCK_COMFORT_BRAKE = 2.5

REGEN_COMFORT_DIR = Path("/data/params_bogpilot")
REGEN_COMFORT_PATH = REGEN_COMFORT_DIR / "RegenComfortBrake"
LEGACY_REGEN_AWARE_PATH = REGEN_COMFORT_DIR / "RegenAwareStop"
# Tests may override these paths via module attributes.
_regen_comfort_path = REGEN_COMFORT_PATH
_legacy_regen_aware_path = LEGACY_REGEN_AWARE_PATH

_OFF_VALUES = ("0", "false", "off")
_ON_VALUES = ("1", "true", "on")


def regen_comfort_brake_enabled(fingerprint: str | None, stored: str | bytes | None = None,
                                legacy_stored: str | bytes | None = None) -> bool:
  """Whether earlier/gentler regen lead braking is on.

  AP1 Model S/X, AP2 Model S/X and Pre-AP Model S: default on when the file is absent.
  Other fingerprints are always off. Consumers additionally need openpilot longitudinal.
  On AP1/AP2, a saved-off retired RegenAwareStop file is also honored as off.
  stored / legacy_stored override disk reads when not None (tests).
  """
  from opendbc.car.tesla_ap1.values import CAR
  ap1_ap2 = (CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX, CAR.TESLA_AP2_MODELS, CAR.TESLA_AP2_MODELX)
  if fingerprint not in (*ap1_ap2, CAR.TESLA_PREAP_MODELS):
    return False
  text = _as_text(stored) if stored is not None else _read_file(_regen_comfort_path)
  if text in _OFF_VALUES:
    return False
  if fingerprint in ap1_ap2:
    if legacy_stored is not None:
      legacy = _as_text(legacy_stored)
    elif stored is None:
      legacy = _read_file(_legacy_regen_aware_path)
    else:
      legacy = ""
    if legacy in _OFF_VALUES:
      return False
  if text in _ON_VALUES:
    return True
  return True


def ap1_comfort_brake(fingerprint: str | None, stored: str | bytes | None = None) -> float:
  """Comfort brake (m/s^2) for the lead MPC. Always stock: the v1 gap widening is retired."""
  return STOCK_COMFORT_BRAKE


def set_regen_comfort_brake(enabled: bool, path: Path | None = None) -> None:
  """Write the file-backed RegenComfortBrake preference.

  Enabling on the default store also removes any retired RegenAwareStop file so
  explicitly turning the unified toggle back on takes effect cleanly.
  """
  target = path if path is not None else _regen_comfort_path
  target.parent.mkdir(parents=True, exist_ok=True)
  target.write_text("1" if enabled else "0")
  if enabled:
    legacy = _legacy_regen_aware_path if path is None else target.with_name("RegenAwareStop")
    try:
      if legacy.is_file():
        legacy.unlink()
    except OSError:
      pass


def _read_file(path: Path) -> str:
  try:
    if path.is_file():
      return path.read_text(encoding="utf-8", errors="replace").strip()
  except OSError:
    pass
  return ""


def _read_regen_comfort_file() -> str:
  return _read_file(_regen_comfort_path)


def _as_text(stored: str | bytes | None) -> str:
  if stored is None:
    return ""
  if isinstance(stored, bytes):
    stored = stored.decode()
  return stored.strip()
