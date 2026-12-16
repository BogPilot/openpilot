"""Regen Limit Volume: the Pre-AP "Brake if needed" alert (events.py preapRegenLimit) gets its own Alert Volume row.

Auto (the default) keeps the PromptVolume level and floors, so the default sound is unchanged. A level from 0 (Muted) to 100 applies to
that alert only. Every other prompt, every warning and every openpilot disengage keeps its own key and floor. No audio device.
"""
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.cereal import log
from openpilot.common import bogpilot_alert_volumes as common_av
from openpilot.selfdrive.ui import soundd
from openpilot.selfdrive.ui.bogpilot import alert_volumes as av
from openpilot.selfdrive.ui.bogpilot import phase2_sounds as ps

AudibleAlert = log.SelfdriveState.AudibleAlert
ROOT = Path(__file__).resolve().parents[3]  # openpilot/
REGEN = "preapRegenLimit/warning"
KEY = av.REGEN_LIMIT_VOLUME_KEY


@pytest.fixture
def store(tmp_path, monkeypatch):
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  monkeypatch.setattr(soundd, "_bogpilot_params_dir", lambda: tmp_path)
  import openpilot.common.params as p
  monkeypatch.setattr(p, "Params", lambda: type("P", (), {"get": lambda s, k: None})())
  return tmp_path


def _cp(fingerprint, long=True):
  return SimpleNamespace(carFingerprint=fingerprint, dashcamOnly=False, openpilotLongitudinalControl=long)


PREAP_CP, AP1_S_CP, AP1_X_CP = _cp("TESLA_PREAP_MODELS"), _cp("TESLA_AP1_MODELS"), _cp("TESLA_AP1_MODELX")


@pytest.fixture
def car(monkeypatch):
  """Set the car the settings page sees (ui_state.CP, as the Vehicle page reads it)."""
  from openpilot.selfdrive.ui.ui_state import ui_state

  def set_car(cp):
    monkeypatch.setattr(ui_state, "CP", cp, raising=False)
  return set_car


def _event_alerts():
  """(event name, AudibleAlert name) for every literal Alert in events.py, read from the source."""
  src = (ROOT / "selfdrive/selfdrived/events.py").read_text()
  out, cur = [], None
  for line in src.splitlines():
    m = re.match(r"\s*EventName\.(\w+):\s*\{", line)
    if m:
      cur = m.group(1)
    for s in re.findall(r"AudibleAlert\.(\w+)", line):
      out.append((cur, s))
  return out


def test_key_and_defaults():
  assert KEY == "RegenLimitVolume"
  assert av.BOGPILOT_VOLUME_DEFAULTS[KEY] == "101" and KEY in av.VOLUME_PARAM_KEYS
  assert KEY not in av.SAFETY_FLOOR_KEYS and KEY not in av.AMBIENT_FLOOR_KEYS
  # the safety categories are unchanged: Prompt keeps its floor and Auto floor
  assert av.SAFETY_FLOOR_KEYS == ("PromptVolume", "PromptDistractedVolume", "WarningSoftVolume", "WarningImmediateVolume")
  assert av.AMBIENT_FLOOR_KEYS == av.SAFETY_FLOOR_KEYS
  # the two copies of the policy stay identical
  assert (ROOT / "common/bogpilot_alert_volumes.py").read_text() == Path(av.__file__).read_text()
  assert common_av.alert_volume_key("PromptVolume", REGEN, {KEY: 0}) == KEY
  # the prefix is the one the onroad red border already uses for this alert
  from openpilot.selfdrive.ui.onroad.bogpilot.alert_banner_logic import REGEN_LIMIT_ALERT
  assert av.REGEN_LIMIT_ALERT_PREFIX == REGEN_LIMIT_ALERT
  assert soundd.alert_volume_key is av.alert_volume_key   # soundd uses the shared policy, not its fallback


