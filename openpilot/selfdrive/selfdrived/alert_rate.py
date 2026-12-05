"""Rate limit for BogPilot's two informational alert dispatchers.

selfdrived runs at 100 Hz. The optional alerts (Green Light, Lead Departed) and the driver-feedback alerts
(forced stop, follow distance, Traffic Mode, speed limit changed, loud blind spot, turning, no lane, crash text,
custom startup) were evaluated on every frame, which is about a quarter of the selfdrived step. None of them needs
10 ms resolution, so they run at ALERT_STRIDE frames (20 Hz) instead.

What is NOT rate limited, and keeps stock timing:
  * every stock event, the state machine, engagement / disengagement, steer saturated, FCW, driver monitoring, the
    pedal / brake / cancel paths, controlsMismatch, commIssue, processNotRunning: none of that is in this file;
  * the stock AlertManager add / process step and the cruise chimes, which still run on every frame;
  * a change of the cheap inputs selfdrived already holds (engaged and active, a blind-spot block, a core process
    down, no-lane geometry, the unit setting, the one-shot startup message) re-evaluates the driver alerts on that
    same frame;
  * a forced-stop banner is dropped on the frame the gas pedal or the accel button is pressed.

Between two evaluations the level alerts of the last evaluation are added again on every frame, exactly as the
100 Hz code did, so AlertManager sees a gapless run (same start frame, so a stock alert never loses a tie to one of
ours). One-shot alerts (custom startup, Traffic Mode on/off, speed limit changed) are added once, on the frame the
evaluation produced them, as before. The cost of the rate limit is therefore a delay of at most ALERT_STRIDE - 1
frames (40 ms) for an alert to appear or to be withdrawn, apart from the same-frame cases above. An alert that runs on its own
wall-clock timer (follow distance, 1.0 s) starts its timer at the evaluation that saw the change, so it also ends up to
2 * (ALERT_STRIDE - 1) frames (80 ms) later; the largest shift seen replaying 57 Model S / Model X logs was 70 ms.
"""
from openpilot.selfdrive.ui.bogpilot.phase2_alerts import dispatch_optional_alerts
from openpilot.selfdrive.ui.bogpilot.phase2_driver_alerts import OWNED_ALERT_TYPES, STAMP, dispatch_driver_alerts

ALERT_STRIDE = 5        # selfdrived frames between evaluations (100 Hz / 5 = 20 Hz)
OPTIONAL_PHASE = 0      # frame % ALERT_STRIDE of the optional evaluation when no modelV2 frame triggers it
DRIVER_PHASE = 2        # offset from the optional one, so the two never land in the same 10 ms step

# Added once by the evaluation that produced them (AlertManager holds them for their own duration).
ONE_SHOT_TYPES = frozenset(f"{STAMP}{name}" for name in (
  "CustomStartup/permanent", "TrafficModeOn/permanent", "TrafficModeOff/permanent", "SpeedLimitChanged/permanent"))
FORCED_STOP_TYPES = frozenset((f"{STAMP}StoppingIn/warning", f"{STAMP}HoldingForcedStop/warning"))
_LEVEL_TYPES = tuple(t for t in OWNED_ALERT_TYPES if t not in ONE_SHOT_TYPES)


def _pedal_or_accel_pressed(cs):
  try:
    return bool(cs.gasPressed) or bool(getattr(cs.bogpilot, "accelPressed", False))
  except Exception:
    return True    # unreadable: evaluate now, the evaluation fails closed


class RatedOptionalAlerts:
  """Green Light / Lead Departed. The producer only ever consumed modelV2 frames (it returns nothing on the others),
  so it is evaluated on those frames, i.e. with the same inputs and at the same moments as before. Every
  ALERT_STRIDE-th frame also runs it so eligibility changes (gear, toggle, stock alert, stale data) are still seen when
  modelV2 stops arriving."""

  def __init__(self, stride=ALERT_STRIDE, phase=OPTIONAL_PHASE):
    self.stride = stride
    self.phase = phase

  def dispatch(self, runtime, am, frame, cs, sm, now_fn, event_api=None):
    """True keeps the runtime; False disables it until selfdrived restarts (same contract as dispatch_optional_alerts)."""
    if frame % self.stride != self.phase and not sm.updated["modelV2"]:
      return True
    return dispatch_optional_alerts(runtime, am, frame, cs, sm, now_fn(), event_api=event_api)


class RatedDriverAlerts:
  """The nine driver-feedback alerts."""

  def __init__(self, stride=ALERT_STRIDE, phase=DRIVER_PHASE):
    self.stride = stride
    self.phase = phase
    self.key = None
    self.held = ()
    self.watch_pedals = False

  def dispatch(self, runtime, am, frame, cs, now_fn, warning_ok, metric, blindspot_blocked, not_running, startup, no_lane,
               event_api=None):
    """Same contract as dispatch_driver_alerts: False disables the runtime until selfdrived restarts."""
    key = (bool(warning_ok), bool(metric), bool(blindspot_blocked), bool(not_running),
           None if no_lane is None else (bool(no_lane[0]), bool(no_lane[2]) if len(no_lane) > 2 else False))
    if startup or key != self.key or frame % self.stride == self.phase or (self.watch_pedals and _pedal_or_accel_pressed(cs)):
      self.key = key
      ok = dispatch_driver_alerts(runtime, am, frame, cs, now_fn(), warning_ok, metric, blindspot_blocked,
                                  event_api=event_api, not_running=not_running, startup=startup, no_lane=no_lane)
      self.held, self.watch_pedals = self._collect(am, frame) if ok else ((), False)
      return ok
    if self.held:
      am.add_many(frame, self.held)
    return True

  @staticmethod
  def _collect(am, frame):
    """The level alerts this evaluation just added; they are re-added on the frames until the next evaluation."""
    held = []
    watch = False
    alerts = am.alerts
    for alert_type in _LEVEL_TYPES:
      entry = alerts.get(alert_type)
      if entry is not None and entry.alert is not None and entry.added_frame == frame:
        held.append(entry.alert)
        watch = watch or alert_type in FORCED_STOP_TYPES
    return tuple(held), watch
