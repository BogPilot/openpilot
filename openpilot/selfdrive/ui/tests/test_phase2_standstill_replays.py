"""Green Light / Lead Departed at a real stop.

The fixture holds a few stops cut from logged drives (numbers only, relative times). On the unfixed producer the
filtered speed dips a hair below zero once the car is stopped, which counted as bad data and wiped the evidence
(the "was following a lead" latch and the stop filter), so neither alert could fire. These tests replay those
stops tick by tick and also pin the small tolerances.
"""
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import sys
import unittest

MODULE_PATH = Path(__file__).parents[1] / "bogpilot" / "phase2_alerts.py"
spec = importlib.util.spec_from_file_location("phase2_alerts_replays", MODULE_PATH)
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)

FIXTURE = Path(__file__).parent / "fixtures" / "phase2_standstill_replays.json"
MODEL_T = tuple(10. * (i / 32) ** 2 for i in range(33))


def replay(ticks, producer=None):
  """ticks: [dt_from_start, standstill, v_ego, lead, d_rel, v_rel, v_lead, lead_id, model_x_last, model_v_last4, model_age]"""
  p = producer or m.Phase2Alerts()
  fired = []
  end = None
  for t, standstill, v_ego, lead, d_rel, v_rel, v_lead, lead_id, x_last, v_last4, _age in ticks:
    mv = (v_last4[0],) * 29 + tuple(v_last4)
    s = m.AlertInput(t, bool(standstill), "drive", v_ego, (0.,) * 32 + (x_last,), mv, MODEL_T, bool(lead), d_rel, v_rel, v_lead,
                     lead_id=lead_id)
    for key in p.update(s):
      fired.append((key, t, bool(standstill)))
    if standstill:
      end = t
  return fired, end


def stop_trace(v_ego_stopped, x_last=0., lead=True, lead_id=3, with_gap=False):
  """8 s of approach behind a lead, then a stop of 4 s; the lead pulls away at 2 s into the stop."""
  ticks = []
  t = 0.
  for i in range(160):
    v = max(5. * (1 - i / 160.), 0.)
    ticks.append([t, 0, v, 1, 8., 0., 0., lead_id, 12., (4.,) * 4, 0.]); t += .05
  for i in range(80):
    moving = i >= 40
    d = 6. + (0.9 * (i - 40) * .05 * (i - 40) * .05 * 10 if moving else 0.)
    ticks.append([t, 1, v_ego_stopped(i), 1, d, 0., (i - 40) * .05 * 1.2 if moving else 0., lead_id, x_last, (0.,) * 4, 0.]); t += .05
  return ticks


class TestStoppedEvidence(unittest.TestCase):
  def test_floor_constants_are_small(self):
    self.assertTrue(-0.1 < m.V_EGO_FLOOR < 0)
    self.assertTrue(-5 < m.MODEL_LENGTH_FLOOR < 0)

  def test_lead_departed_survives_filtered_speed_dipping_below_zero(self):
    for dip in (-1e-9, -0.004, -0.0116):
      with self.subTest(dip=dip):
        fired, _ = replay(stop_trace(lambda i: dip if i % 3 else 0.))
        self.assertEqual([k for k, _, st in fired], ["LeadDepartingAlert"])
        self.assertTrue(fired[0][2], "fires while the car is still stopped")

  def test_green_survives_filtered_speed_dipping_below_zero(self):
    ticks = []
    t = 0.
    for i in range(120):
      ticks.append([t, 1, -0.003 if i % 3 else 0., 0, 0., 0., 0., -1, -0.05 if i % 5 else 0.02, (0.,) * 4, 0.]); t += .05
    for i in range(10):
      ticks.append([t, 1, -0.003 if i % 2 else 0., 0, 0., 0., 0., -1, 70., (6.,) * 4, 0.]); t += .05
    fired, _ = replay(ticks)
    self.assertEqual([k for k, _, _ in fired], ["GreenLightAlert"])

  def test_model_expecting_to_stay_put_is_not_bad_data(self):
    p = m.Phase2Alerts()
    s = m.AlertInput(0., True, "drive", 0., (0., -0.05), (0., 0.), (0., 10.), False, 0., 0., 0.)
    self.assertTrue(p.usable(s))
    self.assertTrue(p.usable(replace(s, v_ego=-0.0116)))

  def test_clearly_backwards_still_discards_evidence(self):
    base = m.AlertInput(0., True, "drive", 0., (0., 20.), (0., 0.), (0., 10.), False, 0., 0., 0.)
    p = m.Phase2Alerts()
    self.assertFalse(p.usable(replace(base, v_ego=-0.2)))
    self.assertFalse(p.usable(replace(base, model_x=(0., -5.))))
    self.assertFalse(p.usable(replace(base, gear="reverse")))
    # and a real dropout of the data at the stop still wipes the latch (existing contract)
    fired, _ = replay(stop_trace(lambda i: 0.))
    self.assertEqual([k for k, _, _ in fired], ["LeadDepartingAlert"])
    ticks = stop_trace(lambda i: 0.)
    ticks[170][2] = -0.5
    fired, _ = replay(ticks)
    self.assertEqual(fired, [])


class TestLoggedStops(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.cases = {c["name"]: c["ticks"] for c in json.loads(FIXTURE.read_text())}

  def keys(self, name):
    fired, end = replay(self.cases[name])
    return [(k, st) for k, _, st in fired]

  def test_lead_departed_at_logged_stops(self):
    for name in ("lead_departed_close_lead_a", "lead_departed_close_lead_b"):
      with self.subTest(name=name):
        self.assertEqual(self.keys(name), [("LeadDepartingAlert", True)])

  def test_green_light_at_logged_stops(self):
    for name in ("green_light_no_lead_a", "green_light_no_lead_b"):
      with self.subTest(name=name):
        self.assertEqual(self.keys(name), [("GreenLightAlert", True)])

  def test_no_alert_when_lead_stays(self):
    self.assertEqual(self.keys("control_lead_stays_no_alert"), [])


if __name__ == "__main__":
  unittest.main()
