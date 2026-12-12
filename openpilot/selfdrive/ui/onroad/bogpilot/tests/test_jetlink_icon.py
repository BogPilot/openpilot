"""Jetlink status icon: states, placement beside the comma 3X driver-monitor icon (personality button on and off, LHD and RHD),
keepouts, the comma 4 spot, and that a painter failure never touches the rest of the frame (synthetic, headless).
The four steps (Jetlink on, no link: slate jet; link established: white jet; big model ready: blue jet; big model driving
engaged: green jet in a green ring), the Experimental Mode looks of steps 3 and 4 (orange-yellow jet; purple jet in a purple ring),
and what each of Jetlink's progress records, hand-backs and failures reads as."""
import unittest
from types import SimpleNamespace
from unittest import mock

from openpilot.selfdrive.ui.onroad.bogpilot import c4_layout as C4
from openpilot.selfdrive.ui.onroad.bogpilot.tests import test_hud_compose as H
from openpilot.selfdrive.ui.onroad.bogpilot.tests.test_release_adapters import load

JL = load("jetlink_icon")


def sm_with(big=None, frame=11, alive=True, valid=True):
  sm = H.SM()
  if big is not None:
    sm["modelV2"] = SimpleNamespace(big=big)
  sm.recv_frame["modelV2"], sm.alive["modelV2"], sm.valid["modelV2"] = frame, alive, valid
  return sm


def rec(code, stage="connect"):
  """A JetlinkProgress record as Jetlink publishes it."""
  return {"stage": stage, "frac": 0.0, "msg": "", "drops": 0, "code": code}


def ui(on=True, started=True, sm=None, started_frame=10, engaged=False, progress=None):
  return SimpleNamespace(jetlink_on=on, started=started, started_frame=started_frame, sm=sm if sm is not None else sm_with(False),
                         engaged=engaged, jetlink_progress=progress)


def exp_sm(big=None, experimental=True):
  sm = sm_with(big)
  sm["selfdriveState"] = SimpleNamespace(experimentalMode=experimental)
  return sm


class TestExperimentalState(unittest.TestCase):
  def test_experimental_big_model_engaged_is_driving_exp(self):
    self.assertEqual(JL.read_state(ui(sm=exp_sm(True), engaged=True)), JL.DRIVING_EXP)
    self.assertEqual(JL.icon_state(True, True, True, experimental=True), JL.DRIVING_EXP)

  def test_experimental_big_model_ready_not_engaged_is_ready_exp(self):
    self.assertEqual(JL.read_state(ui(sm=exp_sm(True))), JL.READY_EXP)
    self.assertEqual(JL.read_state(ui(sm=exp_sm(False), progress=rec("ready_waiting_window"))), JL.READY_EXP)
    self.assertEqual(JL.icon_state(True, False, False, JL.LINK_READY, experimental=True), JL.READY_EXP)

  def test_link_down_and_up_are_the_same_in_both_modes(self):
    for exp in (False, True):
      self.assertEqual(JL.read_state(ui(sm=exp_sm(False, exp))), JL.ENABLED, exp)
      self.assertEqual(JL.read_state(ui(sm=exp_sm(False, exp), progress=rec("compile"))), JL.LINKED, exp)
      self.assertEqual(JL.read_state(ui(on=False, sm=exp_sm(True, exp), engaged=True)), JL.HIDDEN, exp)

  def test_chill_is_unchanged(self):
    self.assertEqual(JL.read_state(ui(sm=exp_sm(True, False), engaged=True)), JL.DRIVING)
    self.assertEqual(JL.read_state(ui(sm=exp_sm(True, False))), JL.READY)

  def test_no_or_odd_selfdrive_state_reads_as_chill(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(True), engaged=True)), JL.DRIVING)
    sm = sm_with(True)
    sm["selfdriveState"] = SimpleNamespace()
    self.assertEqual(JL.read_state(ui(sm=sm, engaged=True)), JL.DRIVING)


