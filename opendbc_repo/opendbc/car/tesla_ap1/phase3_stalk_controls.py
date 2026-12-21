"""AP1 stalk preferences and experimental-only hold detection.

No engagement/disengagement timing, button events, safety flags or CAN TX here.
File-backed because the installed Params schema cannot accept new Tesla keys.
"""
from dataclasses import dataclass, asdict
import json
import math
import os
from pathlib import Path
import threading
import time

AP1 = 'TESLA_AP1_MODELS'
AP1_X = 'TESLA_AP1_MODELX'
AP2_S = 'TESLA_AP2_MODELS'
AP2_X = 'TESLA_AP2_MODELX'
DEFAULT_HOLD_S = 1.23
MIN_HOLD_S = 1.10
MAX_HOLD_S = 5.00
# STW_ACTN_RQ is subscribed at 10 Hz. Never count more than 2.5 periods
# without a new sample; a single missing frame may recover, a stale latch may not.
MAX_SAMPLE_AGE_S = 0.25
RELEASE_S = 0.10
CONFIG_PATH = Path('/data/params_bogpilot/StalkControls.json')


def hold_seconds(value):
  if isinstance(value, bool):
    raise ValueError('hold duration is seconds, not a boolean')
  try:
    seconds = float(value)
  except (ValueError, TypeError, OverflowError) as e:
    raise ValueError('invalid hold duration') from e
  if not math.isfinite(seconds) or not MIN_HOLD_S <= seconds <= MAX_HOLD_S:
    raise ValueError('hold duration must be 1.10–5.00 seconds')
  # Store/display hundredths without losing the existing 1.23 default.
  if abs(seconds * 100 - round(seconds * 100)) > 1e-7:
    raise ValueError('hold duration must use 0.01-second increments')
  return round(seconds, 2)


@dataclass(frozen=True)
class Settings:
  twist_follow: bool = True
  experimental_pull: bool = True
  experimental_push: bool = True
  pull_hold_s: float = DEFAULT_HOLD_S
  push_hold_s: float = DEFAULT_HOLD_S
  # AP1TipRoundSet (default ON). Not stored in the JSON: the file-backed preference is shared with toggles.ap1_tip_round_set.
  tip_round: bool = True


def stalk_follow_car(cp) -> bool:
  """AP1 Model S and AP2 Model S, and AP1 or AP2 Model X only while its openpilot longitudinal is on. AP2 Model S shares the
  AP1 Model S cruise stalk; AP2 Model X follows the AP1 Model X rule. The X reuses the Model S stalk signals
  (STW_ACTN_RQ SpdCtrlLvr_Stat / DTR_Dist_Rq); they are not yet verified on a real X log, and nothing is verified on AP2."""
  if cp is None:
    return False
  fp = str(cp.carFingerprint)
  return fp in (AP1, AP2_S) or (fp in (AP1_X, AP2_X) and bool(getattr(cp, 'openpilotLongitudinalControl', False)))


def supported(cp):
  return (stalk_follow_car(cp)
          and not getattr(cp, 'dashcamOnly', True) and not getattr(cp, 'passive', True))


def experimental_supported(cp):
  return supported(cp) and bool(cp.openpilotLongitudinalControl)


