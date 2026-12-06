"""CarEvents' AP1 event rewrite: skipping the rebuild when nothing changed gives the same events, in the same order, as always rebuilding."""
import random
import unittest

from opendbc.car import structs
from openpilot.cereal import log
from openpilot.selfdrive.car.car_events import CarEvents
from openpilot.selfdrive.selfdrived.events import Events

EventName = log.OnroadEvent.EventName


def old_rewrite(rewritten):
  """The block this replaced: a fresh Events filled from the rewritten names (by name, then back to the value)."""
  events = Events()
  for event in rewritten:
    events.add(EventName.schema.enumerants[event])
  return events


def recording(ce):
  seen = []
  inner = ce.ap1_events.update

  def update(names, *args, **kwargs):
    out = inner(names, *args, **kwargs)
    seen.append((list(names), list(out)))
    return out
  ce.ap1_events.update = update
  return seen


def cp_for(fp):
  from opendbc.car.tesla_ap1.values import CAR
  return structs.CarParams.new_message(brand="tesla_ap1", carFingerprint=getattr(CAR, fp), openpilotLongitudinalControl=True)


BOOLS = ("ap1DriverYield", "preapLatOnly", "preapSpeedBlocked", "preapPedalDetected", "ap1SpeedLimitUnknown", "preapRadarNotReady",
         "preapPedalNotResponding", "preapPedalUnavailable", "ap1EacInhibited", "preapEpasNotActive")


def random_frame(rng, hold):
  cs = structs.CarState.new_message()
  cs.gearShifter = rng.choice([structs.CarState.GearShifter.drive, structs.CarState.GearShifter.park, structs.CarState.GearShifter.reverse])
  cs.cruiseState.available = hold["available"]
  cs.cruiseState.enabled = hold["cruise"]
  cs.doorOpen = hold["door"]
  cs.seatbeltUnlatched = hold["belt"]
  cs.steerFaultTemporary = hold["steer_temp"]
  cs.steerFaultPermanent = hold["steer_perm"]
  cs.vEgo = hold["v"]
  cs.standstill = hold["v"] < 0.1
  for name in BOOLS:
    setattr(cs.bogpilot, name, hold[name])
  cs.bogpilot.ap1HandsOnLevel = hold["hands"]
  cc = structs.CarControl.new_message(enabled=hold["enabled"], latActive=hold["enabled"] and hold["lat"])
  return cs.as_reader(), cc.as_reader()


def new_hold(rng):
  hold = {name: rng.random() < .25 for name in BOOLS}
  hold.update(available=rng.random() < .7, cruise=rng.random() < .5, door=rng.random() < .05, belt=rng.random() < .05,
              steer_temp=rng.random() < .1, steer_perm=rng.random() < .05, v=rng.choice([0.0, 5.0, 25.0]),
              hands=rng.choice([0, 0, 1, 2, 3]), enabled=rng.random() < .7, lat=rng.random() < .8)
  return hold


class TestAp1EventRewrite(unittest.TestCase):
  def test_same_events_as_always_rebuilding(self):
    rng = random.Random(42)
    checked = skipped = rebuilt = 0
    for fp in ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_PREAP_MODELS"):
      ce = CarEvents(cp_for(fp))
      seen = recording(ce)
      prev = random_frame(rng, new_hold(rng))[0]
      for _ in range(60):                                   # states held for a while so the 1 s / 2 s / banner counters trip
        hold = new_hold(rng)
        for _ in range(rng.choice([1, 5, 120, 260, 700])):
          cs, cc = random_frame(rng, hold)
          got = ce.update(cs, prev, cc)
          names_in, rewritten = seen[-1]
          want = old_rewrite(rewritten)
          self.assertEqual(got.names, want.names)
          self.assertEqual([m.to_bytes() for m in got.to_msg()], [m.to_bytes() for m in want.to_msg()])
          checked += 1
          if rewritten == names_in:
            skipped += 1
          else:
            rebuilt += 1
          prev = cs
    self.assertGreater(checked, 20000)
    self.assertGreater(skipped, 100)       # both paths are exercised
    self.assertGreater(rebuilt, 100)

  def test_duplicate_names_still_collapse(self):
    ce = CarEvents(cp_for("TESLA_AP1_MODELS"))
    cs = structs.CarState.new_message(gearShifter=structs.CarState.GearShifter.drive)
    cs.bogpilot.preapLatOnly = True
    cs.bogpilot.preapSpeedBlocked = True
    cc = structs.CarControl.new_message(enabled=True, latActive=True)
    ev = ce.update(cs.as_reader(), cs.as_reader(), cc.as_reader())
    self.assertEqual(ev.names, sorted(ev.names))
    self.assertIn(EventName.preapCruiseNotArmed, ev.names)


if __name__ == "__main__":
  unittest.main()
