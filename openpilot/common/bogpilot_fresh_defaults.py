"""First-install Experimental Mode defaults. Never applied on an upgrade.

Runs from bogpilot_startup.before_defaults, i.e. before manager_init writes the registered (compiled) defaults
(openpilot/system/manager/manager.py, "set unset params to their default value"). At that point:

- HasAcceptedTerms (openpilot/common/params_keys.h, compiled default "0") is unset only on a device that has
  never booted this software (fresh install, or all params erased). Every earlier boot wrote it, so an upgrade
  never counts as a fresh install.
- Each value below is written only if its own key is still unset, so an explicit ON or OFF is never changed.
- The same boot's default loop then writes HasAcceptedTerms "0", so every later boot is not fresh: no marker
  is needed, and a boot interrupted before that loop just retries the same unset-only writes.

Values:
- ExperimentalMode = off: the drive mode starts in Chill.
- LongitudinalPersonality = Relaxed (cereal LongitudinalPersonality.relaxed = 2). The compiled default in params_keys.h
  stays Standard (stock), so an upgraded device that never picked a personality keeps Standard; only a new install
  starts on Relaxed (default: Driving Personalities on, Relaxed 2.0 s).
  The distance button, the AP1 stalk and selfdrived change it as before.
- ExperimentalModeConfirmed = on, only while FRESH_INSTALL_CONFIRM_EXPERIMENTAL is True. It lets the AP1 stalk hold
  (opendbc tesla_ap1/phase3_stalk_controls.py apply_experimental_toggle) switch modes on the first drive without
  the settings confirmation dialog first. The stock dialog (selfdrive/ui/layouts/settings/toggles.py; NAP has the
  same) is otherwise the only writer. The AP1 profile does not carry this key either (it is in
  bogpilot_ap1_profile.py NEVER_PROFILE_KEYS, device bookkeeping); this write is outside the profile and is
  documented in docs/tesla/DIVERGENCES.md.
  Set the switch to False to keep the dialog on new installs too.

Driver Camera in Reverse is not written here: its registered default is "1" (params_keys_bogpilot.h), which the
default loop applies to any unset key.

Longitudinal availability is not touched here: the stalk switch still needs experimental_supported(cp)
(AP1 Model S or AP1 Model X with openpilot longitudinal), and selfdrived drops ExperimentalMode without openpilot longitudinal.
"""
from __future__ import annotations

# Single switch for pre-confirming Experimental Mode on a fresh install (the stalk switch works on the first drive).
FRESH_INSTALL_CONFIRM_EXPERIMENTAL = True

FRESH_INSTALL_KEY = "HasAcceptedTerms"

# Selected driving personality on a fresh install: Relaxed (log.capnp LongitudinalPersonality: aggressive 0, standard 1,
# relaxed 2). Written unset-only, like the values below.
FRESH_INSTALL_PERSONALITY_KEY = "LongitudinalPersonality"
FRESH_INSTALL_PERSONALITY = 2


def fresh_install_defaults(confirm_experimental: bool | None = None) -> tuple[tuple[str, bool], ...]:
  confirm = FRESH_INSTALL_CONFIRM_EXPERIMENTAL if confirm_experimental is None else confirm_experimental
  values = (("ExperimentalMode", False),)
  return values + ((("ExperimentalModeConfirmed", True),) if confirm else ())


def is_fresh_install(params) -> bool:
  return params.get(FRESH_INSTALL_KEY) is None


def apply_fresh_install_defaults(params, confirm_experimental: bool | None = None) -> list[str]:
  """Returns the keys written. Any upgrade (HasAcceptedTerms already stored) gets nothing."""
  if not is_fresh_install(params):
    return []
  written: list[str] = []
  for key, value in fresh_install_defaults(confirm_experimental):
    if params.get(key) is None:
      params.put_bool(key, value, block=True)
      written.append(key)
  if params.get(FRESH_INSTALL_PERSONALITY_KEY) is None:
    params.put(FRESH_INSTALL_PERSONALITY_KEY, FRESH_INSTALL_PERSONALITY, block=True)
    written.append(FRESH_INSTALL_PERSONALITY_KEY)
  return written


# Lane change defaults for keys that were never written (fresh install, or a key removed by a reset).
# The committed prebuilt params library still carries the earlier compiled defaults (LaneChangeTime "1.0",
# MinimumLaneChangeSpeed "20.0"), and manager_init writes a compiled default to every unset key. Writing the
# new defaults here, before that loop, makes an unset key land on 1.5 s / 35 mph. A key that already holds a
# value (saved by the user, or written by an earlier build) is never changed.
UNSET_LANE_CHANGE_DEFAULTS: tuple[tuple[str, str], ...] = (
  ("LaneChangeTime", "1.5"),
  ("MinimumLaneChangeSpeed", "35.0"),
)


def apply_unset_lane_change_defaults(params) -> list[str]:
  """Write the lane change defaults only where the key is unset. Returns the keys written. Never raises."""
  written: list[str] = []
  for key, value in UNSET_LANE_CHANGE_DEFAULTS:
    try:
      if params.get(key) is None:
        params.put(key, value, block=True)
        written.append(key)
    except Exception:
      continue
  return written