class Store:
  def __init__(self, path=CONFIG_PATH):
    self.path = Path(path)

  @property
  def tip_round_path(self):
    return self.path.parent / 'AP1TipRoundSet'

  def _tip_round(self):
    from opendbc.car.tesla_ap1.toggles import ap1_tip_round_set
    try:
      stored = self.tip_round_path.read_text(encoding='utf-8', errors='replace') if self.tip_round_path.is_file() else ''
    except OSError:
      stored = ''
    return ap1_tip_round_set(AP1, stored)

  def read(self):
    s = self._read_json()
    return Settings(**{**asdict(s), 'tip_round': self._tip_round()})

  def _read_json(self):
    try:
      data = json.loads(self.path.read_text())
      if not isinstance(data, dict):
        raise ValueError('not a config object')
    except FileNotFoundError:
      return Settings()
    except (OSError, ValueError):
      # Damaged config must not unexpectedly enable a gesture.
      return Settings(experimental_pull=False, experimental_push=False)
    result = asdict(Settings())
    for key in result:
      if key == 'tip_round' or key not in data:
        continue
      if key.endswith('_s'):
        try:
          result[key] = hold_seconds(data[key])
        except ValueError:
          # Invalid delay disables its gesture instead of using a shorter delay.
          result['experimental_pull' if key == 'pull_hold_s' else 'experimental_push'] = False
      elif type(data[key]) is bool:
        result[key] = data[key]
      else:
        result[key] = False
    return Settings(**result)

  def write(self, key, value):
    fields = asdict(self._read_json())
    if key == 'tip_round':
      from opendbc.car.tesla_ap1.toggles import set_ap1_tip_round
      if type(value) is not bool:
        raise ValueError('boolean required')
      set_ap1_tip_round(value, self.tip_round_path)
      return
    if key not in fields:
      raise KeyError(key)
    if key.endswith('_s'):
      value = hold_seconds(value)
    elif type(value) is not bool:
      raise ValueError('boolean required')
    fields.pop('tip_round', None)
    fields[key] = value
    self.path.parent.mkdir(parents=True, exist_ok=True)
    # A private uniquely named temporary file; readers see only complete JSON.
    import tempfile
    fd, temp = tempfile.mkstemp(prefix='.StalkControls-', dir=self.path.parent)
    try:
      with os.fdopen(fd, 'w') as f:
        json.dump(fields, f, allow_nan=False)
      os.replace(temp, self.path)
    finally:
      if os.path.exists(temp):
        os.unlink(temp)


class ExperimentalHold:
  """One pulse per gesture, only explicit fresh neutral can rearm.

  `now` is monotonic seconds; `sample_ns` is the parser's STW signal timestamp.
  Timestamp domains need not match: changes in sample_ns mark arrivals on now.
  A blocked/corrupt/offroad/stale sample or settings/state change aborts the
  entire gesture. An engage pull or an engaged cancel push never becomes a
  mode toggle if cruise state changes during that same hold.
  """
  def __init__(self, direction):
    if direction not in (1, 2):
      raise ValueError('direction must be FWD=1 or RWD=2')
    self.direction = direction
    self.last_now = None
    self.last_sample = 0
    self.fresh_at = None
    self.neutral_since = None
    self.ready = False
    self.started = None
    self.signature = None

  def abort(self):
    self.ready = False
    self.started = None
    self.neutral_since = None

  def update(self, spd, engaged, now, sample_ns, valid, allowed, enabled, hold_s):
    try:
      hold_s = hold_seconds(hold_s)
      now = float(now)
      sample_ns = int(sample_ns)
      spd_value = float(spd)
      if not math.isfinite(spd_value) or spd_value != int(spd_value):
        raise ValueError('invalid stalk')
      spd = int(spd_value)
    except (ValueError, TypeError, OverflowError):
      self.abort()
      return False
    if not math.isfinite(now) or (self.last_now is not None and now <= self.last_now):
      self.abort()
      return False
    gap = self.last_now is not None and now - self.last_now > MAX_SAMPLE_AGE_S
    self.last_now = now
    backwards = sample_ns < self.last_sample
    if sample_ns > self.last_sample:
      self.fresh_at = now
      self.last_sample = sample_ns
    stale = sample_ns <= 0 or self.fresh_at is None or now - self.fresh_at > MAX_SAMPLE_AGE_S
    signature = (bool(enabled), hold_s)
    changed = self.signature is not None and signature != self.signature
    self.signature = signature
    if gap or backwards or stale or not valid or not allowed or not enabled or changed:
      self.abort()
      return False
    if spd == 0:
      self.started = None
      if self.neutral_since is None:
        self.neutral_since = now
      if now - self.neutral_since >= RELEASE_S - 1e-9:
        self.ready = True
      return False
    self.neutral_since = None
    appropriate_state = bool(engaged) if self.direction == 2 else not bool(engaged)
    if spd != self.direction or not appropriate_state:
      self.abort()
      return False
    if not self.ready:
      return False
    if self.started is None:
      self.started = now
      return False
    if now - self.started >= hold_s - 1e-9:
      self.abort()
      return True
    return False


