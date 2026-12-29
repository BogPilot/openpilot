"""Independent driver-override detector for the legacy Teslas. No CAN.

The EPAS hands-on flag is slow and coarse: the AP1 EPAS reports levels 0, 1 and 3
only, and the pause (hso.AP1_HANDS_ON_LEVEL) needs level 2 or more. A hard swerve
can reach -130 deg/s and -5.7 Nm while the flag still reads 0. This detector uses
what the EPAS and the steering angle sensor measure directly, on every control
step (100 Hz), and the angle openpilot last asked for.

Signals, checked in this order. The first one that holds this frame is the
reported trigger (carState.bogpilot.ap1OverrideSignal):

  HANDS         EPAS handsOnLevel >= 2 (the existing flag, unchanged).
  TORQUE        |driver torque| >= OVERRIDE_TORQUE_NM for OVERRIDE_TORQUE_FRAMES.
  RATE          |wheel rate| >= OVERRIDE_RATE_DPS together with
                |driver torque| >= OVERRIDE_RATE_TORQUE_NM for OVERRIDE_RATE_FRAMES,
                unless the wheel is following openpilot's own request (see below).
  ANGLE_ERROR   openpilot is commanding ANGLE, the wheel is at least
                OVERRIDE_ERROR_DEG away from that command, and it is moving away
                from it at OVERRIDE_ERROR_RATE_DPS or more, while the driver
                torque pushes the wheel that same way (away from the command)
                with at least OVERRIDE_ERROR_TORQUE_NM, for
                OVERRIDE_ERROR_FRAMES.

The RATE signal ignores wheel motion that follows openpilot's own request. While openpilot is commanding ANGLE, a fast wheel
with torque on it is not a driver when it is moving toward the commanded angle (the sign of command - measured agrees with the
wheel rate), or when it is already within OVERRIDE_RATE_FOLLOW_DEG of the command (the sign is noise there). The EPAS torque
that openpilot's own fast steering puts on the column then does not read as a hand (logged: a hands-free straight road trip at
17.9 m/s on 1.3 deg of wheel jitter, and a curve ramp at 40 dps). A wheel moving away from the command, or past it, is the
driver's and still counts, exactly as before. With no active command (command_deg None) nothing is ignored. TORQUE, HANDS and
ANGLE_ERROR are unchanged by the follow rule.

Hands-free curve apex (mid-curve drop). In a curve the wheel carries inertia and the torsion bar reads the motor and
self-aligning torque, well under a driver's push, while handsOnLevel stays 0. When the commanded angle briefly dips at the
apex, or unwinds ahead of the wheel, the wheel keeps turning into the curve for a moment: it moves away from the command at
20 deg/s or more with 4 deg or more of error (ANGLE_ERROR), or fast with about 1.1-1.3 Nm on the bar (RATE). Logged hands-free
apex drops had 0.0-1.0 Nm pushing away from the command. ANGLE_ERROR therefore also needs the driver torque to push the wheel
away from the command with OVERRIDE_ERROR_TORQUE_NM or more, and holds OVERRIDE_ERROR_FRAMES (60 ms) so a single-tick command
dip cannot trip it. While a command is active, RATE also needs OVERRIDE_RATE_AWAY_TORQUE_NM pushing away from the command, and
neither signal counts while the command itself moved away from the wheel by OVERRIDE_CMD_AWAY_DEG or more over the last
OVERRIDE_CMD_WINDOW_FRAMES (the command opened the gap, not the wheel). The side of that gap is the side of the current
command - wheel error, so a command that reversed across the wheel still counts as having opened the gap. With an active
command, RATE also holds OVERRIDE_ACTIVE_RATE_FRAMES (60 ms) instead of OVERRIDE_RATE_FRAMES (20 ms), so one held 25 Hz
torsion-bar sample cannot trip it. With no active command RATE is unchanged, and TORQUE and HANDS are unchanged everywhere,
so a driver push of OVERRIDE torque or the hands flag still releases at once.

Debounce is counted in control frames. steeringTorque and the EPAS angle arrive
at about 25 Hz and are held between samples, so a 3 frame debounce needs at most
one fresh sample plus the hold of the previous one: it filters a single bad
sample, not a real push.

Override Sensitivity (a driver setting, levels 1 to 5, default 2) scales the torque and rate numbers above: level 3
(SENSITIVITY_BASE_LEVEL) is exactly the numbers in this file, a lower level needs a harder push, a higher level a lighter one. See
override_thresholds(). The shipped default is 2 (DIVERGENCES.md), one step firmer than 3: 2.25 Nm instead of 2.0 Nm. The hands flag,
the angle error signal, the debounce frame counts, the hold before resuming and the panda limits do not change with it.

`quiet` is the release test used for the hand-back: hands flag at QUIET_HANDS_MAX_LEVEL (1) or below, torque and
wheel rate both low. The numbers were chosen from logged engaged Model S driving
so that normal driving does not trigger them. Model X and Pre-AP use the same
signals and the same numbers; neither has engaged logs yet, so the numbers are
unproven there.
"""
import math

