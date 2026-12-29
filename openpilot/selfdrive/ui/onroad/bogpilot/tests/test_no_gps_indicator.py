"""No-GPS icon: debounced visibility (no fix, fix, a fix that comes and goes), onroad only, the usable-fix test shared
with the mapd position feed, the GPS service on u-blox and qcom devices, the 3X and comma 4 spots, and nothing drawn
while hidden. Headless: draw calls are recorded."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pyray as rl

from openpilot.selfdrive.ui.onroad.bogpilot import no_gps_indicator as NG
from openpilot.selfdrive.ui.onroad.bogpilot import c4_layout as C4
from openpilot.selfdrive.ui.onroad.bogpilot import style as ST

HERE = Path(__file__).resolve().parents[1]
UI = HERE.parents[1]


def run(ind, steps, onroad=True):
  """steps: list of (t, fix_ok); returns the visibility after each step."""
  return [ind.update(t, onroad, fix) for t, fix in steps]


class TestVisibility(unittest.TestCase):
  def test_no_fix_shows_after_debounce(self):
    ind = NG.NoGpsIndicator()
    vis = run(ind, [(t / 10, False) for t in range(0, 61)])
    self.assertEqual(NG.SHOW_AFTER_S, 1.0)
    self.assertFalse(any(vis[:10]))        # 0 .. 0.9 s: still hidden
    self.assertTrue(all(vis[10:]))         # 1.0 s on: shown

  def test_fix_hides_after_hold(self):
    ind = NG.NoGpsIndicator()
    run(ind, [(0.0, False), (5.0, False)])
    self.assertTrue(ind.visible)
    vis = run(ind, [(5.0 + t / 10, True) for t in range(1, 31)])
    self.assertTrue(all(vis[:19]))         # fix held < 2 s: still shown
    self.assertFalse(any(vis[20:]))        # held 2 s: hidden

  def test_fix_from_the_start_never_shows(self):
    ind = NG.NoGpsIndicator()
    self.assertFalse(any(run(ind, [(t / 10, True) for t in range(0, 200)])))

  def test_flicker_does_not_flicker_the_icon(self):
    # fix alternating every 0.5 s (and every 0.9 s): neither debounce completes, the icon keeps its state
    for period in (0.5, 0.9):
      ind = NG.NoGpsIndicator()
      steps = [(t / 10, int(t / 10 / period) % 2 == 0) for t in range(0, 300)]
      self.assertFalse(any(run(ind, steps)), period)
      ind = NG.NoGpsIndicator()
      run(ind, [(0.0, False), (5.0, False)])
      steps = [(5.0 + t / 10, int(t / 10 / period) % 2 == 0) for t in range(1, 300)]
      self.assertTrue(all(run(ind, steps)), period)

  def test_short_dropout_does_not_show(self):
    ind = NG.NoGpsIndicator()
    vis = run(ind, [(t / 10, not (100 <= t < 109)) for t in range(0, 300)])   # 0.9 s without a fix
    self.assertFalse(any(vis))
    vis = run(NG.NoGpsIndicator(), [(t / 10, not (100 <= t < 111)) for t in range(0, 300)])   # 1.1 s without a fix
    self.assertTrue(any(vis))

  def test_offroad_hidden_and_reset(self):
    ind = NG.NoGpsIndicator()
    run(ind, [(0.0, False), (6.0, False)])
    self.assertTrue(ind.visible)
    self.assertFalse(ind.update(7.0, False, False))
    self.assertFalse(ind.visible)
    # next drive: the debounce starts again
    self.assertFalse(ind.update(8.0, True, False))
    self.assertFalse(ind.update(8.9, True, False))
    self.assertTrue(ind.update(9.0, True, False))

  def test_slash_blinks_1s(self):
    ind = NG.NoGpsIndicator()
    self.assertFalse(ind.slash_on(0.0))
    run(ind, [(0.0, False), (5.0, False)])
    self.assertEqual([ind.slash_on(5.0 + t) for t in (0.0, 0.5, 1.0, 1.5, 2.0, 3.2)], [True, True, False, False, True, False])


def gps(has_fix=True, lat=10.0, lon=20.0, acc=5.0, speed=10.0, bearing=90.0):
  return NS(hasFix=has_fix, latitude=lat, longitude=lon, horizontalAccuracy=acc, speed=speed, bearingDeg=bearing)


def sm_with(service, msg, recv_frame=10, recv_time=100.0, valid=True):
  return _SM(service, msg, recv_frame, recv_time, valid)


class _SM:
  def __init__(self, service, msg, recv_frame, recv_time, valid):
    self.data = {service: msg}
    self.recv_frame, self.valid, self.recv_time = {service: recv_frame}, {service: valid}, {service: recv_time}

  def __getitem__(self, k):
    return self.data[k]


class TestFixUsable(unittest.TestCase):
  def test_usable_fix_on_either_service(self):
    for svc in ("gpsLocation", "gpsLocationExternal"):
      self.assertTrue(NG.fix_usable(sm_with(svc, gps()), svc, 5, 100.5), svc)

  def test_not_usable(self):
    svc = "gpsLocation"
    cases = {
      "no fix flag": sm_with(svc, gps(has_fix=False)),
      "poor accuracy": sm_with(svc, gps(acc=80.0)),
      "null island": sm_with(svc, gps(lat=0.0, lon=0.0)),
      "previous drive": sm_with(svc, gps(), recv_frame=3),
      "invalid": sm_with(svc, gps(), valid=False),
      "stale": sm_with(svc, gps(), recv_time=97.0),
    }
    for name, sm in cases.items():
      self.assertFalse(NG.fix_usable(sm, svc, 5, 100.5), name)

  def test_wrong_or_missing_service_is_no_fix(self):
    self.assertFalse(NG.fix_usable(sm_with("gpsLocation", gps()), "gpsLocationExternal", 5, 100.5))

  def test_same_test_as_the_mapd_feed(self):
    from openpilot.system.bogpilot.osm import gps_feed
    self.assertEqual(NG.MAX_HORIZONTAL_ACCURACY_M, gps_feed.MAX_HORIZONTAL_ACCURACY_M)
    nan, inf = float("nan"), float("inf")
    n = 0
    for fix in (True, False, 0, 1, None):
      for lat in (10.0, 0.0, -90.0, 90.0, 90.5, -91.0, nan, inf, None, "x"):
        for lon in (20.0, 0.0, 180.0, -180.5, nan, None):
          for acc in (5.0, 0.0, -1.0, 30.0, 30.01, 500.0, nan, None):
            for speed, bearing in ((10.0, 90.0), (0.0, 0.0), (None, None)):
              want = gps_feed.validate_fix(lat, lon, fix, acc, speed, bearing) is not None
              self.assertEqual(NG.position_usable(fix, lat, lon, acc), want, (fix, lat, lon, acc, speed, bearing))
              n += 1
    self.assertGreater(n, 5000)


class TestQcomFix(unittest.TestCase):
  """QCOM_0: comma 3X qcomgpsd fixes carry horizontalAccuracy 0.0 (never filled); they count as a fix, u-blox 0.0 does not."""

  def test_qcom_fix_without_accuracy_is_usable(self):
    q = gps(acc=0.0)
    q.source = "qcomdiag"
    self.assertTrue(NG.fix_usable(sm_with("gpsLocation", q), "gpsLocation", 5, 100.5))
    q.hasFix = False
    self.assertFalse(NG.fix_usable(sm_with("gpsLocation", q), "gpsLocation", 5, 100.5))

  def test_qcom_fix_still_stale_and_drive_checked(self):
    q = gps(acc=0.0)
    q.source = "qcomdiag"
    self.assertFalse(NG.fix_usable(sm_with("gpsLocation", q, recv_time=97.0), "gpsLocation", 5, 100.5))
    self.assertFalse(NG.fix_usable(sm_with("gpsLocation", q, recv_frame=3), "gpsLocation", 5, 100.5))
    self.assertFalse(NG.fix_usable(sm_with("gpsLocation", q, valid=False), "gpsLocation", 5, 100.5))

  def test_ublox_zero_accuracy_still_no_fix(self):
    u = gps(acc=0.0)
    u.source = "ublox"
    self.assertFalse(NG.fix_usable(sm_with("gpsLocationExternal", u), "gpsLocationExternal", 5, 100.5))

  def test_icon_clears_on_a_qcom_drive(self):
    q = gps(acc=0.0)
    q.source = "qcomdiag"
    ind = NG.NoGpsIndicator()
    vis = [ind.update(100.0 + t / 10, True, NG.fix_usable(sm_with("gpsLocation", q, recv_time=100.0 + t / 10), "gpsLocation", 5,
                                                         100.0 + t / 10)) for t in range(100)]
    self.assertFalse(any(vis))

  def test_same_test_as_the_mapd_feed_with_sources(self):
    from openpilot.system.bogpilot.osm import gps_feed
    for src in ("qcomdiag", "ublox", None):
      for fix in (True, False):
        for lat, lon in ((10.0, 20.0), (0.0, 0.0), (91.0, 20.0)):
          for acc in (0.0, 5.0, 30.01, float("nan")):
            want = gps_feed.validate_fix(lat, lon, fix, acc, 10.0, 90.0, src) is not None
            self.assertEqual(NG.position_usable(fix, lat, lon, acc, src), want, (src, fix, lat, lon, acc))


class TestGpsService(unittest.TestCase):
  """ui_state subscribes to the receiver that publishes: u-blox gpsLocationExternal, otherwise qcomgpsd gpsLocation."""

  def test_service_choice(self):
    from openpilot.common.gps import get_gps_location_service
    self.assertEqual(get_gps_location_service(NS(get_bool=lambda k: k == "UbloxAvailable")), "gpsLocationExternal")
    self.assertEqual(get_gps_location_service(NS(get_bool=lambda k: False)), "gpsLocation")

  def test_ui_state_one_gps_subscription_from_the_shared_choice(self):
    src = (UI / "ui_state.py").read_text()
    self.assertIn("self.gps_service: str = get_gps_location_service(self.params)", src)
    tree = ast.parse(src)
    lists = [n for n in ast.walk(tree) if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "_ui_services" for t in n.targets)]
    self.assertEqual(len(lists), 1)
    names = [ast.unparse(e) for e in lists[0].value.elts]
    self.assertIn("self.gps_service", names)
    self.assertFalse([n for n in names if "gpsLocation" in n])

  def test_no_reads_of_its_own(self):
    src = (HERE / "no_gps_indicator.py").read_text()
    for word in ("SubMaster(", "Params(", "open(", "/sys/", "socket"):
      self.assertNotIn(word, src)
    hud = (HERE / "bogpilot_hud.py").read_text()
    self.assertEqual(hud.count("SubMaster("), HUD_SUBMASTERS)   # unchanged from the base


HUD_SUBMASTERS = 1


DESIGN_W, DESIGN_H = 2160.0, 1080.0
LAYOUTS = [(30, 30, 2100, 1020), (330, 30, 1800, 1020)]


def overlap(a, b):
  return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


class TestSpots(unittest.TestCase):
  def test_3x_beside_record_button_and_mirrored(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import pedals as PED
    for c in LAYOUTS:
      content = rl.Rectangle(*c)
      s = min(1.0, content.width / DESIGN_W, content.height / DESIGN_H)
      ww = content.width / s
      for rhd in (False, True):
        hit = ST.record_hit_rect(content, s, ww, rhd)
        cx, cy = ST.nogps_center(content, s, ww, rhd)
        self.assertAlmostEqual(cy, hit.y + hit.height / 2, places=2)
        gap = (cx - (hit.x + hit.width / 2)) * (-1 if rhd else 1)
        self.assertAlmostEqual(gap, (ST.NOGPS_CX - ST.REC_CX) * s, places=2)
        d = ST.REC_DIAMETER * s
        icon = (cx - d / 2, cy - d / 2, d, d)
        rec = (hit.x + hit.width / 2 - d / 2, hit.y + hit.height / 2 - d / 2, d, d)
        self.assertFalse(overlap(icon, rec))
        self.assertFalse(overlap(icon, PED.screen_rect(content, s, ww, rhd)))
        self.assertTrue(content.x <= icon[0] and icon[0] + d <= content.x + content.width)

  def test_comma4_spot_clear_of_everything(self):
    r = C4.nogps_rect()
    self.assertTrue(0 <= r[0] and r[2] <= C4.VIEW_W and 0 <= r[1] and r[3] <= C4.SCREEN_H)   # inside the camera view
    for name, o in (("record", C4.record_rect()), ("personality", C4.personality_rect()), ("gauge", C4.gauge_rect()),
                    ("pill", C4.PILL), ("dm", C4.DM_ICON), ("alert text", C4.ALERT_TEXT_ZONE)):
      self.assertFalse(r[0] < o[2] and o[0] < r[2] and r[1] < o[3] and o[1] < r[3], name)
    self.assertEqual(C4.NOGPS_CY, C4.REC_CY)
    self.assertEqual(C4.NOGPS_D, C4.REC_D)


class TestHiddenIsNotDrawn(unittest.TestCase):
  def render_c4(self, shown):
    from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
    from openpilot.selfdrive.ui.onroad.bogpilot import c4_paint as C4P
    painted = []

    def rec(name):
      return lambda *a, **k: painted.append((name, a)) or {}
    ti = NS(_txt_turn_intent_left="L", _txt_turn_intent_right="R", _turn_intent_direction=0,
            _turn_intent_alpha_filter=NS(x=0.0), _turn_intent_rotation_filter=NS(x=0.0))
    ind = NG.NoGpsIndicator()
    run(ind, [(0.0, False), (5.0, False)])
    hud = NS(bp_c4_layout={}, _can_draw_top_icons=True, _show_wheel_critical=False, bp_c4_gauge=None,
             _bp_c4_personality=lambda: (NS(personality=1), False), _bp_c4_border=lambda *a: None,
             _bp_c4_pill_inputs=lambda: None, _turn_intent=ti, bp_c4_nogps=shown, _bp_c4_nogps_ind=ind)
    names = ("paint_pill", "paint_gauge", "paint_personality_button", "paint_turn_intent", "paint_no_gps_indicator")
    with mock.patch.multiple(C4P, **{n: rec(n) for n in names}):
      H.BogPilotMiciHudRenderer._bp_render_c4(hud, NS(x=0.0, y=0.0, width=476.0, height=240.0))
    return [p for p in painted if p[0] == "paint_no_gps_indicator"]

  def test_comma4(self):
    self.assertEqual(self.render_c4(False), [])
    self.assertEqual(len(self.render_c4(True)), 1)

  def test_3x(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
    for shown in (False, True):
      calls = []
      ind = NG.NoGpsIndicator()
      hud = NS(bp_pedals=None, bp_rhd=False, bp_extra_keepouts=[], bp_nogps=shown, _bp_nogps=ind,
               _bp_extras=NS(get=lambda lon: (None, False)))
      with mock.patch.object(H.R, "paint_no_gps_indicator", lambda *a: calls.append(a)):
        H.BogPilotHudRenderer._bp_render_extras(hud, rl.Rectangle(30, 30, 2100, 1020))
      self.assertEqual(len(calls), 1 if shown else 0)
      self.assertEqual(len(hud.bp_extra_keepouts), 1 if shown else 0)

  def test_painter_scales(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import redesign as R
    circles = []
    with mock.patch.object(R, "fill_circle", lambda cx, cy, r, c: circles.append(r)), \
         mock.patch.object(R, "stroke_circle", lambda *a: None), mock.patch.object(R, "line", lambda *a: None), \
         mock.patch.object(R, "polyline", lambda *a, **k: None), mock.patch.object(R.rl, "draw_rectangle_rec", lambda *a: None), \
         mock.patch.object(R.rl, "draw_rectangle_lines_ex", lambda *a: None):
      R.paint_no_gps_indicator(0, 0, True)
      R.paint_no_gps_indicator(0, 0, True, 40)
    self.assertAlmostEqual(circles[0], R.REC_DIAMETER / 2 - 2)     # unchanged at the default size
    self.assertAlmostEqual(circles[1], 20 - 2 * 40 / R.REC_DIAMETER)


class TestHudWiring(unittest.TestCase):
  def test_update_reads_ui_state_service(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
    fake = NS(gps_service="gpsLocation", started=True, started_frame=5, sm=sm_with("gpsLocation", gps(), recv_time=100.0))
    ind = NG.NoGpsIndicator()
    with mock.patch.object(H, "ui_state", fake):
      self.assertFalse(H.update_no_gps(ind, 100.5))
      self.assertTrue(ind._since is None)          # a usable fix: nothing pending
      fake.gps_service = "gpsLocationExternal"     # a service with no messages = no fix
      H.update_no_gps(ind, 100.5)
      self.assertFalse(H.update_no_gps(ind, 101.4))   # under the 1.0 s show delay
      self.assertTrue(H.update_no_gps(ind, 101.5))    # 1.0 s without a fix: shown
      fake.started = False
      self.assertFalse(H.update_no_gps(ind, 106.0))


class _PSM:
  """bogpilotCarState on the HUD's plan socket (or the UI SubMaster)."""
  def __init__(self, ok=True, recv_time=100.0, valid=True):
    self.data = {"bogpilotCarState": NS(carGpsOk=ok)}
    self.recv_time, self.valid = {"bogpilotCarState": recv_time}, {"bogpilotCarState": valid}

  def __getitem__(self, k):
    return self.data[k]


