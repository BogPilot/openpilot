"""Green Light release bound: a model that expects 30-50 m over its 10 s horizon, once the car had stop evidence."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest

MODULE_PATH = Path(__file__).parents[1] / "bogpilot" / "phase2_alerts.py"
spec = importlib.util.spec_from_file_location("phase2_alerts_green_release", MODULE_PATH)
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)
FIXTURE = Path(__file__).parent / "fixtures" / "phase2_green_release_replays.json"
MODEL_T = tuple(10. * (i / 32) ** 2 for i in range(33))


def run(ticks):
  p = m.Phase2Alerts()
  out = []
  for t, standstill, v_ego, lead, d_rel, v_rel, v_lead, lead_id, x_last, v_last4, _age in ticks:
    s = m.AlertInput(t, bool(standstill), "drive", v_ego, (0.,) * 32 + (x_last,), (v_last4[0],) * 29 + tuple(v_last4), MODEL_T,
                     bool(lead), d_rel, v_rel, v_lead, lead_id=lead_id)
    out += [(k, bool(standstill)) for k in p.update(s)]
  return out


def synthetic(x_release):
  ticks = []
  t = 0.
  for i in range(40):
    ticks.append([t, 1, 0., 0, 0., 0., 0., -1, 0.3, (0.,) * 4, 0.]); t += .05
  for i in range(6):
    ticks.append([t, 1, 0., 0, 0., 0., 0., -1, x_release, (3.,) * 4, 0.]); t += .05
  return ticks


class TestGreenRelease(unittest.TestCase):
  def test_release_bound_is_between_stopped_and_cruising(self):
    self.assertTrue(0 < m.GREEN_RELEASE_M_PER_S < 5)

  def test_30_to_50_m_counts_as_release(self):
    for x in (31., 40., 49.):
      with self.subTest(x=x):
        self.assertEqual(run(synthetic(x)), [("GreenLightAlert", True)])

  def test_short_model_move_is_not_release(self):
    for x in (0.3, 10., 25., 29.):
      with self.subTest(x=x):
        self.assertEqual(run(synthetic(x)), [])

  def test_logged_stops_with_a_30_to_50_m_release(self):
    for case in json.loads(FIXTURE.read_text()):
      with self.subTest(name=case["name"]):
        self.assertEqual(run(case["ticks"]), [("GreenLightAlert", True)])


if __name__ == "__main__":
  unittest.main()
