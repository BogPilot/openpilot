"""First-boot training no longer asks to share driver monitoring data (Improve Driver Monitoring page).
BogPilot sends no telemetry, so the page is skipped and RecordFront stays No unless it was already set."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("pyray")

import pyray as rl

from openpilot.selfdrive.ui.layouts import onboarding as tici_onboarding

MICI_SOURCE = Path(__file__).resolve().parents[1] / "mici" / "layouts" / "onboarding.py"


class FakeParams:
  def __init__(self, **values):
    self.values, self.puts = dict(values), []

  def get(self, key):
    return self.values.get(key)

  def get_bool(self, key):
    return bool(self.values.get(key))

  def put_bool(self, key, val, block=False):
    self.values[key] = val
    self.puts.append((key, val))


def _guide(monkeypatch, params, step):
  monkeypatch.setattr(tici_onboarding, "ui_state", NS(params=params))
  monkeypatch.setattr(tici_onboarding.rl, "check_collision_point_rec", lambda *_: True)
  monkeypatch.setattr(tici_onboarding.gui_app, "pop_widget", lambda: None)
  guide = object.__new__(tici_onboarding.TrainingGuide)
  guide._step = step
  guide._image_paths = [f"step{i}.png" for i in range(len(tici_onboarding.STEP_RECTS))]
  guide._completed_callback = None
  return guide


def test_tici_guide_steps_over_the_data_sharing_page_and_sets_no(monkeypatch):
  params = FakeParams()
  guide = _guide(monkeypatch, params, tici_onboarding.DM_RECORD_STEP - 1)
  guide._handle_mouse_release(rl.Vector2(0, 0))
  assert guide._step == tici_onboarding.DM_RECORD_STEP + 1
  assert params.puts == [("RecordFront", False)]


def test_tici_guide_never_overrides_an_existing_choice(monkeypatch):
  params = FakeParams(RecordFront=True)
  guide = _guide(monkeypatch, params, tici_onboarding.DM_RECORD_STEP - 1)
  guide._handle_mouse_release(rl.Vector2(0, 0))
  assert guide._step == tici_onboarding.DM_RECORD_STEP + 1
  assert params.puts == []


def test_tici_guide_other_steps_do_not_touch_the_param(monkeypatch):
  params = FakeParams()
  for step in (0, 5, tici_onboarding.DM_RECORD_STEP + 1):
    guide = _guide(monkeypatch, params, step)
    guide._handle_mouse_release(rl.Vector2(0, 0))
    assert guide._step == step + 1
  assert params.puts == []


def test_mici_guide_has_no_data_sharing_page():
  source = MICI_SOURCE.read_text()
  assert "TrainingGuideRecordFront" not in source
  assert "allow data uploading" not in source
  assert 'put_bool("RecordFront", True' not in source


# comma four: the driver camera check is now the last training step, so it must turn the cabin camera off when it leaves
# and must not turn it back on while it slides away or after it's popped. The camera stays on during the check itself.
from openpilot.selfdrive.ui.mici.layouts import onboarding as mici_onboarding
from openpilot.system.ui.widgets.nav_widget import NavWidget


class FakeDialog:
  def __init__(self, params):
    self.params, self.hidden = params, 0

  def hide_event(self):
    self.hidden += 1
    self.params.put_bool("IsDriverViewEnabled", False)


def _dm_check(monkeypatch, params, dismissing=False, in_stack=True):
  monkeypatch.setattr(mici_onboarding, "ui_state", NS(params=params, sm=NS(recv_frame={})))
  monkeypatch.setattr(mici_onboarding, "device", NS(awake=True))
  monkeypatch.setattr(mici_onboarding.gui_app, "widget_in_stack", lambda w: in_stack)
  monkeypatch.setattr(NavWidget, "_update_state", lambda self: None)
  monkeypatch.setattr(NavWidget, "hide_event", lambda self: None)
  monkeypatch.setattr(mici_onboarding.TrainingGuideDMTutorial, "is_dismissing", property(lambda self: dismissing))
  page = object.__new__(mici_onboarding.TrainingGuideDMTutorial)
  page._dialog = FakeDialog(params)
  return page


def test_mici_dm_check_keeps_camera_on_while_shown(monkeypatch):
  params = FakeParams(IsDriverViewEnabled=False)
  _dm_check(monkeypatch, params)._update_state()
  assert params.values["IsDriverViewEnabled"] is True


def test_mici_dm_check_does_not_turn_camera_back_on_while_sliding_away(monkeypatch):
  params = FakeParams(IsDriverViewEnabled=False)
  _dm_check(monkeypatch, params, dismissing=True)._update_state()
  assert params.puts == []


def test_mici_dm_check_does_not_turn_camera_back_on_after_pop(monkeypatch):
  params = FakeParams(IsDriverViewEnabled=False)
  _dm_check(monkeypatch, params, in_stack=False)._update_state()
  assert params.puts == []


def test_mici_dm_check_turns_camera_off_when_hidden(monkeypatch):
  params = FakeParams(IsDriverViewEnabled=True)
  page = _dm_check(monkeypatch, params)
  page.hide_event()
  assert page._dialog.hidden == 1
  assert params.values["IsDriverViewEnabled"] is False


def test_mici_guide_still_defaults_driver_video_upload_off():
  source = MICI_SOURCE.read_text()
  assert 'put_bool("RecordFront", False' in source
