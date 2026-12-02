"""Speaker amplifier setup failure on the comma screen: deviceState flags -> events -> alerts, the offroad alert, the schema and the
one-time IC chime burst (AP1 cluster path)."""
import copy
import inspect
import json
import os

from opendbc.car.tesla_ap1 import cluster
import openpilot.cereal.messaging as messaging
from openpilot.cereal import log
from openpilot.common.basedir import BASEDIR
from openpilot.common.params import Params
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.selfdrived import selfdrived
from openpilot.selfdrive.selfdrived.alertmanager import AlertManager, set_offroad_alert
from openpilot.selfdrive.selfdrived.audio_amp_alert import AUDIO_AMP_ESCALATED_S, AudioAmpAlert
from openpilot.selfdrive.selfdrived.events import ET, EVENTS, Alert, AlertSize, AlertStatus, AudibleAlert, Events, EventName, Priority, VisualAlert

TITLE = "Audio amp power issue"
BODY = "Alert sounds may not play. Fully power cycle the comma."
DeviceState = log.DeviceState
BURST_FRAMES = int(AUDIO_AMP_ESCALATED_S / DT_CTRL)


def run(a, flags, frames=None):
  """flags: per deviceState (fault, escalated), one deviceState every 50 frames (2 Hz). Returns the events of each frame."""
  out = []
  n = frames if frames is not None else 50 * len(flags)
  for f in range(n):
    updated = f % 50 == 0
    i = min(f // 50, len(flags) - 1)
    out.append(a.update(f, updated, *flags[i]))
  return out


def count(out, name):
  return sum(name in e for e in out)


# --- schema / registry -------------------------------------------------------------------------------------------------

def test_device_state_fields_default_false_and_roundtrip():
  msg = messaging.new_message('deviceState')
  ds = msg.deviceState
  assert ds.audioAmpFault is False and ds.audioAmpFaultEscalated is False
  ds.audioAmpFault = True
  ds.audioAmpFaultEscalated = True
  back = messaging.log_from_bytes(msg.to_bytes()).deviceState
  assert back.audioAmpFault and back.audioAmpFaultEscalated
  assert DeviceState.schema.fields["audioAmpFault"].proto.slot.offset != DeviceState.schema.fields["audioAmpFaultEscalated"].proto.slot.offset


def test_event_names_are_registered_with_new_ordinals():
  enum = log.OnroadEvent.EventName.schema.enumerants
  assert enum["audioAmpFault"] == 117 and enum["audioAmpFaultEscalated"] == 118
  assert EventName.audioAmpFault == 117 and EventName.audioAmpFaultEscalated == 118
  assert EventName.audioAmpFault in EVENTS and EventName.audioAmpFaultEscalated in EVENTS
  assert enum["preapEpasNotSteering"] == 116       # existing ordinal unchanged


# --- the permanent warning --------------------------------------------------------------------------------------------------

def test_fault_event_is_a_silent_permanent_alert_that_never_blocks_engaging():
  entry = EVENTS[EventName.audioAmpFault]
  assert list(entry) == [ET.PERMANENT]
  for et in (ET.NO_ENTRY, ET.ENABLE, ET.PRE_ENABLE, ET.OVERRIDE_LATERAL, ET.OVERRIDE_LONGITUDINAL, ET.SOFT_DISABLE, ET.IMMEDIATE_DISABLE,
             ET.USER_DISABLE, ET.WARNING):
    assert et not in entry
  alert = entry[ET.PERMANENT]
  assert (alert.alert_text_1, alert.alert_text_2) == (TITLE, BODY)
  assert alert.audible_alert == AudibleAlert.none and alert.visual_alert == VisualAlert.none
  assert alert.alert_status == AlertStatus.normal
  assert alert.priority <= Priority.LOWER
  ev = Events()
  ev.add(EventName.audioAmpFault)
  assert not ev.contains(ET.NO_ENTRY) and not ev.contains(ET.SOFT_DISABLE) and not ev.contains(ET.IMMEDIATE_DISABLE)
  assert not ev.contains(ET.USER_DISABLE) and not ev.contains(ET.ENABLE)
  assert ev.contains(ET.PERMANENT)
  assert [a.alert_text_1 for a in ev.create_alerts([ET.NO_ENTRY])] == []
  assert [a.alert_text_1 for a in ev.create_alerts([ET.PERMANENT])] == [TITLE]


def test_permanent_alert_is_the_same_text_on_screen_in_every_state():
  # selfdrived adds ET.PERMANENT alerts in every state (disabled, enabled, ...): the event carries no other type
  assert set(EVENTS[EventName.audioAmpFault]) == {ET.PERMANENT}
  assert set(EVENTS[EventName.audioAmpFaultEscalated]) == {ET.PERMANENT}


def test_alert_manager_keeps_the_permanent_message_while_the_flag_stays_up():
  ev = Events()
  mgr = AlertManager()
  a = AudioAmpAlert()
  shown = []
  for f in range(1000):
    ev.clear()
    for e in a.update(f, f % 50 == 0, True, False):
      ev.add(e)
    mgr.add_many(f, ev.create_alerts([ET.PERMANENT]))
    mgr.process_alerts(f, set())
    shown.append(mgr.current_alert.alert_text_1)
  assert set(shown) == {TITLE}


# --- flag -> events ----------------------------------------------------------------------------------------------------------

def test_fault_event_follows_the_flag_and_clears_at_once():
  out = run(AudioAmpAlert(), [(False, False), (True, False), (True, False), (False, False)])
  assert not any(out[:50])
  assert all(e == [EventName.audioAmpFault] for e in out[50:150])
  assert not any(out[150:])


def test_escalation_is_one_burst_of_5_s_then_only_the_permanent_message():
  out = run(AudioAmpAlert(), [(False, False), (True, False), (True, True)] + [(True, True)] * 30)
  esc_start = 100
  assert count(out, EventName.audioAmpFaultEscalated) == BURST_FRAMES
  assert all(EventName.audioAmpFaultEscalated in out[i] for i in range(esc_start, esc_start + BURST_FRAMES))
  assert not any(EventName.audioAmpFaultEscalated in out[i] for i in range(esc_start + BURST_FRAMES, len(out)))
  assert all(EventName.audioAmpFault in out[i] for i in range(50, len(out)))     # the permanent message stays


def test_escalation_stops_as_soon_as_setup_succeeds():
  out = run(AudioAmpAlert(), [(False, False), (True, False), (True, True)] + [(False, False)] * 5, frames=100 + 50 + 20)
  assert count(out, EventName.audioAmpFaultEscalated) == 50      # one deviceState later it is cleared
  assert not any(out[150:])


def test_restart_with_flags_already_up_does_not_chime_again():
  # selfdrived restarts (or goes onroad late) at 6 min: the first deviceState is the baseline, no new burst
  out = run(AudioAmpAlert(), [(True, True)] * 10)
  assert count(out, EventName.audioAmpFaultEscalated) == 0
  assert all(EventName.audioAmpFault in e for e in out)


def test_fault_without_escalation_never_bursts_and_flags_between_updates_hold():
  a = AudioAmpAlert()
  out = run(a, [(False, False), (True, False)] * 1 + [(True, False)] * 20)
  assert count(out, EventName.audioAmpFaultEscalated) == 0
  # a frame without a new deviceState keeps the last flags (the sm value is passed in unchanged)
  assert a.update(10_000, False, True, False) == [EventName.audioAmpFault]


def test_a_second_escalation_after_a_clear_is_a_new_burst():
  seq = [(False, False), (True, True)] + [(True, True)] * 5 + [(False, False)] * 2 + [(True, True)] * 5
  out = run(AudioAmpAlert(), seq)
  assert count(out, EventName.audioAmpFaultEscalated) == 300 + 250    # 6 deviceStates up then cleared, then 5 up: a new burst each time


def test_selfdrived_wires_the_flags_into_events():
  src = inspect.getsource(selfdrived.SelfdriveD)
  assert "audio_amp_alert.update(" in src and "audioAmpFaultEscalated" in src
  assert "NO_ENTRY" not in inspect.getsource(AudioAmpAlert)


# --- the escalated burst and the IC chime ------------------------------------------------------------------------------

def hud(**kw):
  args = dict(enabled=True, fcw=False, steer_required=False, audible=False, human_steering=False, left_lane_depart=False,
              right_lane_depart=False, left_blinker=False, right_blinker=False, curvature=0.0, ic_integration=True,
              model_path=None, cruise_set_mph=None)
  args.update(kw)
  return cluster.HudInputs(**args)


def hud_for(alert, human_steering=False):
  # what AP1 CarController builds from hudControl
  return hud(steer_required=alert.visual_alert == VisualAlert.steerRequired, audible=alert.audible_alert != AudibleAlert.none,
             human_steering=human_steering)


def test_escalated_alert_is_low_priority_with_the_hands_on_visual_and_a_prompt():
  alert = EVENTS[EventName.audioAmpFaultEscalated][ET.PERMANENT]
  assert (alert.alert_text_1, alert.alert_text_2) == (TITLE, BODY)
  assert alert.priority == Priority.LOW
  assert alert.visual_alert == VisualAlert.steerRequired and alert.audible_alert == AudibleAlert.prompt
  assert alert.alert_size == AlertSize.mid


def test_ic_gets_the_chime_and_hold_wheel_state_during_the_burst_only():
  alert = EVENTS[EventName.audioAmpFaultEscalated][ET.PERMANENT]
  calm = EVENTS[EventName.audioAmpFault][ET.PERMANENT]
  assert cluster.hands_on_state(hud_for(alert)) == cluster.HANDS_ON_CHIME_2 == 5
  assert cluster.hands_on_state(hud_for(calm)) == cluster.HANDS_ON_NOT_DETECTED
  assert cluster.hands_on_state(hud_for(alert, human_steering=True)) == cluster.HANDS_ON_VISUAL   # hands on wheel: no chime state
  # over a 60 s fault the IC state is 5 for the burst only, then back to normal
  out = run(AudioAmpAlert(), [(False, False), (True, False)] + [(True, True)] * 118)
  mgr, ev, states = AlertManager(), Events(), []
  for f, evs in enumerate(out):
    ev.clear()
    for e in evs:
      ev.add(e)
    mgr.add_many(f, ev.create_alerts([ET.PERMANENT]))
    mgr.process_alerts(f, set())
    cur = mgr.current_alert
    states.append(cluster.hands_on_state(hud(steer_required=cur.visual_alert == VisualAlert.steerRequired,
                                             audible=cur.audible_alert != AudibleAlert.none)))
  rises = sum(1 for a, b in zip(states, states[1:], strict=False) if b == 5 and a != 5)
  assert rises == 1
  assert BURST_FRAMES <= states.count(5) <= BURST_FRAMES + int(0.2 / DT_CTRL)     # the burst, at most the alert's own 0.2 s hold more
  assert states[-1] == cluster.HANDS_ON_NOT_DETECTED


def test_burst_does_not_touch_lane_painting_or_other_cluster_inputs():
  quiet, burst = hud(), hud(steer_required=True, audible=True)
  assert cluster.lanes_path_values(quiet) == cluster.lanes_path_values(burst)


def test_a_real_hands_on_nag_always_wins_over_the_burst():
  esc = copy.copy(EVENTS[EventName.audioAmpFaultEscalated][ET.PERMANENT])
  esc.alert_type, esc.event_type = "audioAmpFaultEscalated/permanent", ET.PERMANENT
  nags = [(name, a) for name, ev in EVENTS.items() for et, a in ev.items()
          if et == ET.WARNING and isinstance(a, Alert) and a.visual_alert == VisualAlert.steerRequired and a.priority >= Priority.MID]
  assert len(nags) >= 2
  for prio in (Priority.MID, Priority.HIGH, Priority.HIGHEST):
    nags.append((f"synthetic{prio.name}", Alert("Touch Steering Wheel", "", AlertStatus.userPrompt, AlertSize.mid, prio,
                                                 VisualAlert.steerRequired, AudibleAlert.promptRepeat, .2)))
  for name, nag in nags:
    nag = copy.copy(nag)
    nag.alert_type, nag.event_type = f"{name}/warning", ET.WARNING
    mgr = AlertManager()
    mgr.add_many(0, [esc])
    mgr.add_many(0, [nag])
    mgr.process_alerts(0, set())
    assert mgr.current_alert is nag, name


def test_burst_stays_below_every_real_warning_priority_only_for_steer_required_nags():
  esc = EVENTS[EventName.audioAmpFaultEscalated][ET.PERMANENT]
  assert esc.priority < Priority.MID


# --- the offroad alert --------------------------------------------------------------------------------------------------------

def test_offroad_alert_json_has_the_wording_and_a_known_severity():
  with open(os.path.join(BASEDIR, "openpilot/selfdrive/selfdrived/alerts_offroad.json")) as f:
    alerts = json.load(f)
  a = alerts["Offroad_AudioAmpFailure"]
  assert a["text"] == f"{TITLE}\n{BODY}%1"
  assert a["severity"] == 0
  assert "unplug" not in a["text"].lower()


def test_offroad_alert_is_set_with_the_escalation_text_and_cleared():
  p = Params()
  set_offroad_alert("Offroad_AudioAmpFailure", True)
  a = p.get("Offroad_AudioAmpFailure")
  assert a["text"].startswith(TITLE) and a["extra"] == ""
  set_offroad_alert("Offroad_AudioAmpFailure", True, " Still not fixed after 5 minutes.")
  assert p.get("Offroad_AudioAmpFailure")["extra"] == " Still not fixed after 5 minutes."
  set_offroad_alert("Offroad_AudioAmpFailure", False)
  assert p.get("Offroad_AudioAmpFailure") is None


def test_offroad_alert_key_is_cleared_on_manager_start():
  with open(os.path.join(BASEDIR, "openpilot/common/params_keys.h")) as f:
    line = next(l for l in f if '"Offroad_AudioAmpFailure"' in l)
  assert "CLEAR_ON_MANAGER_START" in line and "JSON" in line