def test_alert_definition_unchanged():
  block = (ROOT / "selfdrive/selfdrived/events.py").read_text().split("EventName.preapRegenLimit: {", 1)[1].split("},", 1)[0]
  assert '"Brake if needed"' in block and "Regen limit: the car can't slow this fast" in block
  assert "AlertStatus.userPrompt, AlertSize.mid" in block
  assert "Priority.MID, VisualAlert.none, AudibleAlert.promptRepeat, .2" in block


@pytest.mark.parametrize("pct, expected", [(101, "PromptVolume"), (250, "PromptVolume"), (100, KEY), (40, KEY), (0, KEY)])
def test_regen_alert_key(pct, expected):
  assert av.alert_volume_key("PromptVolume", REGEN, {KEY: pct}) == expected


def test_default_and_bad_values_keep_prompt():
  assert av.alert_volume_key("PromptVolume", REGEN, {}) == "PromptVolume"
  assert av.alert_volume_key("PromptVolume", REGEN, {KEY: "x"}) == "PromptVolume"
  assert av.alert_volume_key("PromptVolume", REGEN, None) == "PromptVolume"


def test_only_the_regen_limit_event_can_leave_its_key():
  muted = {KEY: 0}
  events = _event_alerts()
  assert ("preapRegenLimit", "promptRepeat") in events
  assert [e for e, _ in events if e and e.startswith("preapRegenLimit")] == ["preapRegenLimit"]
  for sound, key in soundd._VOLUME_ALERT_KEYS.items():
    for name, _ in events:
      for et in ("warning", "permanent", "softDisable", "immediateDisable", "userDisable", "noEntry", "preEnable"):
        got = av.alert_volume_key(key, f"{name}/{et}", muted)
        if name == "preapRegenLimit" and key == "PromptVolume":
          assert got == KEY
        else:
          assert got == key, (name, et, key)
    # the regen alertType never moves a warning, distracted prompt, engage, disengage or refuse sound
    if key != "PromptVolume":
      assert av.alert_volume_key(key, REGEN, muted) == key
  assert av.alert_volume_key(None, REGEN, muted) is None   # unmapped sounds stay ambient in soundd


def test_gain_muted_default_and_controller_off():
  amb = 0.6
  muted = {KEY: 0, "PromptVolume": 25}
  k = av.alert_volume_key("PromptVolume", REGEN, muted)
  assert av.resolve_alert_gain(alert_volume_control=True, percent=muted[k], ambient=amb, key=k) == 0.0
  assert av.resolve_alert_gain(alert_volume_control=True, percent=30, ambient=amb, key=KEY) == pytest.approx(0.30)  # no floor
  # controller off: every alert, this one too, follows the automatic volume (same as Engage / Disengage today)
  assert av.resolve_alert_gain(alert_volume_control=False, percent=0, ambient=amb, key=KEY) == amb
  # default: exactly the PromptVolume gain, floors included
  for prompt in (25, 80, 101):
    k = av.alert_volume_key("PromptVolume", REGEN, {KEY: 101, "PromptVolume": prompt})
    assert k == "PromptVolume"
    assert (av.resolve_alert_gain(alert_volume_control=True, percent=prompt, ambient=amb, key=k)
            == av.resolve_alert_gain(alert_volume_control=True, percent=prompt, ambient=amb, key="PromptVolume"))


def test_muting_regen_keeps_other_prompts_and_warnings_audible():
  amb = 0.5
  pct = {KEY: 0, "PromptVolume": 0, "PromptDistractedVolume": 0, "WarningSoftVolume": 0, "WarningImmediateVolume": 0}
  for alert_type, sound_key in (("steerSaturated/warning", "PromptVolume"), ("preapEpasNotSteering/warning", "PromptVolume"),
                                ("speedTooHigh/warning", "PromptVolume"), ("laneChangeBlocked/warning", "PromptVolume"),
                                ("driverDistracted2/warning", "PromptDistractedVolume"), ("fcw/permanent", "WarningSoftVolume"),
                                ("steerUnavailable/immediateDisable", "WarningImmediateVolume")):
    k = av.alert_volume_key(sound_key, alert_type, pct)
    assert k == sound_key
    assert av.resolve_alert_gain(alert_volume_control=True, percent=pct[k], ambient=amb, key=k) >= max(0.25, amb)


