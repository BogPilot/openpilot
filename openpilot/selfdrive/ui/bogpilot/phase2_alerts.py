"""Observational port of own 0.9.7 stop/lead alerts; never controls the car.

Source: 04d560f3 bogpilot_events.py, bogpilot_planner.py and
conditional_experimental_mode.py. Green means model-predicted release, NOT
traffic-light recognition. Current model position/velocity support that source.
"""
from dataclasses import dataclass
import math

HISTORICAL_REVISION = "04d560f3ece97797b8f1ee2f714e682e6d0ef40e"
ACTIVE_ALERT_ROWS = (
  ("GreenLightAlert", "Green Light Alert", "Alert when the model predicts release from a stop. This is not traffic-light detection and may be incorrect. Always check the road."),
  ("LeadDepartingAlert", "Lead Departed Alert", "Alert when the tracked lead moves more than 1 m from its stopped distance at over 1 m/s while your car remains stopped."),
)
ACTIVE_ALERT_KEYS = tuple(row[0] for row in ACTIVE_ALERT_ROWS)
CRUISE_CHIME_KEY = "CruiseEngageDisengageChimes"
CRUISE_CHIME_ROW = (CRUISE_CHIME_KEY, "Cruise Engage and Disengage Chimes",
                    "Play the openpilot engage and disengage chimes when cruise turns on or off. Turn this off if the car already chimes on its own.")
ALERT_PAGE_KEYS = (*ACTIVE_ALERT_KEYS, CRUISE_CHIME_KEY)
FRESH_DEFAULTS = dict.fromkeys(ACTIVE_ALERT_KEYS, True)
# LoudBlindspotAlert and SpeedLimitChangedAlert live in phase2_driver_alerts.py (fresh install ON, a saved choice wins).
OMITTED_ALERT_KEYS = ("GoatScream",)
# INT must keep these out of AP1 profile writes so saved OFF survives marker cycles.
AP1_NEVER_WRITE_KEYS = ACTIVE_ALERT_KEYS
# Audio contract (no schema change): AudibleAlert.prompt -> warning.wav once via PromptVolume.
ALERT_SOUND_FILE = "warning.wav"
ALERT_VOLUME_PARAM = "PromptVolume"
# A stopped car's filtered speed dips a hair under zero (down to about -0.012 m/s in logged stops, in 18% of stopped
# frames) and the model's last position can be a few cm behind the car when it expects to stay stopped. Both are
# "stopped", not bad data, so they must not reset the evidence. Anything clearly backwards still does.
V_EGO_FLOOR = -0.05
MODEL_LENGTH_FLOOR = -1.0
# Green Light: the model counts as releasing when it expects the car to cover this many metres per second of its
# horizon (3 m/s average = 30 m in 10 s). Stop evidence still needs the old 5 m/s "model stopped" bound. In logged
# stops where the car then drove off with nothing ahead, the model's last position before the launch was 19-58 m
# (median 38 m), mostly under the old 50 m release bound, so the alert never had a chance.
GREEN_RELEASE_M_PER_S = 3.0


def read_enabled(store, key):
  # Explicit default True: fresh install ON; stored False is preserved; never gated by CustomAlerts.
  return store.get_bool(key, default=True)


@dataclass(frozen=True)
class AlertInput:
  now: float
  standstill: bool
  gear: str
  v_ego: float
  model_x: tuple
  model_v: tuple
  model_t: tuple
  lead_status: bool
  d_rel: float
  v_rel: float
  v_lead: float
  valid: bool = True
  model_age: float = 0.
  radar_age: float = 0.
  lead_id: int = -1
  traffic_mode: bool = False
  traffic_valid: bool = True


