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
