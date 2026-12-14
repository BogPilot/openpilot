"""Shared usable-fix test (system/bogpilot/gps_fix.py): a comma 3X qcomgpsd fix reports no horizontal accuracy (0.0)
and is judged on its fix flag and position; a u-blox fix keeps the accuracy limit; the mapd feed and the no-GPS icon
use this one helper."""
import math

from openpilot.cereal import messaging
from openpilot.system.bogpilot import gps_fix as G

QCOM, UBLOX = "qcomdiag", "ublox"
OK = {"has_fix": True, "lat": 10.0, "lon": 20.0}


def usable(h_acc, source, **kw):
  return G.position_usable(**{**OK, **kw}, h_acc=h_acc, source=source)


def test_qcom_fix_without_accuracy_is_usable():
  assert usable(0.0, QCOM)
  assert usable(0, QCOM)


def test_qcom_fix_still_needs_flag_and_sane_position():
  for kw in ({"has_fix": False}, {"lat": 0.0, "lon": 0.0}, {"lat": 90.5}, {"lon": -180.5}, {"lat": math.nan},
             {"lon": None}, {"lat": math.inf}):
    assert not usable(0.0, QCOM, **kw), kw
  for acc in (math.nan, math.inf, None, "x", -1.0):
    assert not usable(acc, QCOM), acc


def test_qcom_reported_accuracy_keeps_the_limit():
  # if qcomgpsd ever fills the field, a real value is judged like any other
  assert usable(5.0, QCOM) and usable(G.MAX_HORIZONTAL_ACCURACY_M, QCOM)
  assert not usable(G.MAX_HORIZONTAL_ACCURACY_M + 0.01, QCOM)


def test_ublox_and_unknown_sources_unchanged():
  for src in (UBLOX, None, "external", "car"):
    assert not usable(0.0, src), src
    assert usable(4.0, src), src
    assert usable(G.MAX_HORIZONTAL_ACCURACY_M, src), src
    assert not usable(G.MAX_HORIZONTAL_ACCURACY_M + 0.01, src), src
    assert not usable(-1.0, src), src


def test_real_messages_from_both_receivers():
  q = messaging.new_message("gpsLocation").gpsLocation
  q.source = "qcomdiag"
  q.hasFix, q.latitude, q.longitude = True, 10.0, 20.0           # horizontalAccuracy left unset, as qcomgpsd does
  assert q.horizontalAccuracy == 0.0
  assert G.position_usable(q.hasFix, q.latitude, q.longitude, q.horizontalAccuracy, q.source)
  u = messaging.new_message("gpsLocationExternal").gpsLocationExternal
  u.source = "ublox"
  u.hasFix, u.latitude, u.longitude = True, 10.0, 20.0
  assert not G.position_usable(u.hasFix, u.latitude, u.longitude, u.horizontalAccuracy, u.source)
  u.horizontalAccuracy = 3.5
  assert G.position_usable(u.hasFix, u.latitude, u.longitude, u.horizontalAccuracy, u.source)


def test_one_helper_for_the_feed_and_the_icon():
  from openpilot.system.bogpilot.osm import gps_feed
  assert gps_feed.position_usable is G.position_usable
  assert gps_feed.MAX_HORIZONTAL_ACCURACY_M == G.MAX_HORIZONTAL_ACCURACY_M == 30.0
  try:
    from openpilot.selfdrive.ui.onroad.bogpilot import no_gps_indicator as NG
  except ImportError:
    return                     # branches without the no-GPS icon
  assert NG.position_usable is G.position_usable
  assert NG.MAX_HORIZONTAL_ACCURACY_M == G.MAX_HORIZONTAL_ACCURACY_M


def test_pure_module():
  import ast
  import pathlib
  tree = ast.parse(pathlib.Path(G.__file__).read_text())
  mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
  mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
  assert mods <= {"__future__", "math"}