def _soundd():
  s = object.__new__(soundd.Soundd)
  s.loaded_sounds = {k: np.zeros(4800, dtype=np.float32) for k in soundd.sound_list}
  s.current_alert = s.current_sound = AudibleAlert.none
  s.current_sound_frame = 0
  s.ramp_start_volume, s.ramp_start_time = soundd.MIN_VOLUME, 0.0
  s.selfdrive_timeout_alert = s.pending_stop = False
  s.current_volume = soundd.MIN_VOLUME
  s._bp_alert_type = ""
  return s


class _SM(dict):
  def __init__(self, sound, alert_type):
    super().__init__(selfdriveState=SimpleNamespace(alertSound=SimpleNamespace(raw=sound), alertType=alert_type))
    self.updated = {"selfdriveState": True}


def _key(s, pct):
  return av.alert_volume_key(soundd._VOLUME_ALERT_KEYS.get(s.current_alert), s._bp_alert_type, pct)


def test_soundd_latches_the_alert_that_owns_the_sound():
  s, muted = _soundd(), {KEY: 0}
  s.get_audible_alert(_SM(AudibleAlert.promptRepeat, REGEN))
  assert s.current_alert == AudibleAlert.promptRepeat and _key(s, muted) == KEY
  # the alert ends: the looping tail keeps the regen key, so a muted alert does not get loud for its last loop
  s.current_sound_frame = 10 ** 6
  s.get_audible_alert(_SM(AudibleAlert.none, ""))
  assert s.pending_stop and s.current_alert == AudibleAlert.promptRepeat and _key(s, muted) == KEY
  # another promptRepeat alert takes over the same sound: it is back on PromptVolume and its floor
  s.get_audible_alert(_SM(AudibleAlert.promptRepeat, "steerSaturated/warning"))
  assert _key(s, muted) == "PromptVolume"
  # a higher priority warning: its own key
  s.get_audible_alert(_SM(AudibleAlert.warningImmediateSystem, "steerUnavailable/immediateDisable"))
  assert s.current_alert == AudibleAlert.warningImmediateSystem and _key(s, muted) == "WarningImmediateVolume"
  # openpilot disengage sound: DisengageVolume, as before
  s.get_audible_alert(_SM(AudibleAlert.disengage, "pcmDisable/userDisable"))
  assert _key(s, muted) == "DisengageVolume"


def test_soundd_thread_uses_the_latched_type():
  src = Path(soundd.__file__).read_text()
  assert ("key = alert_volume_key(_VOLUME_ALERT_KEYS.get(self.current_alert), self._bp_alert_type, self._bp_volume_percents)"
          in src)
  assert "self._bp_alert_type = sm['selfdriveState'].alertType" in src


def test_soundd_loads_the_row(store):
  s = _soundd()
  (store / "AlertVolumeControl").write_text("1")
  (store / KEY).write_text("0")
  s._bp_reload_volumes()
  assert s._bp_alert_volume_control and s._bp_volume_percents[KEY] == 0
  (store / KEY).unlink()
  s._bp_reload_volumes()
  assert s._bp_volume_percents[KEY] == 101


def test_ui_row_uses_the_volume_layout(car, store):
  car(PREAP_CP)
  assert (KEY, "Regen Limit Volume", 0, ps.AUTO) in ps.VOLUME_ROWS
  assert KEY not in ps.WARNING_FLOOR_KEYS and ps.mute_button_title(KEY) == "Mute"
  ps.set_controller(True)
  row = next(r for r in ps.rows() if r["key"] == KEY)
  assert row["visible"] and row["value"] == 101 and row["label"] == "Auto" and row["can_silence"]
  assert row["buttons"] == ["Mute", ps.MINUS_GLYPH, "Auto", ps.PLUS_GLYPH]
  assert ps.default_volume(KEY) == 101 and ps.is_default_volume(KEY)
  # Mute -> 0 and the stored restore level; the gain is silent; Mute again restores Auto
  assert ps.toggle_mute(KEY) == 0 and ps.is_muted(KEY) and ps.read_volume(KEY) == 0
  assert ps.effective_gain(KEY, 0.4) == 0.0
  assert ps.toggle_mute(KEY) == 101 and not ps.is_muted(KEY)
  assert ps.set_volume(KEY, -5) == 0 and ps.set_volume(KEY, 500) == 101
  # Prompt Volume itself still cannot go silent
  assert ps.toggle_mute("PromptVolume") == 25 and ps.effective_gain("PromptVolume", 0.4) == pytest.approx(0.4)