class Phase2Alerts:
  """20 Hz observational producer. Invalid data discards all prior evidence.

  Historical lead tracking is low-pass filtered while moving and held at stop.
  Stop hints use the historical 0.5 s filter/0.63 threshold, 5 m/s cruising
  threshold, half-speed future-velocity hint and horizon-minus-2 time window.
  One notification per uninterrupted stop prevents repeats after model jitter.
  """
  def __init__(self):
    self.reset()

  def reset(self):
    self.last_time = None
    self.lead_filter = 0.
    self.stop_filter = 0.
    self.tracking = False
    self.stopped_for_light = False
    self.lead_distance = None
    self.fired = set()
    self.last_lead_id = None
    self.last_lead_distance = None
    self.release_time = 0.

  @staticmethod
  def usable(s):
    arrays = (s.model_x, s.model_v, s.model_t)
    return (s.valid and s.traffic_valid and s.gear in ("drive", "low", "sport", "eco", "manumatic")
            and all(len(a) >= 2 for a in arrays) and len(s.model_t) == len(s.model_v)
            and all(math.isfinite(v) for a in arrays for v in a)
            and all(math.isfinite(v) for v in (s.now, s.v_ego, s.d_rel, s.v_rel, s.v_lead, s.model_age, s.radar_age))
            and 0 <= s.model_age <= .25 and 0 <= s.radar_age <= .25
            and s.v_ego >= V_EGO_FLOOR and s.model_x[-1] >= MODEL_LENGTH_FLOOR and s.model_t[-1] > 2
            and all(b > a for a, b in zip(s.model_t, s.model_t[1:]))
            and (not s.lead_status or s.d_rel > 0))

  def update(self, s, green=True, lead=True):
    if not self.usable(s):
      self.reset()
      return ()
    if self.last_time is not None and (s.now <= self.last_time or s.now - self.last_time > .25):
      self.reset()
      self.last_time = s.now
      return ()
    dt = .05 if self.last_time is None else s.now - self.last_time
    self.last_time = s.now
    alpha = dt / (.5 + dt)
    horizon = s.model_t[-1]
    model_length = max(s.model_x[-1], 0.)
    v_ego = max(s.v_ego, 0.)
    model_stopped = model_length < 5 * horizon
    if not s.standstill:
      # STOP_DISTANCE is 6 m in the historical long_mpc.
      following = s.lead_status and s.d_rel < model_length + 6
      closing = s.lead_status and s.v_rel < 0 and s.d_rel + s.v_rel * horizon < model_length + 6
      self.lead_filter = (1 - alpha) * self.lead_filter + alpha * following
      self.tracking = closing or self.lead_filter >= .63
      self.stopped_for_light = False
      self.lead_distance = None
      self.fired.clear()
    # Unlike the old latch, never retain a vanished lead as usable evidence.
    tracking = self.tracking and s.lead_status
    model_time = horizon - 2
    stop_hint = (model_stopped or model_length < v_ego * model_time or
                 any(v <= .5 * v_ego for t, v in zip(s.model_t, s.model_v) if t > model_time))
    self.stop_filter = 0. if s.traffic_mode else (1 - alpha) * self.stop_filter + alpha * stop_hint
    stop_light_detected = self.stop_filter >= .63 and not tracking and not s.traffic_mode
    out = []
    if s.standstill and not tracking and not s.lead_status and not s.traffic_mode:
      releasing = model_length >= GREEN_RELEASE_M_PER_S * horizon and self.stopped_for_light
      self.release_time = self.release_time + dt if releasing else 0.
      # Confirm three normal 20 Hz model frames; a single noisy release is not a cue.
      if green and self.release_time >= .15 - 1e-6 and "GreenLightAlert" not in self.fired:
        out.append("GreenLightAlert")
      self.stopped_for_light = stop_light_detected
    else:
      self.stopped_for_light = False
      self.release_time = 0.
    if s.standstill and tracking and lead:
      identity_changed = self.last_lead_id is not None and s.lead_id != self.last_lead_id
      jumped = (self.last_lead_distance is not None and
                abs(s.d_rel - self.last_lead_distance) > max(1., abs(s.v_rel) * dt + .5))
      if identity_changed or jumped:
        self.lead_distance = None
      if self.lead_distance is None:
        self.lead_distance = s.d_rel
      if s.d_rel - self.lead_distance > 1 and s.v_lead > 1 and "LeadDepartingAlert" not in self.fired:
        out.append("LeadDepartingAlert")
    else:
      self.lead_distance = None
    self.last_lead_id = s.lead_id if tracking else None
    self.last_lead_distance = s.d_rel if tracking else None
    self.fired.update(out)
    return tuple(out)


def make_alert(key, event_api=None):
  """Use the current AlertManager + existing prompt audio, no schema changes.

  Lowest priority intentionally keeps ALL stock safety and DM alerts ahead.
  Sound path is AudibleAlert.prompt -> soundd warning.wav (ALERT_SOUND_FILE) once,
  volume key PromptVolume (ALERT_VOLUME_PARAM). Goat Scream is never selected.
  """
  if event_api is None:
    from openpilot.selfdrive.selfdrived import events as event_api
  Alert, AlertStatus, AlertSize = event_api.Alert, event_api.AlertStatus, event_api.AlertSize
  Priority, VisualAlert, AudibleAlert, ET = event_api.Priority, event_api.VisualAlert, event_api.AudibleAlert, event_api.ET
  text = {"GreenLightAlert": "Light turned green", "LeadDepartingAlert": "Lead departed"}[key]
  a = Alert(text, "", AlertStatus.normal, AlertSize.small, Priority.LOWEST, VisualAlert.none, AudibleAlert.prompt, 3.)
  a.alert_type = f"bogpilot{key}/permanent"
  a.event_type = ET.PERMANENT
  return a