SETTINGS_REFRESH_S = 1.0  # StalkControls.json re-read period


class StalkControls:
  def __init__(self, store=None, clock=time.monotonic):
    self.store = store if store is not None else Store()
    self.clock = clock
    self.pull = ExperimentalHold(2)
    self.push = ExperimentalHold(1)
    self.settings = self.store.read()
    self.read_at = None

  def update(self, spd, engaged, sample_ns, valid, allowed, cp, now=None):
    now = self.clock() if now is None else now
    # Refresh in one place, max 1 read/s (a file read; this runs in card's 100 Hz loop). UI only writes offroad.
    # A mode toggle is additionally gated in card on current experimental eligibility.
    if self.read_at is None or now < self.read_at or now - self.read_at >= SETTINGS_REFRESH_S:
      self.settings = self.store.read()
      self.read_at = now
    s = self.settings
    allowed = bool(allowed and experimental_supported(cp))
    pull = self.pull.update(spd, engaged, now, sample_ns, valid, allowed, s.experimental_pull, s.pull_hold_s)
    push = self.push.update(spd, engaged, now, sample_ns, valid, allowed, s.experimental_push, s.push_hold_s)
    return pull, push


def twist_follow_on(cs):
  """Stalk Controls: twist following defaults on when the store is missing."""
  settings = getattr(getattr(cs, "stalk_controls", None), "settings", None)
  if settings is None:
    return True
  return bool(getattr(settings, "twist_follow", True))


# Conditional Experimental Mode is removed from this build (docs/tesla/DIVERGENCES.md "Conditional Experimental Mode
# removed"): the stalk hold always flips the regular ExperimentalMode, whatever CE* values a device has saved.
CEM_REMOVED = True


def cem_is_on(params):
  """Always False: CEM is removed (CEM_REMOVED). Saved ConditionalExperimental / Phase3CEMEnabled values are ignored."""
  return False


def cem_stalk_override(current):
  """0.9.7 handle_experimental_mode: 0->2, 3+->1, 1 or 2->0."""
  try:
    current = int(current)
  except (TypeError, ValueError):
    current = 0
  if current in {1, 2}:
    return 0
  if current >= 3:
    return 1
  return 2


def _param_int(params, key, default=0):
  try:
    raw = params.get(key)
  except Exception:
    return default
  if raw is None or raw == "":
    return default
  if isinstance(raw, (bytes, bytearray)):
    raw = raw.decode("utf-8", "replace")
  try:
    return int(raw)
  except (TypeError, ValueError):
    return default


def experimental_hold_unconfirmed(params, cp, cs, started):
  """True when a completed experimental hold was rejected only because it is unconfirmed."""
  if not (getattr(cs.bogpilot, "ap1StalkPullToggle", False) or getattr(cs.bogpilot, "ap1StalkFwdToggle", False)):
    return False
  if not (started and experimental_supported(cp) and cs.canValid):
    return False
  try:
    return not params.get_bool("ExperimentalModeConfirmed")
  except Exception:
    return True


def experimental_hold_flips(params, cp, cs, started):
  """True on the carState frame where a completed hold switches ExperimentalMode.

  The same gate apply_experimental_toggle uses, without writing anything. selfdrived uses it to flip its published
  experimentalMode on that frame instead of waiting for the saved param to come back from the disk.
  """
  if not (getattr(cs.bogpilot, "ap1StalkPullToggle", False) or getattr(cs.bogpilot, "ap1StalkFwdToggle", False)):
    return False
  if not (started and experimental_supported(cp) and cs.canValid):
    return False
  try:
    return bool(params.get_bool("ExperimentalModeConfirmed")) and not cem_is_on(params)
  except Exception:
    return False