from opendbc.car.tesla_ap1.preap import params

SIGNAL_NONE = 0
SIGNAL_HANDS = 1
SIGNAL_TORQUE = 2
SIGNAL_RATE = 3
SIGNAL_ANGLE_ERROR = 4
# Set by the EPAS gate (epas_gate.py), never by this detector.
SIGNAL_EPAS = 5

SIGNAL_NAMES = {
  SIGNAL_NONE: "none",
  SIGNAL_HANDS: "hands",
  SIGNAL_TORQUE: "torque",
  SIGNAL_RATE: "rate",
  SIGNAL_ANGLE_ERROR: "angle_error",
  SIGNAL_EPAS: "epas",
}

OVERRIDE_HANDS_LEVEL = 2          # same as hso.AP1_HANDS_ON_LEVEL

OVERRIDE_TORQUE_NM = 2.0
OVERRIDE_TORQUE_FRAMES = 3        # 30 ms

OVERRIDE_RATE_DPS = 30.0
OVERRIDE_RATE_TORQUE_NM = 1.0
OVERRIDE_RATE_FRAMES = 2          # 20 ms
# RATE is ignored while the wheel moves toward openpilot's command, or is within this many degrees of it.
OVERRIDE_RATE_FOLLOW_DEG = 1.0

OVERRIDE_ERROR_DEG = 4.0
OVERRIDE_ERROR_RATE_DPS = 20.0
OVERRIDE_ERROR_FRAMES = 6         # 60 ms (was 2 = 20 ms): a single-tick command dip at a curve apex cannot trip it
# ANGLE_ERROR also needs the driver torque pushing the wheel away from the command (same sign as the wheel rate) with at least
# this much. Not scaled by Override Sensitivity, like the angle error degrees and rate.
OVERRIDE_ERROR_TORQUE_NM = 1.25
# RATE while a command is active needs the driver torque pushing the wheel away from the command with at least this much.
OVERRIDE_RATE_AWAY_TORQUE_NM = 1.25
# Command-opened gap: over the last OVERRIDE_CMD_WINDOW_FRAMES the command moved away from the wheel by at least
# OVERRIDE_CMD_AWAY_DEG while the wheel did not move toward the command.
OVERRIDE_CMD_WINDOW_FRAMES = 10    # 100 ms
OVERRIDE_CMD_AWAY_DEG = 3.0
# Active-command RATE debounce. 60 ms covers more than one 25 Hz torsion-bar sample (40 ms). Uncommanded RATE stays at
# OVERRIDE_RATE_FRAMES.
OVERRIDE_ACTIVE_RATE_FRAMES = 6    # 60 ms

# Release: below all of these, with the hands flag at QUIET_HANDS_MAX_LEVEL or below.
QUIET_TORQUE_NM = 1.0
QUIET_RATE_DPS = 30.0
# Highest hands flag that still counts as quiet for the resume hold. Level 1 is any driver torque the EPAS reports;
# it never starts the pause (that is OVERRIDE_HANDS_LEVEL, 2) and openpilot steers through it on a normal drive, so
# requiring 0 to resume was stricter than the pause itself. Logged AP1 EPAS reports 0, 1 and 3 only, and most level 3
# overrides fall to 1 before 0. Torque and wheel rate still have to be under the QUIET_* numbers for the whole
# hold, so a driver still leaning on or turning the wheel does not get the command back. Level 2 and above is not
# quiet: it starts (or restarts) the pause.
QUIET_HANDS_MAX_LEVEL = OVERRIDE_HANDS_LEVEL - 1


# ---- Override Sensitivity ---------------------------------------------------------------------

SENSITIVITY_DEFAULT = 2        # shipped default, and the value for a missing or bad setting
SENSITIVITY_BASE_LEVEL = 3     # the level whose numbers are the module constants above (scale 1.0); not the default
SENSITIVITY_LEVELS = (1, 2, 3, 4, 5)
# Level 1 is the least sensitive (hardest push to override), level 5 the most. Level 3 is the numbers above, unscaled.
SENSITIVITY_SCALE = {1: 1.25, 2: 1.125, 3: 1.0, 4: 0.875, 5: 0.75}