class Phase2AlertRuntime:
  """SelfdriveD adapter: call every frame before AM.add_many; samples at model cadence.

  Radar/model validity AND alive/frequency/age are mandatory. No subscriptions,
  CEM mode changes or writes. No traffic mode exists in current candidate; caller
  must pass its validity if a future traffic-mode provider is introduced.
  """
  def __init__(self, store=None):
    if store is None:
      from openpilot.common.bogpilot_store import ParamStore
      store = ParamStore(cache_ttl=1.)
    self.store = store
    self.producer = Phase2Alerts()

  def update(self, cs, sm, now, traffic_mode=False, traffic_valid=True):
    if not sm.updated["modelV2"]:
      return ()
    try:
      model, lead = sm["modelV2"], sm["radarState"].leadOne
      s = AlertInput(now, cs.standstill, str(cs.gearShifter), cs.vEgo,
                     tuple(model.position.x), tuple(model.velocity.x), tuple(model.velocity.t),
                     lead.present, lead.dRel, lead.vRel, lead.vLead,
                     valid=bool(cs.canValid and sm.all_checks(["modelV2", "radarState"])),
                     model_age=now - sm.recv_time["modelV2"], radar_age=now - sm.recv_time["radarState"],
                     lead_id=lead.radarTrackId, traffic_mode=traffic_mode, traffic_valid=traffic_valid)
      return self.producer.update(s, read_enabled(self.store, "GreenLightAlert"), read_enabled(self.store, "LeadDepartingAlert"))
    except (AttributeError, KeyError, TypeError, ValueError):
      self.producer.reset()
      return ()


# A shown Green Light / Lead Departed banner stays up at least this long (selfdrived frames, DT_CTRL = 0.01 s)
# when only eligibility drops (moving off, forward-gear change, canValid or data freshness). Toggle off,
# Park/Reverse or a stock alert still remove it at once.
MIN_SHOW_FRAMES = 100
HARD_DROP_GEARS = ("park", "reverse")


def add_to_alert_manager(am, frame, keys, enabled_keys=ACTIVE_ALERT_KEYS, eligible=True, event_api=None, gear=None):
  """Never mask or queue behind a live stock alert, even at equal LOWEST priority.

  Discard optional notifications during stock alerts rather than replaying a
  stale green/lead cue later. Only this module's own entries may be removed.
  Eligibility gates new alerts only; a shown one is kept for MIN_SHOW_FRAMES
  after it starts, unless its toggle is off, the gear is Park/Reverse or a stock
  alert is active.
  """
  prefix = "bogpilot"
  owned = {f"{prefix}{key}/permanent" for key in ACTIVE_ALERT_KEYS}
  stock_active = any(entry.active(frame) and entry.alert is not None and
                     (entry.alert.alert_text_1 or entry.alert.alert_text_2 or int(entry.alert.audible_alert) != 0)
                     for name, entry in am.alerts.items() if name not in owned)
  hard_drop = stock_active or (gear is not None and str(gear) in HARD_DROP_GEARS)
  enabled = set(enabled_keys)
  allowed = enabled if eligible and not hard_drop else set()
  for key in ACTIVE_ALERT_KEYS:
    if key in allowed:
      continue
    name = f"{prefix}{key}/permanent"
    entry = am.alerts.get(name)
    held = (not hard_drop and key in enabled and entry is not None and entry.alert is not None and
            entry.active(frame) and 0 <= frame - entry.start_frame < MIN_SHOW_FRAMES)
    if not held:
      am.alerts.pop(name, None)
  am.add_many(frame, [make_alert(key, event_api) for key in keys if key in allowed])


def _optional_failure():
  # Best-effort LOCAL diagnostic only; never turn optional logging into a fault.
  try:
    from openpilot.common.swaglog import cloudlog
    cloudlog.exception("BogPilot optional alerts disabled until selfdrived restart")
  except Exception:
    pass


def create_optional_alert_runtime():
  try:
    return Phase2AlertRuntime()
  except Exception:
    _optional_failure()
    return None