def apply_experimental_toggle(params, cp, cs, started, current=None, automatic=False):
  """Actual card-side permission and persistence; never forces longitudinal.

  When Conditional Experimental Mode is on, the hold flips the CEStatus override
  (0.9.7 handle_experimental_mode) and leaves ExperimentalMode alone.

  This runs in card's 100 Hz step, so the value is saved once with a non blocking put (Params' own
  writer thread does the fsync), like selfdrived saves LongitudinalPersonality on a button press.
  The returned value is used at once; nothing in the step waits on the disk.

  current: the caller's in-memory mode (card passes its own value). The saved param can still hold the old
  value while an earlier non blocking write is waiting on the disk, so a second hold inside that window must
  flip from what is shown, not from the file. None reads the param (older callers).

  automatic: the model always drives speed (openpilot common/bogpilot_autospeed.py), so there is no mode to switch: the
  hold writes nothing (no ExperimentalMode, no CEStatus) and returns None.
  """
  if not (getattr(cs.bogpilot, "ap1StalkPullToggle", False) or getattr(cs.bogpilot, "ap1StalkFwdToggle", False)):
    return None
  if automatic:
    return None
  if not (started and experimental_supported(cp) and cs.canValid
          and params.get_bool("ExperimentalModeConfirmed")):
    return None
  if cem_is_on(params):
    value = cem_stalk_override(_param_int(params, "CEStatus", 0))
    try:
      params.put("CEStatus", value)
    except Exception:
      return None
    return None
  value = not (params.get_bool("ExperimentalMode") if current is None else bool(current))
  params.put_bool("ExperimentalMode", value)
  return value


# A non blocking param write becomes visible to other processes only after its fsync, which took 0.35-3.2 s on the
# bench comma while engaged (Nov 30 logs). Past this the saved value wins again, so a lost write can never leave the
# shown mode and the saved param disagreeing.
PENDING_TIMEOUT_S = 5.0


class PendingExperimental:
  """In-memory Experimental Mode flip from a stalk hold, kept against stale param re-reads.

  flip_into() runs on the hold's frame (card / selfdrived step) and sets the shown value at once.
  resolve_into() runs in the 10 Hz params thread with the value just read from the param. Each flip expects one
  write to land; a write landing shows up as the saved value changing. While flips are pending the shown value stays
  the last flip, so the old value still on disk never shows again. Pending clears when the saved value has changed to
  each expected value in turn (one flip: saved now matches it), or PENDING_TIMEOUT_S after the last flip, when the
  saved value is used. Both write the attribute under one lock, so a params thread read from before the flip can
  never overwrite it afterwards.
  """
  def __init__(self, timeout_s=PENDING_TIMEOUT_S, clock=time.monotonic):
    self.timeout_s = float(timeout_s)
    self.clock = clock
    self.expected = []      # flips whose write has not been seen yet, oldest first
    self.since = None       # time of the last flip
    self.last_saved = None  # last value resolve_into() was given
    self._lock = threading.Lock()

  @property
  def pending(self):
    return bool(self.expected)

  def flip_into(self, value, obj, attr, now=None):
    now = self.clock() if now is None else now
    value = bool(value)
    with self._lock:
      if self.last_saved is None:
        self.last_saved = bool(getattr(obj, attr, not value))
      self.expected.append(value)
      self.since = now
      setattr(obj, attr, value)
    return value

  def resolve_into(self, saved, obj, attr, now=None):
    now = self.clock() if now is None else now
    saved = bool(saved)
    with self._lock:
      if self.expected:
        if saved != self.last_saved and saved == self.expected[0]:
          self.expected.pop(0)              # the oldest pending write has landed
        if now - self.since >= self.timeout_s:
          self.expected.clear()             # a write never landed (or the param changed elsewhere): saved wins
      self.last_saved = saved
      shown = self.expected[-1] if self.expected else saved
      setattr(obj, attr, shown)
    return shown