class TestState(unittest.TestCase):
  def test_off_is_hidden_whatever_the_model_does(self):
    self.assertEqual(JL.read_state(ui(on=False, sm=sm_with(True))), JL.HIDDEN)
    self.assertEqual(JL.icon_state(False, True), JL.HIDDEN)

  def test_on_small_model_is_enabled(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(False))), JL.ENABLED)

  def test_on_big_model_is_ready(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(True))), JL.READY)

  def test_big_only_counts_when_fresh_valid_and_this_drive(self):
    for kw in ({"alive": False}, {"valid": False}, {"frame": 10}, {"frame": 3}):
      self.assertEqual(JL.read_state(ui(sm=sm_with(True, **kw))), JL.ENABLED, kw)

  def test_missing_modelv2_is_enabled_not_a_crash(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(None))), JL.ENABLED)
    self.assertEqual(JL.read_state(ui(sm=object())), JL.ENABLED)

  def test_offroad_or_odd_setting_is_hidden(self):
    self.assertEqual(JL.read_state(ui(started=False)), JL.HIDDEN)
    self.assertEqual(JL.read_state(ui(on="1")), JL.HIDDEN)       # only a real bool from ui_state counts
    self.assertEqual(JL.read_state(SimpleNamespace()), JL.HIDDEN)


class TestDrivingState(unittest.TestCase):
  def test_big_model_and_engaged_is_driving(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(True), engaged=True)), JL.DRIVING)
    self.assertEqual(JL.icon_state(True, True, True), JL.DRIVING)

  def test_big_model_not_engaged_stays_ready(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(True), engaged=False)), JL.READY)
    self.assertEqual(JL.icon_state(True, True), JL.READY)

  def test_engaged_on_the_small_model_stays_enabled(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(False), engaged=True)), JL.ENABLED)
    for kw in ({"alive": False}, {"valid": False}, {"frame": 10}):      # a stale or invalid big flag is the small model
      self.assertEqual(JL.read_state(ui(sm=sm_with(True, **kw), engaged=True)), JL.ENABLED, kw)

  def test_engaged_with_jetlink_off_or_offroad_is_hidden(self):
    self.assertEqual(JL.read_state(ui(on=False, sm=sm_with(True), engaged=True)), JL.HIDDEN)
    self.assertEqual(JL.read_state(ui(started=False, sm=sm_with(True), engaged=True)), JL.HIDDEN)
    self.assertEqual(JL.icon_state(False, True, True), JL.HIDDEN)

  def test_only_a_real_true_counts_as_engaged(self):
    for odd in (1, "1", None, object()):
      self.assertEqual(JL.read_state(ui(sm=sm_with(True), engaged=odd)), JL.READY, odd)
    self.assertEqual(JL.read_state(SimpleNamespace(jetlink_on=True, started=True, started_frame=10, sm=sm_with(True))), JL.READY)

  def test_an_engaged_read_that_raises_is_not_engaged(self):
    class Raises(SimpleNamespace):
      @property
      def engaged(self):
        raise KeyError("selfdriveState")
    st = Raises(jetlink_on=True, started=True, started_frame=10, sm=sm_with(True))
    self.assertEqual(JL.read_state(st), JL.READY)

  def test_reads_the_ui_state_engaged_property(self):
    from openpilot.selfdrive.ui import ui_state as U
    self.assertIsInstance(U.UIState.__dict__["engaged"], property)    # started and selfdriveState.enabled, no new read