def test_section_and_global_resets_restore_auto(store):
  assert ps.section_defaults()[KEY] == "101"
  ps.set_controller(True)
  ps.set_volume(KEY, 0)
  ps.write_volume_default(KEY, ps.section_defaults()[KEY])
  assert ps.read_volume(KEY) == 101
  from openpilot.system.bogpilot import toggle_reset
  assert toggle_reset.shipping_defaults()[KEY] == "101" and toggle_reset.reset_defaults()[KEY] == "101"
  from openpilot.system.bogpilot.settings_backup import FILE_KEYS
  assert KEY in FILE_KEYS


@pytest.mark.parametrize("cp, shown", [(PREAP_CP, True), (_cp("TESLA_PREAP_MODELS", long=False), True), (AP1_S_CP, False),
                                       (AP1_X_CP, False), (None, False), (_cp("TOYOTA_COROLLA"), False),
                                       (SimpleNamespace(carFingerprint="TESLA_PREAP_MODELS", dashcamOnly=True), False)])
def test_row_shown_on_pre_ap_only(car, store, cp, shown):
  car(cp)
  ps.set_controller(True)
  assert ps.row_shown(KEY) is shown
  assert all(ps.row_shown(k) for k in ps.VOLUME_KEYS if k != KEY)   # every other row ignores the car
  vis = {r["key"]: r["visible"] for r in ps.rows()[1:]}
  assert vis[KEY] is shown and all(v for k, v in vis.items() if k != KEY)
  # hidden is visibility only: the saved value and soundd's key choice are unchanged
  ps.set_volume(KEY, 0)
  assert ps.read_volume(KEY) == 0 and av.alert_volume_key("PromptVolume", REGEN, {KEY: 0}) == KEY


def test_row_level_matches_the_controller():
  from openpilot.selfdrive.ui.bogpilot import tuning_level
  assert tuning_level.row_level(KEY) == tuning_level.row_level("PromptVolume") == tuning_level.row_level(ps.PARENT_KEY) == 2


def test_help_entry():
  from openpilot.selfdrive.ui.bogpilot.toggle_help import HELP
  h = HELP[KEY]
  assert "Brake if needed" in h.what and "Prompt Volume" in h.what and "Muted" in h.range
  assert "never mutes any other alert" in h.note


# ---- native: the real Alert Volume Controller page (RAYLIB_BACKEND=headless)
import os  # noqa: E402

HEADLESS = pytest.mark.skipif(os.getenv("RAYLIB_BACKEND") != "headless", reason="requires authorized native headless render")


@pytest.fixture
def ui_modules():
  # Build the widget stack (and the UIState singleton) before `store` stubs Params, as test_phase2_sounds_section_reset does.
  from openpilot.selfdrive.ui.bogpilot import gated_actions
  return gated_actions


@pytest.fixture
def layout(ui_modules, store, monkeypatch):
  gated_actions = ui_modules
  import raylib_nb as rl
  from openpilot.system.ui.lib.application import gui_app
  if not rl.is_window_ready():
    if not gui_app.big_ui():
      gui_app._width, gui_app._height = 2160, 1080
      gui_app._scaled_width, gui_app._scaled_height = int(2160 * gui_app._scale), int(1080 * gui_app._scale)
    gui_app.init_window("Regen Limit Volume")
  monkeypatch.setattr(gated_actions, "_confirm_dialog", lambda text, yes: yes())
  return ps.create_volume_layout()