# Hard clamps: whatever the level or the constants, the detector can never be switched off or made hair-triggered.
TORQUE_MIN_NM, TORQUE_MAX_NM = 1.5, 2.5
RATE_TORQUE_MIN_NM, RATE_TORQUE_MAX_NM = 0.75, 1.25
RATE_MIN_DPS, RATE_MAX_DPS = 25.0, 35.0
QUIET_TORQUE_MIN_NM = 0.5            # and never below this, so a resting wheel can always count as quiet
QUIET_TORQUE_MAX_FRACTION = 0.5     # the release torque is at most half the fire torque, so release always sits below fire


def sanitize_level(value):
  """A level 1..5 from an int or a string holding one (a file value). Anything else is the default, never "off"."""
  if isinstance(value, bool):
    return SENSITIVITY_DEFAULT
  if isinstance(value, str):
    text = value.strip()
    if not text or not (text.isascii() and text.isdigit()):
      return SENSITIVITY_DEFAULT
    value = int(text)
  if isinstance(value, float):
    if not math.isfinite(value) or value != int(value):
      return SENSITIVITY_DEFAULT
    value = int(value)
  if isinstance(value, int) and value in SENSITIVITY_LEVELS:
    return value
  return SENSITIVITY_DEFAULT


def read_sensitivity_level():
  """The saved level (file-backed Override Sensitivity), read once when a controller is built. Missing, unreadable or bad is the default (2)."""
  try:
    return sanitize_level(params.get_str(params.PreApParamKeys.OVERRIDE_SENSITIVITY, ""))
  except Exception:
    return SENSITIVITY_DEFAULT


def _clamp(value, low, high):
  return max(low, min(high, value))


class Thresholds:
  """The numbers one detector uses. Built by override_thresholds() only."""
  __slots__ = ("torque_nm", "rate_torque_nm", "rate_dps", "quiet_torque_nm", "quiet_rate_dps")

  def __init__(self, torque_nm, rate_torque_nm, rate_dps, quiet_torque_nm, quiet_rate_dps):
    self.torque_nm = torque_nm
    self.rate_torque_nm = rate_torque_nm
    self.rate_dps = rate_dps
    self.quiet_torque_nm = quiet_torque_nm
    self.quiet_rate_dps = quiet_rate_dps

  def as_tuple(self):
    return (self.torque_nm, self.rate_torque_nm, self.rate_dps, self.quiet_torque_nm, self.quiet_rate_dps)


def override_thresholds(level=SENSITIVITY_DEFAULT):
  """Torque, torque-with-rate, rate and release thresholds for a level (a bad level is the default).

  s = SENSITIVITY_SCALE[level]. Fire torque = 2.0 Nm * s (2.5 .. 1.5), the torque that must go with a fast wheel = 1.0 Nm * s,
  fire rate = 30 deg/s * (1 + (s - 1) / 2) (about 33.8 .. 26.3), release torque = 1.0 Nm * s (0.5 Nm at least, at most half the fire torque), release rate
  = the fire rate. The module constants are read here, so level 3 is always exactly them. Every value is clamped.
  """
  s = SENSITIVITY_SCALE[sanitize_level(level)]
  torque = _clamp(OVERRIDE_TORQUE_NM * s, TORQUE_MIN_NM, TORQUE_MAX_NM)
  rate_torque = _clamp(OVERRIDE_RATE_TORQUE_NM * s, RATE_TORQUE_MIN_NM, RATE_TORQUE_MAX_NM)
  rate = _clamp(OVERRIDE_RATE_DPS * (1.0 + (s - 1.0) / 2.0), RATE_MIN_DPS, RATE_MAX_DPS)
  quiet_torque = _clamp(QUIET_TORQUE_NM * s, QUIET_TORQUE_MIN_NM, torque * QUIET_TORQUE_MAX_FRACTION)
  quiet_rate = _clamp(QUIET_RATE_DPS * (1.0 + (s - 1.0) / 2.0), RATE_MIN_DPS, rate)
  return Thresholds(torque, rate_torque, rate, quiet_torque, quiet_rate)