class TestFourSteps(unittest.TestCase):
  """Every step, and the progress record each existing Jetlink situation maps onto."""
  def state(self, progress=None, big=False, engaged=False):
    return JL.read_state(ui(sm=sm_with(big), engaged=engaged, progress=progress))

  def test_step_1_jetlink_on_nothing_else_is_the_slate_jet(self):
    self.assertEqual(self.state(), JL.ENABLED)
    self.assertEqual(self.state(engaged=True), JL.ENABLED)

  def test_step_2_link_established_while_the_model_is_got_ready(self):
    for code in ("finding_model", "model_missing", "download", "upload", "patch", "parse", "convert", "compile", "build", "load",
                 "warm", "engine_ready"):
      self.assertEqual(self.state(rec(code, stage=code)), JL.LINKED, code)
      self.assertEqual(self.state(rec(code, stage=code), engaged=True), JL.LINKED, code)     # engaged on the small model: still step 2

  def test_a_server_line_with_no_code_reads_by_its_stage(self):
    self.assertEqual(self.state({"stage": "build", "frac": 0.4, "msg": "building"}), JL.LINKED)
    self.assertEqual(self.state({"stage": "connect", "msg": "x"}), JL.ENABLED)

  def test_step_3_big_model_ready_waiting_for_the_re_engage(self):
    self.assertEqual(self.state(rec("ready_waiting_window")), JL.READY)
    self.assertEqual(self.state(rec("ready_waiting_window"), engaged=True), JL.READY)        # engaged on the small model: not driving

  def test_step_3_big_model_producing_the_frame_but_not_engaged(self):
    self.assertEqual(self.state(big=True), JL.READY)
    self.assertEqual(self.state(rec("ready_waiting_window"), big=True), JL.READY)

  def test_step_4_big_model_driving_engaged(self):
    self.assertEqual(self.state(big=True, engaged=True), JL.DRIVING)
    self.assertEqual(self.state(rec("ready_waiting_window"), big=True, engaged=True), JL.DRIVING)
    self.assertEqual(self.state(rec("reconnecting"), big=True, engaged=True), JL.DRIVING)    # still drives until it is handed back

  def test_waiting_for_the_phone_is_step_1(self):
    self.assertEqual(self.state(rec("waiting_for_host")), JL.ENABLED)

  def test_a_lost_or_lagging_link_is_step_1_after_the_hand_back(self):
    for why in ("lost", "behind", "load_failed", "bad_output"):
      r = rec("reconnecting")
      r["args"] = {"why": why}
      self.assertEqual(self.state(r), JL.ENABLED, why)

  def test_hand_back_after_driving_drops_from_step_4_to_step_1(self):
    self.assertEqual(self.state(big=True, engaged=True), JL.DRIVING)
    self.assertEqual(self.state(rec("reconnecting"), big=False, engaged=True), JL.ENABLED)

  def test_failures_downloads_and_unknown_codes_are_step_1(self):
    for code in ("failed", "download_failed", "downloading", "download_stalled", "downloaded_waiting_host", "connecting", "future", None, 7):
      self.assertEqual(self.state(rec(code, stage="failed" if code == "failed" else "connect")), JL.ENABLED, code)
    for odd in ("ready_waiting_window", 5, [], object()):                                    # not a record at all
      self.assertEqual(self.state(odd), JL.ENABLED, odd)

  def test_a_progress_record_alone_never_shows_anything_with_jetlink_off_or_offroad(self):
    self.assertEqual(JL.read_state(ui(on=False, progress=rec("ready_waiting_window"))), JL.HIDDEN)
    self.assertEqual(JL.read_state(ui(started=False, progress=rec("ready_waiting_window"))), JL.HIDDEN)

  def test_without_the_progress_attribute_it_is_the_old_two_looks(self):
    st = SimpleNamespace(jetlink_on=True, started=True, started_frame=10, sm=sm_with(False), engaged=False)
    self.assertEqual(JL.read_state(st), JL.ENABLED)

  def test_link_level_reads_stage_when_there_is_no_code(self):
    self.assertEqual(JL.link_level({"stage": "ready"}), JL.NO_LINK)
    self.assertEqual(JL.link_level({"stage": "load", "code": None}), JL.LINK_UP)
    self.assertEqual(JL.link_level(None), JL.NO_LINK)

  def test_ui_state_reads_the_progress_in_its_params_pass(self):
    import inspect
    from openpilot.selfdrive.ui import ui_state as U
    src = inspect.getsource(U.UIState.update_params)
    self.assertIn('"JetlinkProgress"', src)                                  # one more get in the existing pass, no thread or timer
    self.assertNotIn("Thread", src)