def _render(layout, frames=3, shot=None):
  import raylib_nb as rl
  for i in range(frames):
    rl.begin_drawing()
    rl.clear_background(rl.BLACK)
    layout.render(rl.Rectangle(550, 25, 1560, 1030))
    if shot and i == frames - 1:
      img = rl.load_image_from_screen()
      rl.export_image(img, shot)
      rl.unload_image(img)
    rl.end_drawing()


def _render_rows(layout, shot, y=-560):
  """Evidence only: the page drawn taller than the headless window and shifted up, so the rows around the new one show."""
  import raylib_nb as rl
  for i in range(3):
    rl.begin_drawing()
    rl.clear_background(rl.BLACK)
    layout.render(rl.Rectangle(550, y, 1560, 1100 - y))
    if i == 2:
      img = rl.load_image_from_screen()
      rl.export_image(img, shot)
      rl.unload_image(img)
    rl.end_drawing()


@HEADLESS
def test_native_row_mutes_only_this_alert(car, layout, store):
  car(PREAP_CP)
  from openpilot.selfdrive.ui.bogpilot.gated_actions import GatedValueStepAction
  row = layout.volumes[KEY]
  a = row.action_item
  assert isinstance(a, GatedValueStepAction)
  assert [b() if callable(b) else b for b in a.buttons] == ["Mute", "-", "Auto", "+"]
  assert a.hint_text == "default: Auto" and not a.highlighted
  layout.refresh(force=True)
  assert not row.is_visible                       # controller off: hidden with the other rows, every alert on Auto
  ps.set_controller(True)
  layout.refresh(force=True)
  _render(layout)
  assert row.is_visible
  keys = list(layout.volumes)
  assert keys.index(KEY) == keys.index("RefuseVolume") + 1
  layout.on_button(KEY, 0)                        # Mute
  assert ps.read_volume(KEY) == 0 and ps.is_muted(KEY) and (store / f"{KEY}PreMute").read_text() == "101"
  layout.refresh(force=True)
  assert a.selected_button == 0
  layout.on_button(KEY, 3)                        # + after a mute: 1 %, restore memory cleared
  assert ps.read_volume(KEY) == 1 and not ps.is_muted(KEY)
  # every other row is untouched, and Prompt Volume still stops at its 25 % Min
  assert all(ps.read_volume(k) == 101 for k in ps.VOLUME_KEYS if k != KEY)
  layout.on_button("PromptVolume", 0)
  assert ps.read_volume("PromptVolume") == 25
  shots = os.getenv("REGEN_SHOTS")
  if shots:
    ps.set_volume("PromptVolume", 101)
    assert ps.toggle_mute(KEY) == 0 and ps.is_muted(KEY)
    layout.refresh(force=True)
    _render_rows(layout, os.path.join(shots, "alert_volume_regen_muted.png"))


@HEADLESS
@pytest.mark.parametrize("name, cp, shown", [("preap", PREAP_CP, True), ("ap1_ms", AP1_S_CP, False), ("ap1_mx", AP1_X_CP, False)])
def test_native_row_on_pre_ap_only(car, layout, store, name, cp, shown):
  car(cp)
  ps.set_controller(True)
  layout.refresh(force=True)
  _render(layout)
  assert layout.volumes[KEY].is_visible is shown
  assert all(row.is_visible for k, row in layout.volumes.items() if k != KEY)
  shots = os.getenv("REGEN_SHOTS")
  if shots:
    _render_rows(layout, os.path.join(shots, f"alert_volume_{name}.png"), y=-420)


# ---- comma 4 (mici): the same 3X page drawn off screen becomes cards (layout.PageHost), so the row and its gate carry over
def _comma4_rows(layout):
  import raylib_nb as rl
  from openpilot.selfdrive.ui.bogpilot import row_model as rm
  from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.layout import HOST_RECT
  return [rm.Row(i) for i in rm.record(layout, rl.Rectangle(*HOST_RECT))]


