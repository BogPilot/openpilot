"""Legacy Tesla comfort regen braking setting (RegenComfortBrake).

v2 (current): the setting turns on the add-only comfort layer in
openpilot/selfdrive/controls/lib/comfort_regen.py for AP1 Model S, Pre-AP and
the AP1 Model X. The layer only runs with openpilot longitudinal (on both AP1 cars, Disable
openpilot Longitudinal Control off), so with stock cruise either car is unchanged.
That layer runs after the stock planner and can only ask for more braking
(final = min(stock, comfort)), gently (at most about 0.9 m/s^2), for a
radar-confirmed closing lead. Stock COMFORT_BRAKE (2.5 m/s^2), the stock lead
gap and MPC constraints are unchanged in both states.

v1 (retired): the setting used to lower the lead MPC comfort brake to
1.0 m/s^2, which widened the desired gap and produced hard braking at long
range when a lead braked briefly. ap1_comfort_brake() now always returns the
stock value; an existing on/off file keeps its meaning (on = comfort layer,
off = stock).

File-backed under /data/params_bogpilot/RegenComfortBrake (the July prebuilt
params_pyx.so cannot store new Tesla* keys). Absent file on AP1 Model S,
AP1 Model X or Pre-AP => on. Explicit 0/false/off => off. Other cars =>
always off. A saved value is kept either way (no migration).

Change on device:
  echo 0 > /data/params_bogpilot/RegenComfortBrake   # off (stock)
  echo 1 > /data/params_bogpilot/RegenComfortBrake   # on
then restart openpilot.

Not applied to CarParams, panda safety, or the ACCEL_MIN braking floor.
"""

from pathlib import Path

# Must match long_mpc.COMFORT_BRAKE. Kept here to avoid importing the MPC module
# (acados) from this lightweight toggle helper.
STOCK_COMFORT_BRAKE = 2.5


REGEN_COMFORT_DIR = Path("/data/params_bogpilot")
REGEN_COMFORT_PATH = REGEN_COMFORT_DIR / "RegenComfortBrake"
# Tests may override the path via this module attribute.
_regen_comfort_path = REGEN_COMFORT_PATH


def regen_comfort_brake_enabled(fingerprint: str | None, stored: str | bytes | None = None) -> bool:
  """Whether comfort regen braking (v2 comfort layer) is on.

  AP1 Model S, AP1 Model X and Pre-AP: default on when the file is absent. Other fingerprints are always off.
  The consumer (comfort_regen.py) additionally needs openpilot longitudinal.
  `stored` overrides the file when not None (tests).
  """
  from openpilot.selfdrive.car.tesla.values import CAR
  if fingerprint not in (CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX, CAR.TESLA_PREAP_MODELS):
    return False
  if stored is not None:
    text = _as_text(stored)
  else:
    text = _read_regen_comfort_file()
  if text == "":
    return True
  if text in ("1", "true", "on"):
    return True
  if text in ("0", "false", "off"):
    return False
  return True


# bogpilot-97-merge Phase 1 bridge: the v2 comfort layer (controls/lib/comfort_regen.py) is
# planner-side and lands in Phase 3. Until then the 0.9.7 planner keeps applying the v1
# regen-sized lead comfort brake for the AP1 Model S, exactly as on bogpilot-tesla-0.9.7.
# Phase 3 removes this bridge and restores the always-stock return.
AP1_REGEN_COMFORT_BRAKE = 1.0


def ap1_comfort_brake(fingerprint: str | None, stored: str | bytes | None = None) -> float:
  """Comfort brake (m/s^2) for the lead MPC desired-distance cost (0.9.7 Phase 1 bridge, see above).

  AP1 Model S with the setting on => AP1_REGEN_COMFORT_BRAKE. Otherwise stock.
  """
  from openpilot.selfdrive.car.tesla.values import CAR
  if fingerprint == CAR.TESLA_AP1_MODELS and regen_comfort_brake_enabled(fingerprint, stored=stored):
    return AP1_REGEN_COMFORT_BRAKE
  return STOCK_COMFORT_BRAKE


def set_regen_comfort_brake(enabled: bool, path: Path | None = None) -> None:
  """Write the file-backed RegenComfortBrake preference."""
  target = path if path is not None else _regen_comfort_path
  target.parent.mkdir(parents=True, exist_ok=True)
  target.write_text("1" if enabled else "0")


def _read_regen_comfort_file() -> str:
  try:
    if _regen_comfort_path.is_file():
      return _regen_comfort_path.read_text(encoding="utf-8", errors="replace").strip()
  except OSError:
    pass
  return ""


def _as_text(stored: str | bytes | None) -> str:
  if stored is None:
    return ""
  if isinstance(stored, bytes):
    stored = stored.decode()
  return stored.strip()
