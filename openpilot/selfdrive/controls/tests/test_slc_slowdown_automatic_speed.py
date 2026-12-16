"""Speed Limit Controller slowdown keeps 0.09 g with automatic speed (phase3_speed_control.SLC_SLOWDOWN_FLOOR_MS2).

With automatic speed the planner's cruise candidate otherwise uses the stock A_CRUISE_MIN floor (-1.2 m/s^2, 0.12 g). A set
speed lowered by the SLC is approached at -0.875 m/s^2 (0.09 g), the SLC slowdown it had before automatic speed; a set the
driver lowered keeps the stock floor. Needs the native planner (MPC library), so it runs on AGNOS and skips elsewhere.
"""
import pytest

try:
  from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
  from openpilot.selfdrive.controls.lib import phase3_speed_control as sc
  from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
  from openpilot.selfdrive.controls.tests.test_phase3_speed_control_wiring import isolated, native_store, planner  # noqa: F401
  from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, msgs
  from openpilot.selfdrive.ui.layouts.settings import phase3_speed_control_settings as ss
  from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import ap1_cp
except ImportError as e:   # dlopen of the native MPC / msgq libraries fails off-device
  pytest.skip(f"native planner unavailable: {e}", allow_module_level=True)

@pytest.fixture(autouse=True)
def slc_keys_cleared():
  """The planner tests switch the SLC on in the shared params: clear them afterwards so later tests start from the default."""
  yield
  from openpilot.common.params import Params
  for k in (*sc.SLC_KEYS, "PreviousSpeedLimit"):
    try:
      Params().remove(k)
    except Exception:
      pass


LIMIT = 20.0   # m/s posted limit (44.7 mph); SLC sets about limit + 5 mph


def test_floor_is_0_09_g():
  assert sc.SLC_SLOWDOWN_FLOOR_MS2 == pytest.approx(-0.875)
  assert abs(sc.SLC_SLOWDOWN_FLOOR_MS2) / 9.81 == pytest.approx(0.089, abs=0.001)


def test_cruise_candidate_floor_with_and_without_the_slc_floor():
  cp = ap1_cp()
  def settle(slc_floor):
    a = 0.0
    for _ in range(200):
      a = lp.get_cruise_accel(True, 20.0, 28.0, a, 0.0, cp, 0.05, -0.3, True, slc_floor=slc_floor)
    return a
  assert settle(sc.SLC_SLOWDOWN_FLOOR_MS2) == pytest.approx(-0.875, abs=1e-6)
  assert settle(None) == pytest.approx(lp.A_CRUISE_MIN, abs=1e-6)
  # Manual speed (e2e False) never uses it: the profile / stock floor applies as before.
  a = 0.0
  for _ in range(200):
    a = lp.get_cruise_accel(False, 20.0, 28.0, a, 0.0, cp, 0.05, -0.3, True, slc_floor=sc.SLC_SLOWDOWN_FLOOR_MS2)
  assert a == pytest.approx(lp.A_CRUISE_MIN, abs=1e-6)


def _drive(p, v, v_cruise, limit, frames=120):
  out = []
  for _ in range(frames):
    m = msgs(v, v_cruise, experimental=False, e2e_accel=0.0)
    m['carState'].bogpilot.dashboardSpeedLimit = float(limit)
    p.update(SM(m))
    out.append(float(p.output_a_target))
  return out


def test_planner_slows_for_a_lower_posted_limit_at_0_09_g():
  s = native_store()
  ed = ss.SlcEditor(ap1_cp(), s, lambda: True)
  assert ed.write("SpeedLimitController", True)
  p = planner(s)
  assert p.automatic_speed
  out = _drive(p, v=28.0, v_cruise=30.0, limit=LIMIT)    # 62.6 mph, set 67 mph, posted 45 mph
  assert p.speed_control.slc_capping
  assert min(out) == pytest.approx(-0.875, abs=0.02)


def test_a_driver_set_below_the_speed_keeps_the_stock_floor():
  s = native_store()
  ed = ss.SlcEditor(ap1_cp(), s, lambda: True)
  assert ed.write("SpeedLimitController", True)
  p = planner(s)
  out = _drive(p, v=28.0, v_cruise=20.0, limit=0.0)      # no posted limit, set 45 mph below the speed
  assert not p.speed_control.slc_capping
  assert min(out) == pytest.approx(lp.A_CRUISE_MIN, abs=0.02)
