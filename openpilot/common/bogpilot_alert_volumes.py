"""BogPilot alert-volume policy for AGNOS 12.8 / 19.9 ports (alert volumes).

BogPilot table defaults (bogpilot_variables / bogpilot_defaults):
  AlertVolumeControl = 0 (off) — ambient volume for every alert, including engage/disengage
  EngageVolume / DisengageVolume / Prompt* / Refuse / Warning* = 101 (auto) when the controller is on

The old AP1 one-time profile muted engage/disengage (AlertVolumeControl=1, volumes 0)
because the car already chimes. Policy for the new bases: do **not** mute.
AP1_VOLUME_PROFILE below matches BogPilot defaults so engage/disengage stay audible.
"""
from __future__ import annotations

# BogPilot table defaults (percent; 101 = auto/ambient)
BOGPILOT_VOLUME_DEFAULTS: dict[str, str] = {
  "AlertVolumeControl": "0",
  "EngageVolume": "101",
  "DisengageVolume": "101",
  "PromptVolume": "101",
  "PromptDistractedVolume": "101",
  "RefuseVolume": "101",
  "WarningSoftVolume": "101",
  "WarningImmediateVolume": "101",
  "RegenLimitVolume": "101",
  "NoGpsChimeVolume": "101",
}

# One-time AP1 shipping profile for alert volumes ONLY.
# Intentionally identical to BogPilot defaults — NOT the legacy mute.
AP1_VOLUME_PROFILE: dict[str, str] = dict(BOGPILOT_VOLUME_DEFAULTS)

AUTO_VOLUME_PERCENT = 101
WARNING_IMMEDIATE_MIN_PERCENT = 25
# Safety alert categories can never be muted below an audible floor (consumer-side, independent of the UI).
# promptRepeat shares PromptVolume. Engage / Disengage / Refuse are informational and stay mutable.
SAFETY_FLOOR_PERCENT = 25
SAFETY_FLOOR_KEYS: tuple[str, ...] = (
  "PromptVolume",
  "PromptDistractedVolume",
  "WarningSoftVolume",
  "WarningImmediateVolume",
)

# Same four categories: with the Alert Volume Controller on, these also never play below the automatic volume
# (see ambient_floor). Engage / Disengage / Refuse stay free to be quieter. Controller off = ambient for everything.
AMBIENT_FLOOR_KEYS: tuple[str, ...] = SAFETY_FLOOR_KEYS

VOLUME_PARAM_KEYS: tuple[str, ...] = (
  "EngageVolume",
  "DisengageVolume",
  "RefuseVolume",
  "PromptVolume",
  "PromptDistractedVolume",
  "WarningSoftVolume",
  "WarningImmediateVolume",
  "RegenLimitVolume",
  "NoGpsChimeVolume",
)

# Pre-AP regen-limit alert ("Brake if needed", selfdrived/events.py preapRegenLimit). It plays promptRepeat, so by default it uses
# PromptVolume and its floors. RegenLimitVolume is its own row: 101 (Auto, the default) keeps exactly the PromptVolume level and floors,
# and a level from 0 (Muted) to 100 percent applies to this alert only, with no floor. The on-screen alert is unchanged. Every other
# prompt keeps PromptVolume, and the prefix matches alert_banner_logic.REGEN_LIMIT_ALERT.
REGEN_LIMIT_VOLUME_KEY = "RegenLimitVolume"
REGEN_LIMIT_ALERT_PREFIX = "preapRegenLimit/"


def alert_volume_key(sound_key: str | None, alert_type, percents) -> str | None:
  """Volume key for the sound that is playing. Only the regen-limit alert leaves PromptVolume, and only while its row holds a level."""
  if sound_key != "PromptVolume" or not str(alert_type or "").startswith(REGEN_LIMIT_ALERT_PREFIX):
    return sound_key
  try:
    pct = int(percents.get(REGEN_LIMIT_VOLUME_KEY, AUTO_VOLUME_PERCENT))
  except (AttributeError, TypeError, ValueError):
    return sound_key
  return sound_key if pct >= AUTO_VOLUME_PERCENT else REGEN_LIMIT_VOLUME_KEY


def values_equal(stored: str | None, expected) -> bool:
  """Match ap1_defaults.values_equal for volume strings like '0.000000' vs 0."""
  if stored is None:
    return False
  try:
    return float(stored) == float(expected)
  except (TypeError, ValueError):
    return str(stored).strip() == str(expected).strip()


def is_muted_engage_disengage(profile: dict[str, str]) -> bool:
  """True when a profile would silence engage and disengage chimes."""
  try:
    ctrl = str(profile.get("AlertVolumeControl", "0")).strip() in ("1", "true", "on")
    eng = float(profile.get("EngageVolume", "101"))
    dis = float(profile.get("DisengageVolume", "101"))
  except (TypeError, ValueError):
    return False
  return ctrl and eng == 0.0 and dis == 0.0


def volume_fraction(percent: int | float, *, key: str | None = None) -> float:
  """Convert a BogPilot percent setting to a soundd gain. 101 -> sentinel 1.01 (auto)."""
  pct = int(percent)
  if key in SAFETY_FLOOR_KEYS:
    pct = max(pct, SAFETY_FLOOR_PERCENT)
  return pct / 100.0


def ambient_floor(gain: float, ambient: float) -> float:
  """Raise a gain to the current automatic (ambient) volume. A bad ambient value (NaN, negative) leaves the gain alone."""
  try:
    amb = float(ambient)
  except (TypeError, ValueError):
    return gain
  if amb != amb or amb <= 0.0:
    return gain
  return max(gain, amb)


def resolve_alert_gain(
  *,
  alert_volume_control: bool,
  percent: int,
  ambient: float,
  key: str | None = None,
) -> float:
  """Gain to apply for one alert. Controller off -> ambient. 101 -> ambient. Else percent/100, and the safety
  categories (prompt, warning) are raised to the ambient volume when the slider is below it."""
  if not alert_volume_control:
    return ambient
  frac = volume_fraction(percent, key=key)
  if abs(frac - 1.01) < 1e-9:
    return ambient
  if key in AMBIENT_FLOOR_KEYS:
    # Safety categories are never quieter than the current automatic volume, whatever the slider says.
    return ambient_floor(frac, ambient)
  return frac