def dispatch_optional_alerts(runtime, am, frame, cs, sm, now, event_api=None):
  """Only optional work is guarded. Stock creation/add/process stay outside.

  False permanently disables this instance until daemon restart. Discard only
  our owned notifications, including partially-added ones, without touching
  stock entries. KeyboardInterrupt/SystemExit are intentionally not swallowed.
  event_api is optional for Mac-native tests that AST-load Alert classes without msgq.
  """
  try:
    keys = runtime.update(cs, sm, now)
    eligible = (cs.canValid and cs.standstill and str(cs.gearShifter) in ("drive", "low", "sport", "eco", "manumatic")
                and sm.all_checks(["modelV2", "radarState"])
                and all(0 <= now - sm.recv_time[service] <= .25 for service in ("modelV2", "radarState")))
    enabled = tuple(k for k in ACTIVE_ALERT_KEYS if read_enabled(runtime.store, k))
    add_to_alert_manager(am, frame, keys, enabled, eligible, event_api=event_api, gear=str(cs.gearShifter))
    return True
  except Exception:
    for key in ACTIVE_ALERT_KEYS:
      try:
        am.alerts.pop(f"bogpilot{key}/permanent", None)
      except Exception:
        pass
    _optional_failure()
    return False


def create_alerts_layout(store=None):
  """Lazy raylib layout; sound lane owns the sibling Alert Volume Controller."""
  from openpilot.system.ui.widgets import Widget
  from openpilot.system.ui.widgets.list_view import toggle_item
  from openpilot.system.ui.widgets.scroller_tici import Scroller
  from openpilot.system.ui.lib.multilang import tr
  from openpilot.selfdrive.ui.bogpilot.toggle_help import attach_help
  from openpilot.selfdrive.ui.bogpilot.phase2_driver_alerts import DRIVER_ALERT_ROWS, read_enabled as read_driver_enabled
  if store is None:
    from openpilot.common.bogpilot_store import ParamStore
    store = ParamStore()

  DRIVER_ALERT_ROWS_KEYS = tuple(row[0] for row in DRIVER_ALERT_ROWS)

  def driver_row_visible(key):
    """0.9.7 capability gates: the loud alert needs a car that reports blind spot monitoring, the speed limit alert
    needs the Speed Limit Controller. Anything unknown hides the row (no dormant switch)."""
    try:
      if key == "LoudBlindspotAlert":
        from openpilot.selfdrive.ui.onroad.bogpilot.bsm_state import has_bsm
        from openpilot.selfdrive.ui.ui_state import ui_state
        return has_bsm(ui_state.CP)
      return store.get_bool("SpeedLimitController")
    except Exception:
      return False

  class BogPilotAlertsLayout(Widget):
    def __init__(self):
      super().__init__()
      self.items = {}
      for key, title, description in ACTIVE_ALERT_ROWS:
        self.items[key] = toggle_item(lambda t=title: tr(t), lambda d=description: tr(d), read_enabled(store, key),
                                      callback=lambda state, k=key: self.write(k, state))
        attach_help(self.items[key], key)
      for key, title, description in DRIVER_ALERT_ROWS:
        self.items[key] = toggle_item(lambda t=title: tr(t), lambda d=description: tr(d), read_driver_enabled(store, key),
                                      callback=lambda state, k=key: self.write(k, state))
        self.items[key].set_visible(lambda k=key: driver_row_visible(k))
        attach_help(self.items[key], key)
      key, title, description = CRUISE_CHIME_ROW
      self.items[key] = toggle_item(lambda t=title: tr(t), lambda d=description: tr(d),
                                    store.get_bool(key, default=True),
                                    callback=lambda state, k=key: self.write(k, state))
      from openpilot.selfdrive.selfdrived.cruise_chimes import tesla_ap1_visible
      self.items[key].set_visible(tesla_ap1_visible)
      attach_help(self.items[key], key)
      self.scroller = Scroller(list(self.items.values()), line_separator=True, spacing=0)

    def write(self, key, state):
      store.put_bool(key, bool(state))
      store.invalidate(key)

    def show_event(self):
      super().show_event()
      self.scroller.show_event()
      for key, item in self.items.items():
        item.action_item.set_state(read_driver_enabled(store, key) if key in DRIVER_ALERT_ROWS_KEYS else read_enabled(store, key))

    def _render(self, rect):
      self.scroller.render(rect)

  return BogPilotAlertsLayout()