class TestPainter(unittest.TestCase):
  """redesign.paint_jetlink_icon: one white jet picture, tinted slate, plain, blue or green, in the same black disc; a green ring
  only in step 4."""
  def paint(self, state, d=124, frac=0.60):
    from openpilot.selfdrive.ui.onroad.bogpilot import redesign as R
    fills, rings, texs = [], [], []
    tex = SimpleNamespace(width=int(round(d * frac)), height=int(round(d * frac)), asset=None)
    with mock.patch.object(R, "fill_circle", lambda cx, cy, r, c: fills.append((cx, cy, r, (c.r, c.g, c.b, c.a)))), \
         mock.patch.object(R, "stroke_circle", lambda cx, cy, r, w, c: rings.append((cx, cy, r, w, (c.r, c.g, c.b, c.a)))), \
         mock.patch.object(R.rl, "draw_texture_ex", lambda t, pos, rot, sc, col: texs.append((t.asset, (col.r, col.g, col.b, col.a)))), \
         mock.patch.dict(R._JET_TEXTURES, {(a, tex.width): SimpleNamespace(width=tex.width, height=tex.height, asset=a)
                                           for a in set(R.JET_ASSETS.values())}):
      R.paint_jetlink_icon(500, 900, state, d, frac)
    return fills, rings, texs

  WHITE, GREEN = (255, 255, 255, 255), (80, 235, 30, 255)
  PURPLE, ORANGE = (150, 100, 255, 255), (255, 196, 60, 255)
  SLATE, BLUE = (100, 114, 128, 255), (90, 205, 255, 255)
  FILL = (14, 17, 22, 190)
  WHITE_JET = "icons/bogpilot/icon_jetlink_white.png"

  def test_step_1_slate_jet_no_ring(self):
    fills, rings, texs = self.paint("enabled")
    self.assertEqual(fills, [(500, 900, 60, self.FILL)])
    self.assertEqual(rings, [])
    self.assertEqual(texs, [(self.WHITE_JET, self.SLATE)])

  def test_step_2_white_jet_no_ring(self):
    fills, rings, texs = self.paint("linked")
    self.assertEqual(fills, [(500, 900, 60, self.FILL)])                     # the same black circle in every step
    self.assertEqual(rings, [])
    self.assertEqual(texs, [(self.WHITE_JET, self.WHITE)])                    # drawn as is: no tint

  def test_step_3_blue_jet_no_ring(self):
    fills, rings, texs = self.paint("ready")
    self.assertEqual(fills, [(500, 900, 60, self.FILL)])
    self.assertEqual(rings, [])
    self.assertEqual(texs, [(self.WHITE_JET, self.BLUE)])

  def test_step_4_green_jet_in_a_green_ring(self):
    fills, rings, texs = self.paint("driving")
    self.assertEqual(fills, [(500, 900, 60, self.FILL)])
    cx, cy, r, w, col = rings[0]
    self.assertEqual((len(rings), col, w), (1, self.GREEN, 5))
    self.assertEqual((cx, cy), (500, 900))
    self.assertEqual(r + w / 2, 62)                                          # its outside edge is the button edge
    self.assertEqual(texs, [(self.WHITE_JET, self.GREEN)])                    # the jet is the ring's green

  def test_experimental_step_4_purple_jet_in_a_purple_ring(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import steering_arc as ARC
    fills, rings, texs = self.paint("driving_exp")
    self.assertEqual(fills, [(500, 900, 60, self.FILL)])
    cx, cy, r, w, col = rings[0]
    self.assertEqual((len(rings), col, w), (1, self.PURPLE, 5))
    self.assertEqual(texs, [(self.WHITE_JET, self.PURPLE)])                   # jet and ring: the steering arc purple
    self.assertEqual(self.PURPLE[:3], ARC.PURPLE)                            # the Experimental Mode border's original, undimmed colour
    import colorsys
    hb = colorsys.rgb_to_hsv(*(v / 255 for v in ARC.EXPERIMENTAL_BORDER_PURPLE))
    hp = colorsys.rgb_to_hsv(*(v / 255 for v in self.PURPLE[:3]))
    self.assertLess(abs(hp[0] - hb[0]) * 360, 3)                            # the same purple hue as the dimmed screen border ...
    self.assertGreater(hp[2], hb[2] * 1.3)                                  # ... only brighter

  def test_experimental_step_3_orange_jet_no_ring(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import upload_stats_paint as UP
    fills, rings, texs = self.paint("ready_exp")
    self.assertEqual(fills, [(500, 900, 60, self.FILL)])
    self.assertEqual(rings, [])                                              # no ring, as the Chill ready step
    self.assertEqual(texs, [(self.WHITE_JET, self.ORANGE)])
    self.assertEqual(self.ORANGE, (UP.WARN.r, UP.WARN.g, UP.WARN.b, UP.WARN.a))   # the upload stats "growing" orange-yellow

  def test_experimental_comma4_size(self):
    fills, rings, texs = self.paint("driving_exp", d=40, frac=0.66)
    self.assertEqual((len(rings), rings[0][3], rings[0][4]), (1, 2.0, self.PURPLE))
    fills, rings, texs = self.paint("ready_exp", d=40, frac=0.66)
    self.assertEqual((rings, texs), ([], [(self.WHITE_JET, self.ORANGE)]))

  def test_every_step_paints_one_jet_and_only_step_4_has_a_ring(self):
    for st in ("enabled", "linked", "ready", "driving", "ready_exp", "driving_exp"):
      fills, rings, texs = self.paint(st)
      self.assertEqual((len(fills), len(texs)), (1, 1), st)
      self.assertEqual(len(rings), 1 if st in ("driving", "driving_exp") else 0, st)

  def test_the_four_jet_colours_read_on_the_button_and_apart_from_each_other(self):
    import colorsys
    from openpilot.selfdrive.ui.onroad.bogpilot import redesign as R, steering_arc as ARC

    def lum(c):
      def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
      return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])

    def contrast(a, b):
      la, lb = sorted((lum(a), lum(b)))
      return (lb + 0.05) / (la + 0.05)

    def hsv(c):
      return colorsys.rgb_to_hsv(c[0] / 255, c[1] / 255, c[2] / 255)

    tint = {st: (c.r, c.g, c.b, c.a) for st, c in R.JET_TINTS.items()}
    self.assertEqual(tint, {"enabled": self.SLATE, "linked": self.WHITE, "ready": self.BLUE, "driving": self.GREEN,
                            "ready_exp": self.ORANGE, "driving_exp": self.PURPLE})
    exp_tints = {st: tint.pop(st) for st in ("ready_exp", "driving_exp")}
    # Experimental Mode looks: an orange-yellow, and a brighter shade of the screen border purple, both read on the button
    for st, c in exp_tints.items():
      self.assertGreaterEqual(contrast(c, self.FILL[:3]), 3.5, st)
    self.assertGreaterEqual(contrast(exp_tints["driving_exp"], self.FILL[:3]), 4.5)     # the purple comfortably (about 5.0:1)
    self.assertGreaterEqual(contrast(exp_tints["driving_exp"], self.WHITE), 2.5)       # clearly darker than the white of step 2
    hp, sp, _ = hsv(exp_tints["driving_exp"])
    self.assertGreater(sp, 0.3)                                                         # a clear purple, not a grey
    self.assertGreater(abs(hp - hsv(self.BLUE)[0]) * 360, 45)                           # well away from the light blue in hue
    ring = R.JET_RING_GREEN
    self.assertEqual((ring.r, ring.g, ring.b, ring.a), self.GREEN)
    fill = self.FILL[:3]
    for st, c in tint.items():
      self.assertGreaterEqual(contrast(c, fill), 3.5, st)                   # every jet reads on the dark button
    self.assertGreaterEqual(contrast(self.SLATE, self.WHITE), 3.5)          # step 1 is clearly darker than the white of step 2
    self.assertEqual(self.BLUE[:3], ARC.HUMAN_FADE_BLUE)                    # step 3 is the light blue of the driver-steering arc
    self.assertEqual(R.JET_BLUE.r, ARC.HUMAN_FADE_BLUE[0])
    hs, ss, _ = hsv(self.SLATE)
    hb, sb, vb = hsv(self.BLUE)
    hg, sg, vg = hsv(self.GREEN)
    self.assertLess(ss, 0.35)                                               # slate is a grey ...
    self.assertGreater(sb, 0.6)                                             # ... and the blue a clear colour, so they never blur
    self.assertGreater(abs(hb - hg) * 360, 90)                              # blue and green are far apart in hue
    self.assertGreater(sg, 0.8)                                             # the green is vivid, not a pale tint
    self.assertGreater(vg, 0.85)                                            # and bright enough to read against a dark road

  def test_the_ring_is_5_px_and_only_in_step_4(self):
    widths = {st: [r[3] for r in self.paint(st)[1]] for st in ("enabled", "linked", "ready", "driving", "ready_exp", "driving_exp")}
    self.assertEqual(widths, {"enabled": [], "linked": [], "ready": [], "driving": [5], "ready_exp": [], "driving_exp": [5]})

  def test_jets(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import redesign as R
    self.assertEqual(R.JET_ASSETS, {"enabled": self.WHITE_JET, "linked": self.WHITE_JET, "ready": self.WHITE_JET,
                                    "driving": self.WHITE_JET, "ready_exp": self.WHITE_JET, "driving_exp": self.WHITE_JET})
    self.assertEqual(set(R.JET_TINTS), set(R.JET_ASSETS))
    self.assertEqual(set(R.JET_RINGS), set(R.JET_ASSETS))

  def test_the_white_jet_asset_exists_and_is_white(self):
    import os
    from openpilot.selfdrive.ui.onroad.bogpilot import redesign as R
    from PIL import Image
    root = os.path.join(os.path.dirname(R.__file__), "..", "..", "..", "assets")
    im = Image.open(os.path.join(root, R.JET_WHITE)).convert("RGBA")
    raw = im.tobytes()
    px = [raw[i:i + 4] for i in range(0, len(raw), 4) if raw[i + 3] == 255]
    self.assertGreater(len(px), 0)
    white = sum(1 for p in px if min(p[:3]) > 240)
    self.assertGreater(white, len(px) * 0.5)                               # white, so a tint gives its own colour
    grey = sum(1 for p in px if max(p[:3]) - min(p[:3]) <= 8)
    self.assertEqual(grey, len(px))                                         # no colour of its own to mix with a tint
    for old in ("icon_jetlink_active.png", "icon_jetlink_enabled.png"):
      self.assertFalse(os.path.exists(os.path.join(root, "icons", "bogpilot", old)), old)

  def test_comma4_size_ring_stays_visible(self):
    fills, rings, texs = self.paint("driving", d=40, frac=0.66)
    cx, cy, r, w, c = rings[0]
    self.assertEqual((len(rings), w, c), (1, 2.0, self.GREEN))              # 5 px at 124 would be 1.6 px: kept at 2 px
    self.assertAlmostEqual(r + w / 2, 20)
    self.assertEqual(texs, [(self.WHITE_JET, self.GREEN)])
    for st, tint in (("enabled", self.SLATE), ("linked", self.WHITE), ("ready", self.BLUE)):
      fills, rings, texs = self.paint(st, d=40, frac=0.66)
      self.assertEqual((rings, texs), ([], [(self.WHITE_JET, tint)]), st)

  def test_hidden_or_unknown_paints_nothing(self):
    for st in ("hidden", "engaged", "active", "active_engaged", None):
      self.assertEqual(self.paint(st), ([], [], []), st)

  def test_comma4_painter_forwards_the_state(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import c4_paint as C4P
    got = []
    with mock.patch.object(C4P.R, "paint_jetlink_icon", lambda *a: got.append(a)):
      out = C4P.paint_jetlink_icon("driving")
    self.assertEqual(got, [(448, 148, "driving", 40, 0.66)])
    self.assertEqual(out, {"jetlink icon": C4.jetlink_rect()})


class TestPlacement(unittest.TestCase):
  def test_beside_dm_personality_on(self):
    # DM disc (192) shifted 185 px by the personality button: x 245..437, centre row y 924
    x, y, w, h = JL.rect_beside_dm(245, 828, 192, 192, False)
    self.assertEqual((x + w / 2, y + h / 2, w, h), (513, 924, 124, 124))
    self.assertEqual(x - 437, 14)

  def test_beside_dm_personality_off(self):
    x, y, w, h = JL.rect_beside_dm(60, 828, 192, 192, False)
    self.assertEqual((x + w / 2, y + h / 2), (328, 924))

  def test_rhd_is_the_mirror(self):
    for dm_x in (1723, 1908):                                   # RHD DM rect with and without the personality button
      x, y, w, h = JL.rect_beside_dm(dm_x, 828, 192, 192, True)
      self.assertEqual((x + w, y + h / 2, w), (dm_x - 14, 924, 124))


class TestComma4Spot(unittest.TestCase):
  def test_spot(self):
    self.assertEqual((C4.JETLINK_CX, C4.JETLINK_CY, C4.JETLINK_D), (448, 148, 40))
    self.assertEqual(C4.jetlink_rect(), (428, 128, 468, 168))

  def test_clear_of_everything_else(self):
    r = C4.jetlink_rect()
    ov = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
    for name, other in (("record tap", C4.record_tap_rect()), ("record", C4.record_rect()), ("no-GPS", C4.nogps_rect()),
                        ("DM", C4.DM_ICON), ("personality", C4.personality_tap_rect()), ("pill", C4.PILL), ("gauge", C4.gauge_rect())):
      self.assertFalse(ov(r, other), name)
    self.assertTrue(r[2] <= C4.VIEW_W and r[0] >= 0 and r[3] <= C4.SCREEN_H)     # inside the camera view, not the side panel
    self.assertEqual(r[0], C4.nogps_rect()[0])                                    # same column as the no-GPS icon
    self.assertGreater(C4.nogps_rect()[1] - r[3], 0)                              # stacked above it


class Hud(H.Base):
  def setUp(self):
    super().setUp()
    self.painted = []
    self.ns["R"].paint_jetlink_icon = lambda cx, cy, state, d, frac: self.painted.append((cx, cy, state, d, frac))
    self.state.started = True
    self.state.jetlink_on = True
    self.state.engaged = False
    self.state.sm["modelV2"] = SimpleNamespace(big=False)
    self.state.sm.recv_frame["modelV2"] = 11

  S = min(1.0, 2100 / 2160, 1020 / 1080)         # the cluster scale of the real 3X content rect (2100 x 1020): 0.944
  D = 124 * S                                     # the same button size as the record and no-GPS buttons
  GAP = 6 * S + 8

  def render(self):
    c = self.composer()
    c.render(self.rect)
    return c

  def dm_x(self, rhd, pill):
    """Stock DM rect left edge as hud_compose places it: corner (30 + 96 from the content edge) plus the shift for the pill."""
    off = 30 + 96
    px = self.rect.x + (self.W - off if rhd else off)
    shift = (150 * self.S / 2 + 6 * self.S + 8 + 96) if pill else 0
    return px - 96 + (-shift if rhd else shift)

  def expect_cx(self, rhd, pill):
    x = self.dm_x(rhd, pill)
    return (x - self.GAP - self.D / 2) if rhd else (x + 192 + self.GAP + self.D / 2)

  def assertPainted(self, i, rhd, pill, state=None):
    cx, cy, st, d, frac = self.painted[i]
    self.assertAlmostEqual(cx, self.expect_cx(rhd, pill), places=3)
    self.assertEqual(cy, 30 + 1020 - 126)
    self.assertAlmostEqual(d, self.D, places=3)
    self.assertEqual(frac, 0.6)
    if state:
      self.assertEqual(st, state)


class TestHud3X(Hud):
  def test_off_paints_nothing_and_reserves_nothing(self):
    self.state.jetlink_on = False
    c = self.render()
    self.assertEqual(self.painted, [])
    self.assertIsNone(c.frame.jetlink_rect)
    self.assertNotIn("jetlink_icon", c.order)

  def test_enabled_beside_dm_with_personality_button(self):
    c = self.render()
    self.assertEqual(len(self.painted), 1)
    self.assertPainted(0, False, True, "enabled")
    self.assertAlmostEqual(self.painted[0][0], 504.7, delta=0.1)      # about 513 at scale 1 (the 2100 px content rect scales by 0.944)
    self.assertEqual(c.frame.jetlink_state, "enabled")
    self.assertEqual(c.order.index("jetlink_icon"), c.order.index("stock_dm") + 1)

  def test_ready_when_big_model(self):
    self.state.sm["modelV2"] = SimpleNamespace(big=True)
    self.render()
    self.assertEqual(self.painted[0][2], "ready")

  def test_driving_when_big_model_and_engaged(self):
    self.state.sm["modelV2"] = SimpleNamespace(big=True)
    self.state.engaged = True
    c = self.render()
    self.assertPainted(0, False, True, "driving")                     # same spot and size, only the look changes
    self.assertEqual(c.frame.jetlink_state, "driving")
    self.assertIn(c.frame.jetlink_rect, c.frame.keepouts)

  def test_linked_when_the_link_is_up_and_the_model_is_getting_ready(self):
    self.state.jetlink_progress = {"stage": "build", "code": "build"}
    c = self.render()
    self.assertPainted(0, False, True, "linked")
    self.assertEqual(c.frame.jetlink_state, "linked")

  def test_ready_when_the_big_model_waits_for_the_re_engage(self):
    self.state.jetlink_progress = {"stage": "connect", "code": "ready_waiting_window"}
    self.state.engaged = True
    self.render()
    self.assertPainted(0, False, True, "ready")                       # engaged on the small model: not the green ring

  def test_every_step_keeps_the_same_spot_and_size(self):
    spots = []
    for prog, big, eng in ((None, False, False), ({"code": "load"}, False, False), ({"code": "ready_waiting_window"}, False, False),
                           (None, True, False), (None, True, True)):
      self.painted.clear()
      self.state.jetlink_progress, self.state.engaged = prog, eng
      self.state.sm["modelV2"] = SimpleNamespace(big=big)
      self.render()
      spots.append(self.painted[0][:2] + self.painted[0][3:])
    self.assertEqual(len(set(spots)), 1)

  def test_engaged_small_model_stays_enabled(self):
    self.state.engaged = True
    self.render()
    self.assertEqual(self.painted[0][2], "enabled")

  def test_redesign_off_driving_state_too(self):
    self.toggles["RedesignUI"] = False
    self.state.sm["modelV2"] = SimpleNamespace(big=True)
    self.state.engaged = True
    self.render()
    self.assertPainted(0, False, False, "driving")

  def test_without_personality_button(self):
    self.policy = SimpleNamespace(get=lambda: {"hide_lead_marker": False, "onroad_distance_button": False})
    self.render()
    self.assertPainted(0, False, False)
    self.assertAlmostEqual(self.painted[0][0], 324.2, delta=0.1)      # about 328 at scale 1

  def test_rhd_mirrors(self):
    self.state.sm["driverMonitoringState"] = SimpleNamespace(isRHD=True)
    self.render()
    self.assertPainted(0, True, True)
    self.painted.clear()
    self.policy = SimpleNamespace(get=lambda: {"hide_lead_marker": False, "onroad_distance_button": False})
    self.render()
    self.assertPainted(0, True, False)

  def test_keepouts_include_the_icon_and_it_clears_the_dm(self):
    c = self.render()
    r = c.frame.jetlink_rect
    for lst in (c.frame.keepouts, c.frame.lead_keepouts, c.frame.label_keepouts, c.frame.dm_keepouts):
      self.assertIn(r, lst)
    self.assertFalse(H.overlaps(r, c.frame.stock_dm_rect))
    self.assertFalse(H.overlaps(r, c.frame.personality_rect))

  def test_redesign_off_draws_beside_the_stock_corner(self):
    self.toggles["RedesignUI"] = False
    self.render()
    self.assertPainted(0, False, False, "enabled")

  def test_compact_rect_has_no_icon(self):
    c = self.composer()
    c.render(H.Rect(0, 0, 1000, 600))
    self.assertEqual(self.painted, [])

  def test_painter_failure_is_contained(self):
    def boom(*a, **k):
      raise RuntimeError("x")
    self.ns["R"].paint_jetlink_icon = boom
    c = self.render()
    self.assertIn("jetlink_icon", c.disabled)
    self.assertTrue(self.log.errors)
    self.assertEqual(list(self.calls)[-2:], ["stock_dm", "alert"])
    self.calls.clear()
    c.render(self.rect)                                          # off for the rest of the drive, frame still complete
    self.assertEqual(list(self.calls)[-2:], ["stock_dm", "alert"])


if __name__ == "__main__":
  unittest.main()