class DriverOverrideDetector:
  """One update per CarController step. `signal` is the trigger holding this step."""

  def __init__(self, level=SENSITIVITY_DEFAULT):
    self.level = sanitize_level(level)
    self.thresholds = override_thresholds(self.level)
    self.signal = SIGNAL_NONE
    self.quiet = True
    self._torque_frames = 0
    self._rate_frames = 0
    self._error_frames = 0
    self._cmd_hist = []           # (command, wheel angle) of the last frames with an active command

  def reset(self):
    self.signal = SIGNAL_NONE
    self.quiet = True
    self._torque_frames = 0
    self._rate_frames = 0
    self._error_frames = 0
    self._cmd_hist = []

  def update(self, engaged, hands_on_level, torque_nm, rate_dps, angle_deg, command_deg=None):
    """Return the signal that holds this frame (SIGNAL_NONE when none does).

    engaged: a lateral session is on. Not engaged clears every counter.
    command_deg: the angle of the last ANGLE (type 1) frame this controller sent,
    or None when the last frame was not an active command. The angle error signal
    only exists while openpilot is actually steering.
    """
    torque = float(torque_nm)
    rate = float(rate_dps)
    abs_torque = abs(torque)
    abs_rate = abs(rate)
    hands = int(hands_on_level or 0)
    th = self.thresholds
    self.quiet = hands <= QUIET_HANDS_MAX_LEVEL and abs_torque < th.quiet_torque_nm and abs_rate < th.quiet_rate_dps
    if not engaged:
      self._torque_frames = self._rate_frames = self._error_frames = 0
      self._cmd_hist = []
      self.signal = SIGNAL_NONE
      return self.signal

    self._torque_frames = self._torque_frames + 1 if abs_torque >= th.torque_nm else 0
    following = False
    away = False
    cmd_opened = False
    if command_deg is not None:
      cmd = float(command_deg)
      meas = float(angle_deg)
      error = cmd - meas
      away = abs(error) >= OVERRIDE_ERROR_DEG and error * rate < 0.0 and abs_rate >= OVERRIDE_ERROR_RATE_DPS
      following = abs(error) < OVERRIDE_RATE_FOLLOW_DEG or error * rate > 0.0
      # Driver torque pushing the wheel away from the command: the torque has the sign of the wheel rate while the wheel
      # moves away (positive torque turns the wheel toward positive angles, as positive rate does).
      if len(self._cmd_hist) >= OVERRIDE_CMD_WINDOW_FRAMES:
        cmd_then, meas_then = self._cmd_hist[0]
        # Side of the gap as it is now, not as it was at the start of the window: a command that reversed across the
        # wheel has the opposite sign then, and would otherwise look as if it had closed the gap.
        if error != 0.0:
          # motion of the command relative to the wheel, positive = opening the gap on the side it is on now
          side = 1.0 if error > 0.0 else -1.0
          cmd_move = (cmd - cmd_then) * side      # command moved away from the wheel's earlier position
          wheel_away = -(meas - meas_then) * side  # wheel moved away from the command's earlier position
          cmd_opened = cmd_move >= OVERRIDE_CMD_AWAY_DEG and cmd_move > max(wheel_away, 0.0)
      self._cmd_hist.append((cmd, meas))
      if len(self._cmd_hist) > OVERRIDE_CMD_WINDOW_FRAMES:
        del self._cmd_hist[0]
    else:
      self._cmd_hist = []
    rate_hit = abs_rate >= th.rate_dps and abs_torque >= th.rate_torque_nm and not following
    if command_deg is not None:
      rate_hit = rate_hit and torque * rate > 0.0 and abs_torque >= OVERRIDE_RATE_AWAY_TORQUE_NM and not cmd_opened
    self._rate_frames = self._rate_frames + 1 if rate_hit else 0
    driver_push = torque * rate > 0.0 and abs_torque >= OVERRIDE_ERROR_TORQUE_NM
    self._error_frames = self._error_frames + 1 if (away and driver_push and not cmd_opened) else 0

    if hands >= OVERRIDE_HANDS_LEVEL:
      self.signal = SIGNAL_HANDS
    elif self._torque_frames >= OVERRIDE_TORQUE_FRAMES:
      self.signal = SIGNAL_TORQUE
    elif self._rate_frames >= (OVERRIDE_ACTIVE_RATE_FRAMES if command_deg is not None else OVERRIDE_RATE_FRAMES):
      self.signal = SIGNAL_RATE
    elif self._error_frames >= OVERRIDE_ERROR_FRAMES:
      self.signal = SIGNAL_ANGLE_ERROR
    else:
      self.signal = SIGNAL_NONE
    return self.signal
