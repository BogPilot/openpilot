"""The on-screen personality button reaches card as bogpilotUIEvent (selfdrive/car/ui_events.py)."""
import time
from types import SimpleNamespace

import pytest

from openpilot.cereal import messaging, services
from openpilot.selfdrive.car.ui_events import BUTTON_LEASE_S, DistanceButtonReader
from openpilot.selfdrive.ui.onroad.bogpilot.button_events import HEARTBEAT_S, DistanceButtonEvents


class Bus:
  def __init__(self):
    self.sent = []

  def send(self, name, msg):
    assert name == "bogpilotUIEvent"
    self.sent.append(msg)


class CardSM:
  def __init__(self, level=None):
    self.updated = {"bogpilotUIEvent": level is not None}
    self.level = level

  def __getitem__(self, _name):
    if self.level is None:
      raise KeyError(_name)
    m = messaging.new_message("bogpilotUIEvent")
    m.bogpilotUIEvent.distanceButtonPressed = self.level
    return m.as_reader().bogpilotUIEvent


def card_sm(level=None):
  return CardSM(level)


def test_service_is_registered_for_card_and_ui():
  assert "bogpilotUIEvent" in services.SERVICE_LIST
  assert services.SERVICE_LIST["bogpilotUIEvent"].frequency <= 10


def test_message_round_trips_the_level():
  for level in (True, False):
    m = messaging.new_message("bogpilotUIEvent")
    m.bogpilotUIEvent.distanceButtonPressed = level
    assert messaging.log_from_bytes(m.to_bytes()).bogpilotUIEvent.distanceButtonPressed is level
  assert messaging.new_message("bogpilotUIEvent").bogpilotUIEvent.distanceButtonPressed is False   # default: released


def test_reader_follows_the_level_and_expires_without_heartbeats():
  r = DistanceButtonReader()
  assert r.update(card_sm(), 0.0) is False                         # nothing ever sent: released
  assert r.update(card_sm(True), 1.0) is True
  assert r.update(card_sm(), 1.0 + BUTTON_LEASE_S - 0.01) is True  # level holds between messages
  assert r.update(card_sm(), 1.0 + BUTTON_LEASE_S + 0.01) is False  # UI died or message lost: lease ends
  assert r.update(card_sm(), 5.0) is False                         # and stays released
  assert r.update(card_sm(True), 6.0) is True                      # a new press works again
  assert r.update(card_sm(False), 6.1) is False                    # release is immediate


def test_reader_treats_an_unreadable_message_as_released():
  r = DistanceButtonReader()
  r.update(card_sm(True), 0.0)
  bad = CardSM(True)
  bad.level = None                                                # __getitem__ raises
  bad.updated = {"bogpilotUIEvent": True}
  assert r.update(bad, 0.1) is False


def test_publisher_sends_on_press_release_and_heartbeats_only_while_held():
  bus, t = Bus(), [0.0]
  ev = DistanceButtonEvents(pm=bus, clock=lambda: t[0])
  ev.heartbeat(0.0)
  assert bus.sent == []                                           # idle: nothing is sent, no socket opened
  ev.send(True, 0.0)
  ev.heartbeat(HEARTBEAT_S - 0.01)
  assert len(bus.sent) == 1
  ev.heartbeat(HEARTBEAT_S + 0.01)
  assert len(bus.sent) == 2
  ev.send(False, 0.5)
  ev.heartbeat(5.0)
  assert [m.bogpilotUIEvent.distanceButtonPressed for m in bus.sent] == [True, True, False]
  assert HEARTBEAT_S * 3 <= BUTTON_LEASE_S + 1e-9


def test_real_socket_round_trip_and_lease_with_dead_publisher():
  """A real PubMaster and SubMaster in one process: press arrives, then the publisher goes silent and card releases."""
  pm = messaging.PubMaster(["bogpilotUIEvent"])
  sm = messaging.SubMaster(["bogpilotUIEvent"])
  ev = DistanceButtonEvents(pm=pm)
  r = DistanceButtonReader()
  time.sleep(0.2)                                                  # slow-joiner: let the subscriber connect
  ev.send(True)
  pressed = False
  for _ in range(50):
    sm.update(20)
    pressed = r.update(sm, time.monotonic())
    if pressed:
      break
  assert pressed
  time.sleep(BUTTON_LEASE_S + 0.1)                                 # publisher dies mid-press
  sm.update(0)
  assert r.update(sm, time.monotonic()) is False