class TestCarGpsFix(unittest.TestCase):
  """Safety invariant: the no-GPS icon MUST only clear when gpsLocation / gpsLocationExternal (the exact stream
  mapd v2 consumes) has a fresh, valid fix. bogpilotCarState.carGpsOk alone must NEVER hide the icon."""

  def test_no_car_fix_ok_shortcut(self):
    self.assertFalse(hasattr(NG, "car_fix_ok"))

  def test_car_gps_ok_alone_never_clears_icon(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
    # Even when bogpilotCarState.carGpsOk is True, silent or hasFix=False gpsLocation keeps the icon ON.
    no_comma = sm_with("gpsLocation", gps(has_fix=False), recv_time=100.0)
    fake = NS(gps_service="gpsLocation", started=True, started_frame=5, sm=no_comma)
    with mock.patch.object(H, "ui_state", fake):
      ind = NG.NoGpsIndicator()
      vis = [H.update_no_gps(ind, 100.0 + t / 10, _PSM(ok=True, recv_time=100.0 + t / 10), 90.0) for t in range(100)]
      self.assertTrue(vis[-1])                           # icon MUST show and stay ON while gpsLocation has no fix

    # Completely silent gpsLocation (recv_frame < started_frame) with carGpsOk=True -> icon MUST stay ON.
    silent = sm_with("gpsLocation", gps(has_fix=True), recv_frame=0, recv_time=0.0)
    fake_silent = NS(gps_service="gpsLocation", started=True, started_frame=5, sm=silent)
    with mock.patch.object(H, "ui_state", fake_silent):
      ind = NG.NoGpsIndicator()
      vis = [H.update_no_gps(ind, 100.0 + t / 10, _PSM(ok=True, recv_time=100.0 + t / 10), 90.0) for t in range(100)]
      self.assertTrue(vis[-1])

  def test_car_sourced_gps_location_clears_and_stale_restores_icon(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
    silent = sm_with("gpsLocation", gps(has_fix=False), recv_frame=0, recv_time=0.0)
    fake = NS(gps_service="gpsLocation", started=True, started_frame=5, sm=silent)
    with mock.patch.object(H, "ui_state", fake):
      ind = NG.NoGpsIndicator()
      # t = 100.0..107.9: gpsLocation silent, carGpsOk=True -> icon turns ON at 101.0
      for i in range(80):
        t = 100.0 + i / 10
        v = H.update_no_gps(ind, t, _PSM(ok=True, recv_time=t), 90.0)
      self.assertTrue(v)
      # t = 108.0..111.0: qcomgpsd fallback publishes gpsLocation (source=car, hasFix=True, hAcc=2.2)
      car_msg = NS(hasFix=True, latitude=10.0, longitude=20.0, horizontalAccuracy=2.2, speed=10.0, bearingDeg=90.0, source="car")
      for i in range(31):
        t = 108.0 + i / 10
        fake.sm = sm_with("gpsLocation", car_msg, recv_frame=10, recv_time=t)
        v = H.update_no_gps(ind, t, _PSM(ok=True, recv_time=t), 90.0)
        if i == 19:
          self.assertTrue(v)                             # under 2.0 s hide delay: still shown
      self.assertFalse(v)                                # held >= 2.0 s: cleared
      # t = 111.1..122.0: gpsLocation stops updating (frozen recv_time=111.0), carGpsOk stays True -> icon returns!
      fake.sm = sm_with("gpsLocation", car_msg, recv_frame=10, recv_time=111.0)
      for i in range(1, 110):
        t = 111.0 + i / 10
        v = H.update_no_gps(ind, t, _PSM(ok=True, recv_time=t), 90.0)
      self.assertTrue(v)                                 # stale gpsLocation -> icon MUST come back ON

  def test_hud_keeps_existing_submaster_count(self):
    hud = (HERE / "bogpilot_hud.py").read_text()
    self.assertEqual(hud.count("SubMaster("), HUD_SUBMASTERS)

  def test_ui_never_reads_the_car_gps_message(self):
    for name in ("no_gps_indicator.py", "bogpilot_hud.py"):
      src = (HERE / name).read_text()
      for word in ("bogpilotCarGps", "car_gps_check", "CAR_GPS_SERVICE", "carGpsOk"):
        self.assertNotIn(word, src, (name, word))


class TestFirstBootGpsService(unittest.TestCase):
  """First boot: UbloxAvailable is written by the manager after the UI has started. The UI re-reads it offroad (params
  thread) and swaps its one GPS subscription before the drive; onroad it never swaps."""

  def make(self, ublox, started=False):
    from openpilot.cereal import messaging
    from openpilot.selfdrive.ui.ui_state import UIState
    st = object.__new__(UIState)
    st.params = NS(get_bool=lambda k: k == "UbloxAvailable" and ublox[0])
    st.started = started
    st.gps_service = "gpsLocation"           # what a first boot starts with (param not saved yet)
    st._gps_service_wanted = "gpsLocation"
    st.sm = messaging.SubMaster(["deviceState", "carState", "gpsLocation"])
    return st

  def test_swaps_once_offroad_and_keeps_the_rest(self):
    ublox = [False]
    st = self.make(ublox)
    old = st.sm
    old.frame, old.recv_frame["deviceState"], old.seen["deviceState"], old.recv_time["carState"] = 77, 42, True, 12.5
    st._refresh_gps_service_wanted(); st._follow_gps_service()
    self.assertIs(st.sm, old)                                  # nothing saved yet / qcom: no swap
    ublox[0] = True                                            # the manager saves the u-blox receiver
    st._refresh_gps_service_wanted(); st._follow_gps_service()
    self.assertEqual(st.gps_service, "gpsLocationExternal")
    self.assertEqual(st.sm.services, ["deviceState", "carState", "gpsLocationExternal"])   # still one GPS socket
    self.assertNotIn("gpsLocation", st.sm.sock)
    self.assertEqual((st.sm.frame, st.sm.recv_frame["deviceState"], st.sm.seen["deviceState"], st.sm.recv_time["carState"]),
                     (77, 42, True, 12.5))
    swapped = st.sm
    for _ in range(5):                                         # no further swaps while it stays the same
      st._refresh_gps_service_wanted(); st._follow_gps_service()
    self.assertIs(st.sm, swapped)
    from openpilot.cereal import log
    msg = log.Event.new_message(gpsLocationExternal={"hasFix": True}, valid=True)
    st.sm.update_msgs(100.0, [msg.as_reader()])               # messages on the new service land
    self.assertTrue(st.sm.updated["gpsLocationExternal"] and st.sm["gpsLocationExternal"].hasFix)

  def test_never_swaps_onroad(self):
    ublox = [True]
    st = self.make(ublox, started=True)
    old = st.sm
    st._refresh_gps_service_wanted(); st._follow_gps_service()
    self.assertIs(st.sm, old)
    self.assertEqual(st.gps_service, "gpsLocation")
    st._gps_service_wanted = "gpsLocationExternal"             # even if a re-read slipped in, onroad keeps the socket
    st._follow_gps_service()
    self.assertIs(st.sm, old)
    st.started = False                                         # the next offroad moment swaps
    st._follow_gps_service()
    self.assertEqual(st.gps_service, "gpsLocationExternal")

  def test_wired_on_the_params_thread_and_before_the_frame_update(self):
    src = (UI / "ui_state.py").read_text()
    upd = src[src.index("  def update(self) -> None:"):src.index("  def _follow_gps_service")]
    self.assertLess(upd.index("self._follow_gps_service()"), upd.index("self.sm.update(0)"))
    params = src[src.index("  def update_params(self) -> None:"):]
    self.assertIn("self._refresh_gps_service_wanted()", params)
    follow = src[src.index("  def _follow_gps_service"):src.index("  def _swap_gps_service")]
    self.assertNotIn("self.params", follow)                    # the frame path never reads a param


if __name__ == "__main__":
  unittest.main()


class TestMapdV2Indicator(unittest.TestCase):
  def _plan_sm(self, expected=True, ready=False, valid=True, recv_frame=5, recv_time=10.0):
    plan = NS(cscMapExpected=expected, cscMapReady=ready)
    class _PlanSM:
      def __init__(self):
        self.recv_frame = {"bogpilotPlan": recv_frame}
        self.valid = {"bogpilotPlan": valid}
        self.recv_time = {"bogpilotPlan": recv_time}
      def __getitem__(self, k):
        return plan
    return _PlanSM()

  def pair(self):
    gps_ind, csc = NG.NoGpsIndicator(), NG.CscMapIndicator()
    def step(t, fix_ok=True, mapd_ok=True, onroad=True, expected=True):
      g = gps_ind.update(t, onroad, fix_ok)
      c = csc.update(t, onroad, fix_ok, mapd_ok, gps_icon=g, expected=expected)
      self.assertFalse(g and c, "the two icons share a slot")
      return g, c
    return gps_ind, csc, step

  def test_mapd_not_running_with_good_gps_shows_csc_map_icon(self):
    gps_ind, csc, step = self.pair()
    self.assertEqual(step(0.0, mapd_ok=False), (False, False))
    self.assertEqual(step(0.9, mapd_ok=False), (False, False))
    self.assertEqual(step(1.0, mapd_ok=False), (False, True))

  def test_gps_takes_precedence_over_mapd_v2(self):
    gps_ind, csc, step = self.pair()
    step(0.0, mapd_ok=False)
    self.assertEqual(step(1.0, mapd_ok=False), (False, True))
    # GPS drops while mapd is also down -> arrow hides at once; no-GPS icon after its own delay
    self.assertEqual(step(2.0, fix_ok=False, mapd_ok=False), (False, False))
    self.assertEqual(step(3.0, fix_ok=False, mapd_ok=False), (True, False))
    # GPS recovers while mapd is still catching up -> no arrow during GPS_RECOVERY_GRACE_S
    self.assertEqual(step(4.0, mapd_ok=False), (True, False))
    self.assertEqual(step(6.0, mapd_ok=False), (False, False))
    self.assertEqual(step(6.9, mapd_ok=False), (False, False))
    # If mapd is still broken past the grace -> separate arrow
    self.assertEqual(step(7.0, mapd_ok=False), (False, False))
    self.assertEqual(step(8.0, mapd_ok=False), (False, True))

  def test_mapd_stall_and_recovery_debounce(self):
    gps_ind, csc, step = self.pair()
    for i in range(20):
      self.assertEqual(step(i * 0.5), (False, False))
    self.assertEqual(step(10.0, mapd_ok=False), (False, False))
    self.assertEqual(step(10.9, mapd_ok=False), (False, False))
    self.assertEqual(step(11.0, mapd_ok=False), (False, True))
    self.assertEqual(step(15.0), (False, True))
    self.assertEqual(step(16.9), (False, True))
    self.assertEqual(step(17.0), (False, False))

  def test_disabling_csc_or_going_offroad_hides_csc_map_icon_at_once(self):
    gps_ind, csc, step = self.pair()
    step(0.0, mapd_ok=False)
    self.assertEqual(step(1.0, mapd_ok=False), (False, True))
    self.assertEqual(step(1.1, mapd_ok=True, expected=False), (False, False))
    step(2.0, mapd_ok=False)
    self.assertEqual(step(3.0, mapd_ok=False), (False, True))
    self.assertEqual(step(3.1, mapd_ok=False, onroad=False), (False, False))

  def test_csc_map_cross_out_blinks_one_second_on_one_second_off(self):
    gps_ind, csc, step = self.pair()
    self.assertFalse(csc.slash_on(0.0))
    step(0.0, mapd_ok=False)
    step(1.0, mapd_ok=False)
    self.assertEqual(NG.BLINK_S, 1.0)
    self.assertTrue(csc.slash_on(1.0))
    self.assertTrue(csc.slash_on(1.99))
    self.assertFalse(csc.slash_on(2.0))
    self.assertFalse(csc.slash_on(2.99))
    self.assertTrue(csc.slash_on(3.0))

  def test_hud_update_csc_map_reads_plan(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
    for expected, ready, stale, want in ((True, False, False, True), (True, True, False, False),
                                         (True, True, True, True), (False, False, False, False),
                                         (False, False, True, False)):
      csc = NG.CscMapIndicator()
      out = None
      for t in (100.0, 100.5, 101.0):
        fake = NS(gps_service="gpsLocation", started=True, started_frame=5, sm=sm_with("gpsLocation", gps(), recv_time=t))
        plan = self._plan_sm(expected=expected, ready=ready, recv_time=90.0 if stale else t)
        with mock.patch.object(H, "ui_state", fake):
          out = H.update_csc_map(csc, False, t, psm=plan)
      self.assertEqual(out, want, (expected, ready, stale))

  def test_mapd_usable_gating_and_staleness(self):
    self.assertTrue(NG.mapd_usable(self._plan_sm(expected=True, ready=True), 1, 10.5))
    self.assertFalse(NG.mapd_usable(self._plan_sm(expected=True, ready=False), 1, 10.5))
    self.assertTrue(NG.mapd_usable(self._plan_sm(expected=False, ready=False), 1, 10.5))
    self.assertFalse(NG.mapd_usable(self._plan_sm(expected=True, ready=True, recv_time=5.0), 1, 10.0))
    # bogpilotPlan.valid=False means no active CSC/SLC/force-stop, NOT a mapd fault: ready=True stays usable
    self.assertTrue(NG.mapd_usable(self._plan_sm(expected=True, ready=True, valid=False), 1, 10.5))
    self.assertFalse(NG.mapd_usable(self._plan_sm(expected=True, ready=False, valid=False), 1, 10.5))
    self.assertTrue(NG.mapd_usable(self._plan_sm(expected=True, ready=False, recv_frame=0), 1, 10.5))

  def test_comma4_csc_map_rect_clear_of_everything(self):
    r = C4.nogps_rect()
    self.assertTrue(0 <= r[0] and r[2] <= C4.VIEW_W and 0 <= r[1] and r[3] <= C4.SCREEN_H)
    for name, o in (("record", C4.record_rect()), ("personality", C4.personality_rect()), ("gauge", C4.gauge_rect()),
                    ("pill", C4.PILL), ("dm", C4.DM_ICON), ("alert text", C4.ALERT_TEXT_ZONE), ("jetlink", C4.jetlink_rect())):
      self.assertFalse(r[0] < o[2] and o[0] < r[2] and r[1] < o[3] and o[1] < r[3], name)

  def test_end_to_end_straight_road_vs_missing_mapd_through_ap1_curve_speed(self):
    from opendbc.car.structs import car
    from openpilot.selfdrive.controls.lib.ap1_curve_speed import Ap1CurveSpeed
    from openpilot.system.bogpilot.osm.mapd_v2 import MapdOutReader, SharedTick

    class Store:
      def __init__(self, csc=True, map_on=True):
        self.d = {"CurveSpeedController": csc, "CSCMapCurvature": map_on}
      def toggle_bool(self, k):
        return bool(self.d.get(k, False))
      def get_bool(self, k, default=False):
        return bool(self.d.get(k, default))

    class FakeMapSM:
      def __init__(self):
        self.updated = {"mapdOut": False, "mapdExtendedOut": False, "gpsLocation": False, "gpsLocationExternal": False}
        self.valid = {k: True for k in self.updated}
        self.msgs = {}
      def update(self, _timeout=0):
        pass
      def __getitem__(self, k):
        return self.msgs[k]

    cp = car.CarParams.new_message(brand="tesla_ap1", carFingerprint="TESLA_AP1_MODELS", openpilotLongitudinalControl=True)
    clk = [100.0]
    msm = FakeMapSM()
    reader = MapdOutReader(sm_factory=lambda: msm, mono=lambda: clk[0])
    ctrl = Ap1CurveSpeed(cp, store=Store(csc=True, map_on=True))
    ctrl._map_tick = SharedTick(reader=reader, mono=lambda: clk[0], period=0.0)
    ctrl.enabled_toggle = True

    # 1. Good GPS, mapd never launched -> map_expected=True, map_ready=False
    msm.msgs["gpsLocation"] = NS(hasFix=True, latitude=40.0, longitude=-80.0, horizontalAccuracy=3.0, source="qcom")
    msm.updated["gpsLocation"] = True
    ctrl._map_path(15.0, 0.05)
    self.assertTrue(ctrl.map_expected)
    self.assertFalse(ctrl.map_ready)

    # 2. Healthy mapd on a straight road (curvature 0 -> map_points == []) -> map_ready=True!
    clk[0] = 101.0
    msm.msgs["mapdOut"] = NS(tileLoaded=True, speedLimit=20.0, nextSpeedLimit=0.0, nextSpeedLimitDistance=0.0,
                             mapCurveSpeed=0.0, roadName="", wayId=12345, waySelectionType="current",
                             distanceFromWayCenter=1.0, highwayClass="primary", isForward=True)
    msm.updated["mapdOut"] = True
    msm.msgs["mapdExtendedOut"] = NS(
      position=NS(latitude=40.0, longitude=-80.0),
      path=[NS(latitude=40.0, longitude=-80.0, curvature=0.0),
            NS(latitude=40.002, longitude=-80.0, curvature=0.0)],
    )
    msm.updated["mapdExtendedOut"] = True
    pts = ctrl._map_path(15.0, 0.05)
    self.assertEqual(pts, [])
    self.assertTrue(ctrl.map_expected)
    self.assertTrue(ctrl.map_ready)

    # 3. mapd stalls (> 2.5 s) -> map_ready drops to False
    clk[0] = 104.0
    msm.updated["mapdOut"] = False
    msm.updated["mapdExtendedOut"] = False
    ctrl._map_path(15.0, 0.05)
    self.assertTrue(ctrl.map_expected)
    self.assertFalse(ctrl.map_ready)

  def test_mapd_usable_tolerates_small_negative_skew_and_rejects_bogus_future(self):
    # psm.update() slightly after now -> small negative age is fresh
    self.assertTrue(NG.mapd_usable(self._plan_sm(expected=True, ready=True, recv_time=10.55), 1, 10.5))
    # Wildly future timestamp or NaN -> unhealthy
    self.assertFalse(NG.mapd_usable(self._plan_sm(expected=True, ready=True, recv_time=20.0), 1, 10.5))
    self.assertFalse(NG.mapd_usable(self._plan_sm(expected=True, ready=True, recv_time=float("nan")), 1, 10.5))

  def test_short_gps_dropout_does_not_flash_arrow_and_recovery_clears_grace(self):
    _, csc, step = self.pair()
    # Brief GPS dropout (0.5 s < SHOW_AFTER_S=1.0 s), GPS recovers at 0.5 s while mapd still catching up
    self.assertEqual(step(0.0, fix_ok=False, mapd_ok=False), (False, False))
    self.assertEqual(step(0.5, mapd_ok=False), (False, False))
    self.assertEqual(step(1.0, mapd_ok=False), (False, False))
    self.assertEqual(step(3.4, mapd_ok=False), (False, False))
    # Once grace expires (0.5 + 3.0 = 3.5 s) and mapd is still not ready -> arrow after its show delay
    self.assertEqual(step(3.5, mapd_ok=False), (False, False))
    self.assertEqual(step(4.5, mapd_ok=False), (False, True))

    # After mapd recovers (clears grace), a later mapd-only fault shows the arrow after the normal show delay
    _, csc2, step2 = self.pair()
    step2(0.0, fix_ok=False, mapd_ok=False)
    step2(0.2, mapd_ok=False)
    step2(0.4)
    step2(0.5, mapd_ok=False)
    self.assertEqual(step2(1.5, mapd_ok=False), (False, True))


class TestCscMapDrawing(unittest.TestCase):
  def render_c4_csc(self, csc_shown, gps_shown=False):
    from contextlib import ExitStack
    from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
    from openpilot.selfdrive.ui.onroad.bogpilot import c4_paint as C4P
    painted = []
    ti = NS(_txt_turn_intent_left="L", _txt_turn_intent_right="R", _turn_intent_direction=0,
            _turn_intent_alpha_filter=NS(x=0.0), _turn_intent_rotation_filter=NS(x=0.0))
    csc = NG.CscMapIndicator()
    csc.update(0.0, True, True, False)
    csc.update(1.0, True, True, False)
    hud = NS(bp_c4_layout={}, _can_draw_top_icons=True, _show_wheel_critical=False, bp_c4_gauge=None,
             _bp_c4_personality=lambda: (NS(personality=1), False), _bp_c4_border=lambda *a: None,
             _bp_c4_pill_inputs=lambda: None, _turn_intent=ti, bp_c4_nogps=gps_shown,
             _bp_c4_nogps_ind=NG.NoGpsIndicator(), bp_c4_csc_map=csc_shown, _bp_c4_csc_map_ind=csc)

    def rec(name):
      return lambda *a, **k: painted.append((name, a)) or {}

    names = ("paint_pill", "paint_gauge", "paint_personality_button", "paint_turn_intent")
    with ExitStack() as stack:
      stack.enter_context(mock.patch.multiple(C4P, **{n: rec(n) for n in names}))
      stack.enter_context(mock.patch.multiple(C4P.R, paint_no_gps_indicator=rec("gps"), paint_csc_map_indicator=rec("csc")))
      H.BogPilotMiciHudRenderer._bp_render_c4(hud, NS(x=0.0, y=0.0, width=476.0, height=240.0))
    return [p for p in painted if p[0] in ("gps", "csc")], hud.bp_c4_layout

  def test_comma4_csc_map_icon(self):
    self.assertEqual(self.render_c4_csc(False)[0], [])
    drawn, lay = self.render_c4_csc(True)
    self.assertEqual([p[0] for p in drawn], ["csc"])
    self.assertEqual(drawn[0][1][0], C4.NOGPS_CX)
    self.assertEqual(drawn[0][1][1], C4.NOGPS_CY)
    self.assertEqual(drawn[0][1][3], C4.NOGPS_D)
    self.assertIn("CSC map icon", lay)
    both, _ = self.render_c4_csc(True, gps_shown=True)
    self.assertEqual([p[0] for p in both], ["gps"])

  def test_3x_csc_map_icon_and_keepout_lhd_and_rhd(self):
    from contextlib import ExitStack
    from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
    content = rl.Rectangle(30, 30, 2100, 1020)
    for rhd in (False, True):
      for csc_shown, gps_shown in ((False, False), (True, False), (True, True)):
        csc, gps_calls = [], []
        hud = NS(bp_pedals=None, bp_rhd=rhd, bp_extra_keepouts=[], bp_nogps=gps_shown, _bp_nogps=NG.NoGpsIndicator(),
                 bp_csc_map=csc_shown, _bp_csc_map=NG.CscMapIndicator(), _bp_extras=NS(get=lambda lon: (None, False)))
        with ExitStack() as stack:
          stack.enter_context(mock.patch.object(H.R, "paint_no_gps_indicator", lambda *a: gps_calls.append(a)))
          stack.enter_context(mock.patch.object(H.R, "paint_csc_map_indicator", lambda *a: csc.append(a)))
          H.BogPilotHudRenderer._bp_render_extras(hud, content)
        want = csc_shown and not gps_shown
        self.assertEqual(len(csc), 1 if want else 0)
        self.assertEqual(len(gps_calls), 1 if gps_shown else 0)
        self.assertEqual(len(hud.bp_extra_keepouts), 1 if (csc_shown or gps_shown) else 0)
        if want:
          cx, cy, _, d = csc[0]
          k = hud.bp_extra_keepouts[0]
          self.assertAlmostEqual(k.x, cx - d / 2, places=2)
          self.assertAlmostEqual(k.y, cy - d / 2, places=2)
          self.assertAlmostEqual(k.width, d, places=2)
          scale = d / H.R.REC_DIAMETER
          expected = ST.nogps_center(content, scale, content.width / scale, rhd)
          self.assertAlmostEqual(cx, expected[0], places=2)

  def test_csc_map_painter_geometry_and_shared_style(self):
    from contextlib import ExitStack
    from openpilot.selfdrive.ui.onroad.bogpilot import redesign as R

    def record(fn, *args):
      calls = {k: [] for k in ("fill_circle", "stroke_circle", "line", "polyline", "fill_convex")}
      with ExitStack() as stack:
        for k in calls:
          stack.enter_context(mock.patch.object(R, k, (lambda name: lambda *a, **kw: calls[name].append((a, kw)))(k)))
        stack.enter_context(mock.patch.object(R.rl, "draw_rectangle_rec", lambda *a: None))
        stack.enter_context(mock.patch.object(R.rl, "draw_rectangle_lines_ex", lambda *a: None))
        fn(*args)
      return calls

    for d in (124.0, 40.0):
      k = d / 124.0
      for slash in (False, True):
        csc = record(R.paint_csc_map_indicator, 200.0, 100.0, slash, d)
        gps_ = record(R.paint_no_gps_indicator, 200.0, 100.0, slash, d)
        norm = lambda q: (round((q[0] - 200.0) / k, 3), round((q[1] - 100.0) / k, 3))
        (pts, width, col), kw = csc["polyline"][0]
        self.assertAlmostEqual(width, 10.5 * k)
        self.assertEqual(norm(pts[0]), (22.0, 27.0))
        self.assertEqual(norm(pts[1]), (22.0, 6.0))
        self.assertEqual(norm(pts[-2]), (7.0, -9.0))
        self.assertEqual(norm(pts[-1]), (-14.0, -9.0))
        for q in pts[1:-1]:
          x, y = norm(q)
          self.assertAlmostEqual(((x - 7.0) ** 2 + (y - 6.0) ** 2) ** 0.5, 15.0, places=2)
        (head, hcol), _ = csc["fill_convex"][0]
        self.assertEqual([norm(q) for q in head], [(-31.0, -9.0), (-11.0, -25.0), (-11.0, 7.0)])
        self.assertEqual(repr(csc["fill_circle"][0]), repr(gps_["fill_circle"][0]))
        self.assertEqual(repr(csc["stroke_circle"]), repr(gps_["stroke_circle"]))
        self.assertEqual(len(csc["line"]), 1 if slash else 0)
        if slash:
          self.assertEqual(repr(csc["line"][0]), repr(gps_["line"][-1]))


class TestCscMapChime(unittest.TestCase):
  def test_csc_map_icon_chimes_once_per_dropout_after_first_minute(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
    from openpilot.selfdrive.ui.onroad.bogpilot import no_gps_chime as CH
    g, c = NG.NoGpsIndicator(), NG.CscMapIndicator()
    gc, cc = CH.NoGpsChime(), CH.NoGpsChime()
    fired = []

    def step(t, fix=True, maps=True):
      gs = g.update(t, True, fix)
      c.update(t, True, fix, maps, gps_icon=gs, expected=True)
      with mock.patch.object(H, "ui_state", NS(started=True)):
        with mock.patch.object(H.NOGPS_CHIME, "request_chime", lambda: fired.append(t)):
          H._bp_no_gps_chime(gc, gs, t, 0.0, csc=(cc, c))

    # first minute: silent
    step(10.0, maps=False); step(11.0, maps=False)
    self.assertTrue(c.visible)
    self.assertEqual(fired, [])
    step(12.0); step(14.0)
    # after a minute: once when the arrow appears
    step(70.0, maps=False); step(71.0, maps=False); step(80.0, maps=False)
    self.assertEqual(fired, [71.0])
    # GPS loss is its own dropout; the still-missing map data does not chime again when the arrow returns
    step(81.0, fix=False, maps=False); step(82.0, fix=False, maps=False)
    self.assertEqual(fired, [71.0, 82.0])
    step(83.0, maps=False); step(85.0, maps=False); step(86.0, maps=False); step(87.0, maps=False)
    self.assertTrue(c.visible)
    self.assertEqual(fired, [71.0, 82.0])
    # recovered, then a new map dropout chimes again
    step(90.0); step(92.0)
    step(100.0, maps=False); step(101.0, maps=False)
    self.assertEqual(fired, [71.0, 82.0, 101.0])

  def test_volume_help_mentions_both_icons(self):
    from openpilot.selfdrive.ui.bogpilot import toggle_help
    src = Path(toggle_help.__file__).read_text()
    row = src[src.index('_add("NoGpsChimeVolume"'):src.index('_add("PromptVolume"')]
    self.assertIn("no-GPS icon", row)
    self.assertIn("CSC map icon", row)