def _shot(draw, shot):
  import raylib_nb as rl
  for i in range(3):
    rl.begin_drawing()
    rl.clear_background(rl.BLACK)
    rl.begin_scissor_mode(0, 0, 2160, 1080)   # the headless backend writes the batch to the screen on this flush
    draw()
    rl.end_scissor_mode()
    if i == 2:
      img = rl.load_image_from_screen()
      rl.export_image(img, shot)
      rl.unload_image(img)
    rl.end_drawing()


def _render_comma4(rows, shot, stepper=None):
  """Evidence only: the volume cards from Refuse on, at the comma 4 card size (402x180); and, when the Regen Limit Volume card
  exists, its stepper page (536x240) in a second file. Drawn on the larger test window."""
  import raylib_nb as rl
  from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.widgets import StepperPage, cards_for
  start = next(i for i, r in enumerate(rows) if r.title() == "Refuse Volume")
  cards = [c for r in rows[start:start + 3] for c in cards_for(r, lambda *_: None, lambda *_: None)]
  _shot(lambda: [card.render(rl.Rectangle(20 + n * 420, 20, 402, 180)) for n, card in enumerate(cards)], shot)
  if stepper is not None:
    page = StepperPage(stepper)

    def draw():
      page.render(rl.Rectangle(0, 0, 536, 240))
      rl.draw_rectangle_lines(0, 0, 537, 241, rl.GRAY)   # the comma 4 screen outline
    _shot(draw, shot.replace(".png", "_stepper.png"))


@HEADLESS
@pytest.mark.parametrize("name, cp, shown", [("preap", PREAP_CP, True), ("ap1_ms", AP1_S_CP, False), ("ap1_mx", AP1_X_CP, False)])
def test_comma4_card_matches_the_3x_row(car, layout, store, name, cp, shown):
  from openpilot.selfdrive.ui.bogpilot import row_model as rm
  from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.widgets import cards_for, mici_title
  car(cp)
  ps.set_controller(True)
  layout.refresh(force=True)
  rows = _comma4_rows(layout)
  titles = [r.title() for r in rows]
  assert ("Regen Limit Volume" in titles) is shown
  # the other volume rows are on the comma 4 for every car
  for _k, title, _lo, _hi in ps.VOLUME_ROWS:
    if title != "Regen Limit Volume":
      assert title in titles
  regen = next((r for r in rows if r.title() == "Regen Limit Volume"), None)
  if shown:
    assert regen.kind == rm.STEPPER and regen.help_key == KEY == layout.volumes[KEY].help_key
    assert (regen.value(), regen.leading(), regen.trailing()) == ("Auto", ["Mute"], [])
    assert "Auto" in regen.hint() and not regen.highlighted()
    cards = cards_for(regen, lambda *_: None, lambda *_: None)
    refuse = cards_for(next(r for r in rows if r.title() == "Refuse Volume"), lambda *_: None, lambda *_: None)[0]
    # nested under the controller like its siblings: same "↳ " card prefix as Refuse Volume
    assert len(cards) == 1 and cards[0].text == refuse.text.replace(mici_title("Refuse Volume"), mici_title("Regen Limit Volume"))
    assert cards[0].text.endswith(mici_title("Regen Limit Volume")) and cards[0].value == "Auto"
    # same buttons as the 3X row: Mute -> Muted (0), Mute again -> Auto, then the 0 to Auto range
    assert regen.press_leading(0) and regen.value() == "Muted" and ps.read_volume(KEY) == 0
    assert regen.press_leading(0) and regen.value() == "Auto"
    assert regen.minus() and regen.value() == "100%"
    for _ in range(120):
      regen.minus()
    assert regen.value() == "Muted" and ps.read_volume(KEY) == 0
    assert regen.plus() and regen.value() == "1%"
    ps.set_volume(KEY, 101)
  shots = os.getenv("REGEN_SHOTS")
  if shots:
    _render_comma4(rows, os.path.join(shots, f"comma4_alert_volume_{name}.png"), stepper=regen)
