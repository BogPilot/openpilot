"""Pre-AP pedal long: after the 0.5 s engage ramp, the positive accel request stays under the personality envelope at the
current speed (before, only LongControl's generic 2.0 m/s^2 applied, and the panda cannot bound accel on the pedal)."""
import ast
from pathlib import Path

import pytest

from openpilot.selfdrive.car.tesla.preap import long_controller as lc
from openpilot.selfdrive.car.tesla.preap.accel_limits import cap_preap_accel_request, get_preap_accel_limits
from openpilot.selfdrive.car.tesla.preap.vdas_constants import ACCEL_PREAP_BP, ACCEL_PREAP_PROFILES

SPEEDS = [0.5 * i for i in range(0, 91)]


def test_envelope_peak_is_well_under_the_generic_limit():
  assert max(max(p) for p in ACCEL_PREAP_PROFILES.values()) <= 1.1 < 2.0


@pytest.mark.parametrize("personality", [0, 1, 2])
def test_positive_requests_are_capped_at_the_envelope(personality):
  for v in SPEEDS:
    _, a_max = get_preap_accel_limits(v, personality)
    assert cap_preap_accel_request(2.0, v, personality) == pytest.approx(a_max)
    assert cap_preap_accel_request(a_max - 0.05, v, personality) == pytest.approx(a_max - 0.05)


@pytest.mark.parametrize("personality", [0, 1, 2])
def test_braking_requests_are_unchanged(personality):
  for v in SPEEDS:
    for a in (-3.5, -1.5, -0.2, 0.0):
      assert cap_preap_accel_request(a, v, personality) == a


def test_unknown_personality_uses_standard():
  assert cap_preap_accel_request(2.0, 10.0, 7) == pytest.approx(get_preap_accel_limits(10.0, 1)[1])


def test_the_cap_runs_on_every_enabled_frame_after_the_ramp():
  tree = ast.parse(Path(lc.__file__).read_text())
  found = False
  for node in ast.walk(tree):
    if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "in_engage_grace":
      calls = [n for n in ast.walk(ast.Module(body=node.orelse, type_ignores=[])) if isinstance(n, ast.Call)]
      found = found or any(getattr(c.func, "id", None) == "cap_preap_accel_request" for c in calls)
  assert found
  assert ACCEL_PREAP_BP[0] == 0.0
