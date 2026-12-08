"""BogPilot's additions over Jetlink: the read-only Big model line, the Jetlink Model page, the comma-side download rules and
the early warp hook. Pure Python: fake params, a fake Models, no network, no cameras."""
import json
import time
import types

import pytest

from openpilot import jetlink_adapter, jetlink_download as dl
from openpilot.selfdrive.ui import jetlink_ui
from openpilot.selfdrive.ui.bogpilot import jetlink_model_picker as picker

pytest.importorskip("jetlink.openpilot.models")
GB = 1024 ** 3


class FakeParams(dict):
  def get(self, key, block=False):
    return dict.get(self, key)

  def put(self, key, value, block=False):
    self[key] = value

  def put_bool(self, key, value, block=False):
    self[key] = bool(value)

  def get_bool(self, key, block=False):
    return bool(dict.get(self, key))

  def remove(self, key):
    self.pop(key, None)


# ---------------------------------------------------------------- download rules

def ok_free(_):
  return 100 * GB


@pytest.mark.parametrize("params,state", [
  ({"IsOffroad": False}, dl.CAR_ON),
  ({"IsOffroad": True, dl.PAUSED_KEY: True}, dl.PAUSED),
  ({"IsOffroad": True, "NetworkMetered": True}, dl.WAIT_WIFI),
  ({"IsOffroad": True, "NetworkMetered": True, dl.CELLULAR_KEY: True}, None),
  ({"IsOffroad": True}, None),
])
def test_check_rules(tmp_path, params, state):
  p = FakeParams(params)
  assert dl.check(p.get, GB, tmp_path / "m.onnx", free=ok_free)[0] == state


def test_check_keeps_six_gb_free(tmp_path):
  p = FakeParams({"IsOffroad": True})
  dest = tmp_path / "m.onnx"
  assert dl.check(p.get, 2 * GB, dest, free=lambda _: 8 * GB)[0] is None              # 8 - 2 = 6 left: allowed
  state, why = dl.check(p.get, 2 * GB, dest, free=lambda _: 8 * GB - 1)
  assert state == dl.LOW_SPACE and "6 GB" in why


def test_check_counts_the_part_already_downloaded(tmp_path):
  p = FakeParams({"IsOffroad": True})
  dest = tmp_path / "m.onnx"
  with open(str(dest) + ".part", "wb") as f:
    f.truncate(1 << 20)
  # 6 GB + (size - part) exactly: allowed only because the .part counts
  assert dl.check(p.get, 2 << 20, dest, free=lambda _: 6 * GB + (1 << 20))[0] is None


class FakeModels:
  def __init__(self, op, dest, size=4 << 20, have=False):
    self.op, self._dest, self._size, self._have, self.calls = op, dest, size, have, []

  def selected_model(self):
    return {"name": "Big One", "ref": "abc", "oid": "0" * 64, "size": self._size}

  def has_file(self, model):
    return self._have

  def model_path(self, model):
    return self._dest

  def fetch_shipped_model(self, progress=None, should_stop=None, retrying=None):
    self.calls.append(1)
    if self._have:
      return self._dest
    for i in range(1, 5):
      if should_stop is not None and should_stop():
        raise RuntimeError("stopped")
      if progress is not None:
        progress(i / 4)
    return self._dest


def fake(tmp_path, params, **kw):
  op = types.SimpleNamespace(get=params.get, put=params.put)
  m = FakeModels(op, tmp_path / "m.onnx", **kw)
  m.fetch = dl.guard(FakeModels.fetch_shipped_model).__get__(m)
  return m


def test_guard_runs_and_shows_progress(tmp_path, monkeypatch):
  monkeypatch.setattr(dl, "free_bytes", ok_free)
  p = FakeParams({"IsOffroad": True})
  m = fake(tmp_path, p)
  seen = []
  assert m.fetch(progress=seen.append) == tmp_path / "m.onnx"
  assert seen == [0.25, 0.5, 0.75, 1.0]
  assert p[dl.STATE_KEY]["state"] == dl.DONE


@pytest.mark.parametrize("params,state", [({"IsOffroad": False}, dl.CAR_ON), ({"IsOffroad": True, "NetworkMetered": True}, dl.WAIT_WIFI),
                                          ({"IsOffroad": True, dl.PAUSED_KEY: True}, dl.PAUSED)])
def test_guard_holds_without_downloading(tmp_path, monkeypatch, params, state):
  monkeypatch.setattr(dl, "free_bytes", ok_free)
  p = FakeParams(params)
  m = fake(tmp_path, p)
  with pytest.raises(dl.DownloadHeld):
    m.fetch()
  assert m.calls == [] and p[dl.STATE_KEY]["state"] == state


def test_cancel_stops_a_running_download_and_keeps_it_held(tmp_path, monkeypatch):
  monkeypatch.setattr(dl, "free_bytes", ok_free)
  monkeypatch.setattr(dl, "CHECK_EVERY_S", 0.0)
  p = FakeParams({"IsOffroad": True})
  m = fake(tmp_path, p)

  def progress(frac):
    if frac >= 0.5:
      p[dl.PAUSED_KEY] = True   # the Cancel button
  with pytest.raises(RuntimeError):
    m.fetch(progress=progress)
  assert p[dl.STATE_KEY]["state"] == dl.PAUSED
  p[dl.PAUSED_KEY] = False      # Resume
  assert m.fetch() == tmp_path / "m.onnx"


def test_car_on_mid_download_stops_it(tmp_path, monkeypatch):
  monkeypatch.setattr(dl, "free_bytes", ok_free)
  monkeypatch.setattr(dl, "CHECK_EVERY_S", 0.0)
  p = FakeParams({"IsOffroad": True})
  m = fake(tmp_path, p)
  with pytest.raises(RuntimeError):
    m.fetch(progress=lambda f: p.update(IsOffroad=False) if f >= 0.25 else None)
  assert p[dl.STATE_KEY]["state"] == dl.CAR_ON


def test_a_model_already_here_is_not_checked(tmp_path):
  p = FakeParams({"IsOffroad": False})
  m = fake(tmp_path, p, have=True)
  assert m.fetch() == tmp_path / "m.onnx" and dl.STATE_KEY not in p


def test_install_wraps_once():
  from jetlink.openpilot.models import Models
  assert dl.install()
  once = Models.fetch_shipped_model
  assert dl.install() and Models.fetch_shipped_model is once
  assert getattr(once, "__bogpilot_guard__", False)


def test_parse_state():
  assert dl.parse_state(json.dumps({"state": "done"})) == {"state": "done"}
  assert dl.parse_state(b"") is None and dl.parse_state("nope") is None and dl.parse_state(None) is None


# ---------------------------------------------------------------- adapter

def test_adapter_shares_the_big_model_pick():
  a = jetlink_adapter.adapter()
  assert a.KEYS.big_model == "JetlinkBigModel"
  assert a.KEYS.link == "JetlinkLink"


def test_early_warp_off_hands_over_no_cameras(monkeypatch):
  a = jetlink_adapter.adapter()
  monkeypatch.setattr(type(a), "get", lambda self, key: False if key == "JetlinkEarlyWarp" else None)
  assert a.camera_clients() is None


class FakeVipc:
  streams: set = set()
  connects = True

  def __init__(self, name, stream, conflate):
    self.stream = stream

  @staticmethod
  def available_streams(name, block):
    return FakeVipc.streams

  def connect(self, blocking):
    return FakeVipc.connects


@pytest.fixture
def vipc(monkeypatch):
  mod = pytest.importorskip("msgq.visionipc")
  monkeypatch.setattr(mod, "VisionIpcClient", FakeVipc)
  monkeypatch.setattr(jetlink_adapter, "CAMERA_CONNECT_S", 0.1)
  FakeVipc.streams, FakeVipc.connects = set(), True
  a = jetlink_adapter.adapter()
  monkeypatch.setattr(type(a), "get", lambda self, key: None)
  return mod, a


def test_early_warp_without_camerad_is_none(vipc):
  assert vipc[1].camera_clients() is None


def test_early_warp_pairs_road_and_wide(vipc):
  _, a = vipc
  from openpilot.cereal.visionipc import VisionStreamType as T
  FakeVipc.streams = {T.VISION_STREAM_NARROW_ROAD, T.VISION_STREAM_WIDE_ROAD}
  main, extra = a.camera_clients()
  assert (main.stream, extra.stream) == (T.VISION_STREAM_NARROW_ROAD, T.VISION_STREAM_WIDE_ROAD)
  FakeVipc.streams = {T.VISION_STREAM_WIDE_ROAD}
  main, extra = a.camera_clients()
  assert main is extra and main.stream == T.VISION_STREAM_WIDE_ROAD


def test_early_warp_gives_up_when_camerad_does_not_answer(vipc):
  _, a = vipc
  from openpilot.cereal.visionipc import VisionStreamType as T
  FakeVipc.streams, FakeVipc.connects = {T.VISION_STREAM_NARROW_ROAD}, False
  assert a.camera_clients() is None


def test_download_rules_only_in_the_provisioning_run(monkeypatch):
  import sys
  from jetlink.openpilot.models import Models
  calls = []
  monkeypatch.setattr(dl, "install", lambda: calls.append(1) or True)
  jetlink_adapter.adapter()
  assert calls == []
  main = types.ModuleType("__main__")
  main.__spec__ = types.SimpleNamespace(name="jetlink.openpilot.provision")
  monkeypatch.setitem(sys.modules, "__main__", main)
  jetlink_adapter.adapter()
  assert calls == [1]
  assert Models is not None


def test_the_early_warp_is_only_asked_on_a_join():
  # Jetlink asks the adapter for cameras only from ahead.prepare, which only a join (link on) calls
  import inspect
  from jetlink.openpilot import ahead, joining
  assert "camera_clients" in inspect.getsource(ahead.prepare)
  assert "ahead.prepare" in inspect.getsource(joining)


# ---------------------------------------------------------------- Big model line

class St(types.SimpleNamespace):
  pass


def status(**kw):
  base = dict(active_model=None, model=None, default_model="Cinque Terre V3", phase="waiting", shown=True, progress={})
  base.update(kw)
  return St(**base)


@pytest.fixture
def fresh(monkeypatch):
  monkeypatch.setattr(jetlink_ui, "_status", (-1e9, None, None))
  calls = []

  class H:
    def status(self):
      calls.append(time.monotonic())
      return status()
  monkeypatch.setattr(jetlink_adapter, "hooks", lambda: H())
  monkeypatch.setattr(jetlink_ui, "_read_download", lambda: None)
  return calls


def test_one_status_read_a_second(fresh):
  for _ in range(50):
    jetlink_ui.model_value()
    jetlink_ui.snapshot()
  assert len(fresh) == 1


def test_model_value_words(fresh):
  assert jetlink_ui.model_value(status()) == "Cinque Terre V3, waiting"
  assert jetlink_ui.model_value(status(model="Big One", active_model="Big One", phase="active")) == "Big One, active"
  assert jetlink_ui.model_line(status()) == "Big model: Cinque Terre V3, waiting"


def test_model_value_unavailable(monkeypatch):
  monkeypatch.setattr(jetlink_ui, "_status", (time.monotonic(), None, None))
  assert jetlink_ui.model_value() == "none, unavailable"


def test_a_held_download_shows(monkeypatch, fresh):
  monkeypatch.setattr(jetlink_ui, "_read_download", lambda: {"state": dl.WAIT_WIFI, "msg": "waiting for Wi-Fi (cellular downloads are off)"})
  assert jetlink_ui.model_value() == "Cinque Terre V3, waiting for Wi-Fi"
  assert jetlink_ui.download_held().startswith("waiting for Wi-Fi")


def test_warp_switch_defaults_on():
  assert jetlink_ui.warp_on(FakeParams()) is True
  assert jetlink_ui.warp_on(FakeParams(JetlinkEarlyWarp=False)) is False


# ---------------------------------------------------------------- the Developer panel's mode picker

def mode_row(value=None, offroad=True):
  p = FakeParams() if value is None else FakeParams(JetlinkLink=value)
  state = {"off": offroad}
  return p, state, jetlink_ui.ModeRow(p, lambda: state["off"])


def test_mode_labels_are_the_modes_jetlink_knows():
  from jetlink.openpilot.interface import MODES
  modes = (jetlink_ui.MODE_OFF, jetlink_ui.MODE_USB, jetlink_ui.MODE_IPHONE, jetlink_ui.MODE_WIFI)
  assert modes == tuple(MODES.index(m) for m in ("off", "usb", "ios", "wifi"))
  assert [jetlink_ui.mode_label(i) for i in range(4)] == ["Off", "USB computer or Android", "iPhone", "Wi-Fi"]
  assert jetlink_ui.mode_label(7) == "Mode 7"   # a value this build does not know is shown as itself, never as another mode


def test_mode_reads_unset_and_unreadable_as_off():
  assert jetlink_ui.mode_of(FakeParams()) == 0 and jetlink_ui.is_on(FakeParams()) is False
  assert jetlink_ui.mode_of(FakeParams(JetlinkLink="x")) == 0 and jetlink_ui.is_on(FakeParams(JetlinkLink="x")) is False
  assert jetlink_ui.mode_of(object()) == 0
  for v in (1, 2, 3, 7):
    assert jetlink_ui.is_on(FakeParams(JetlinkLink=v)) is True


def test_step_walks_off_usb_iphone_and_stops_at_the_ends():
  p, _, row = mode_row()
  assert row.label == "Off" and row.on is False
  assert row.step(-1) is False and p.get("JetlinkLink") is None   # the end does not write
  assert row.step(1) and p["JetlinkLink"] == 1 and row.label == "USB computer or Android" and row.on
  assert row.step(1) and p["JetlinkLink"] == 2 and row.label == "iPhone"
  assert row.step(1) is False and p["JetlinkLink"] == 2            # no wrap, and never onto Wi-Fi
  assert row.step(-1) and p["JetlinkLink"] == 1
  assert row.step(-1) and p["JetlinkLink"] == 0 and row.on is False


def test_wifi_shows_as_wifi_and_can_be_stepped_off():
  p, _, row = mode_row(3)
  assert row.label == "Wi-Fi" and row.on and row.mode == 3
  assert row.step(1) is False and p["JetlinkLink"] == 3            # nothing above it, nothing written
  assert row.step(-1) and p["JetlinkLink"] == 2 and row.label == "iPhone"
  p, _, row = mode_row(3)
  assert row.cycle() and p["JetlinkLink"] == 0                      # a tap on the comma 4 card leaves it for Off


def test_an_unknown_value_shows_itself_and_steps_down_to_iphone():
  p, _, row = mode_row(7)
  assert row.label == "Mode 7" and row.on
  assert row.step(1) is False and p["JetlinkLink"] == 7
  assert row.step(-1) and p["JetlinkLink"] == 2


def test_cycle_goes_round_off_usb_iphone():
  p, _, row = mode_row()
  seen = []
  for _ in range(4):
    assert row.cycle()
    seen.append(p["JetlinkLink"])
  assert seen == [1, 2, 0, 1]


def test_the_row_writes_only_while_its_gate_is_open():
  p, state, row = mode_row(1, offroad=False)
  assert row.step(1) is False and row.cycle() is False and row.set(0) is False and p["JetlinkLink"] == 1
  state["off"] = True
  assert row.step(1) and p["JetlinkLink"] == 2


def test_a_doubt_about_the_car_is_no_write():
  def boom():
    raise RuntimeError
  p = FakeParams(JetlinkLink=1)
  row = jetlink_ui.ModeRow(p, boom)
  assert row.step(1) is False and row.cycle() is False and p["JetlinkLink"] == 1


def test_turning_the_link_on_or_off_is_refused_while_engaged():
  p = FakeParams(JetlinkLink=0)
  engaged = [True]
  row = jetlink_ui.ModeRow(p, lambda: True, engaged=lambda: engaged[0])
  assert row.step(1) is False and p["JetlinkLink"] == 0 and row.refused == jetlink_ui.ENGAGED_REFUSAL
  p["JetlinkLink"] = 1
  assert row.step(-1) is False and p["JetlinkLink"] == 1 and row.refused == jetlink_ui.ENGAGED_REFUSAL
  assert row.cycle() and p["JetlinkLink"] == 2 and row.refused == ""     # USB computer or Android to iPhone: held by Jetlink until the car is off
  assert row.cycle() is False and p["JetlinkLink"] == 2                  # iPhone to Off would drop the link
  p["JetlinkLink"] = 3
  assert row.step(1) is False                                            # nothing above Wi-Fi
  assert row.set(1) is False and row.refused == jetlink_ui.ENGAGED_REFUSAL   # Wi-Fi does not hold the port, USB does
  engaged[0] = False
  assert row.set(1) and p["JetlinkLink"] == 1 and row.refused == ""
  assert row.step(-1) and p["JetlinkLink"] == 0                          # not engaged: Off is fine


def test_a_doubt_about_engagement_counts_as_engaged():
  def boom():
    raise RuntimeError
  p = FakeParams(JetlinkLink=1)
  row = jetlink_ui.ModeRow(p, lambda: True, engaged=boom)
  assert row.step(-1) is False and p["JetlinkLink"] == 1
  assert row.step(1) and p["JetlinkLink"] == 2


def test_on_change_runs_after_a_write_only():
  seen = []
  p = FakeParams(JetlinkLink=1)
  row = jetlink_ui.ModeRow(p, lambda: True, engaged=lambda: False, on_change=lambda old, new: seen.append((old, new)))
  assert row.step(1) and seen == [(1, 2)]
  assert row.step(1) is False and seen == [(1, 2)]
  boom = jetlink_ui.ModeRow(p, lambda: True, on_change=lambda old, new: 1 / 0)
  assert boom.step(-1) and p["JetlinkLink"] == 1      # a failing prompt never undoes the write


def test_the_note_under_the_row_is_only_there_with_the_car_on():
  assert jetlink_ui.onroad_note(False) is None
  note = jetlink_ui.onroad_note(True)
  assert note.short == jetlink_ui.ONROAD_SHORT and "restarts" in note.detail
  p = FakeParams(JetlinkLink=0)
  row = jetlink_ui.ModeRow(p, lambda: True, engaged=lambda: True)
  row.step(1)
  refused = jetlink_ui.onroad_note(True, row)
  assert refused.short == jetlink_ui.ENGAGED_REFUSAL and "engaged" in refused.detail and jetlink_ui.ONROAD_DETAIL in refused.detail
  row.refresh()
  assert jetlink_ui.onroad_note(True, row).short == jetlink_ui.ONROAD_SHORT


def test_the_new_words_draw_with_the_font_atlas_and_have_no_tags():
  for text in (jetlink_ui.ENGAGED_REFUSAL, jetlink_ui.ONROAD_SHORT, jetlink_ui.ONROAD_DETAIL, jetlink_ui.ENGAGED_DETAIL, jetlink_ui.HELP,
               jetlink_ui.WARP_HELP, picker.PICK_DESC):
    assert text.isascii() and "<" not in text and ">" not in text, text


def test_the_row_cannot_be_told_to_write_wifi_or_junk():
  p, _, row = mode_row(1)
  assert row.set(3) is False and row.set(9) is False and row.set(-1) is False and p["JetlinkLink"] == 1


def test_the_row_rereads_before_a_step():
  p, _, row = mode_row(1)
  p["JetlinkLink"] = 2   # changed over SSH while the panel was open
  assert row.step(-1) and p["JetlinkLink"] == 1
  p["JetlinkLink"] = 0
  assert row.refresh() == 0 and row.on is False


def test_the_help_names_every_mode_and_the_android_phone():
  for word in ("USB computer or Android", "iPhone", "Jetson", "Android phone", "ADB"):
    assert word in jetlink_ui.HELP
  assert jetlink_ui.description(FakeParams()) == jetlink_ui.HELP


# ---------------------------------------------------------------- Jetlink Model page

def snap(pick=picker.DEFAULT_ID, offroad=True):
  e = (picker.Entry("", "Default (A)"), picker.Entry("a", "A", "1" * 64, 10), picker.Entry("b", "B", "2" * 64, 20))
  return picker.Snapshot(e, pick, offroad, 1.0)


def test_step_targets():
  assert picker.step_target(snap(), -1) is None
  assert picker.step_target(snap(), 1).id == "a"
  assert picker.step_target(snap("b"), 1) is None
  assert picker.step_target(snap("b"), -1).id == "a"
  assert picker.step_target(snap("gone"), 1).id == "a"    # an unlisted pick steps from Default


def test_read_pick():
  assert picker.read_pick({"ref": "a", "displayName": "A"}) == "a"
  assert picker.read_pick(json.dumps({"ref": "b"})) == "b"
  assert picker.read_pick(None) == picker.DEFAULT_ID and picker.read_pick("x{") == picker.DEFAULT_ID


def test_select_writes_only_offroad(tmp_path):
  p = FakeParams()
  on = [False]
  c = picker.PickerController(p, lambda: on[0], index_path=tmp_path / "index.json")
  assert c.select(picker.Entry("a", "A", "1" * 64)) is False and picker.PARAM not in p
  on[0] = True
  assert c.select(picker.Entry("a", "A", "1" * 64))
  assert p[picker.PARAM] == {"displayName": "A", "ref": "a", "sha256": "1" * 64}
  assert c.select(picker.Entry("", "Default"))
  assert picker.PARAM not in p


def test_select_with_the_car_on_is_saved_and_asks_for_the_restart_prompt(tmp_path):
  """The page's gate is onroad_policy.editor(jetlink_model): open with the car on, and a saved pick shows the reboot prompt once."""
  from openpilot.selfdrive.ui.bogpilot import onroad_policy as op
  shown = []
  op.set_state(op.DriveState(started=lambda: True, parked=lambda: False, engaged=lambda: True))   # driving and engaged
  op.set_prompt_ui(shown.append)
  op.new_visit()
  try:
    p = FakeParams()
    c = picker.PickerController(p, op.editor(picker.PAGE_KEY), index_path=tmp_path / "index.json",
                                on_change=lambda: op.changed(picker.PAGE_KEY))
    assert c.select(picker.Entry("a", "A", "1" * 64))
    assert p[picker.PARAM]["ref"] == "a" and shown == [picker.PAGE_KEY]
    assert c.select(picker.Entry("b", "B", "2" * 64)) and shown == [picker.PAGE_KEY]   # once per visit
    op.set_state(op.DriveState(started=lambda: False))
    op.new_visit()
    assert c.select(picker.Entry("", "Default")) and shown == [picker.PAGE_KEY]        # car off: no prompt
  finally:
    op.set_state(None)
    op.set_prompt_ui(None)
    op.new_visit()


def test_a_failed_select_does_not_prompt(tmp_path):
  called = []
  c = picker.PickerController(FakeParams(), lambda: False, index_path=tmp_path / "index.json", on_change=lambda: called.append(1))
  assert c.select(picker.Entry("a", "A")) is False and called == []


def test_offroad_doubt_is_no_write(tmp_path):
  def boom():
    raise RuntimeError
  p = FakeParams()
  c = picker.PickerController(p, boom, index_path=tmp_path / "index.json")
  assert c.select(picker.Entry("a", "A")) is False and not p


def test_no_index_lists_default_only(tmp_path):
  c = picker.PickerController(FakeParams(), lambda: True, index_path=tmp_path / "index.json")
  s = c.snapshot()
  assert [e.id for e in s.entries] == [picker.DEFAULT_ID] and s.listed_at is None
  assert "Refresh" in picker.list_text(s, "")


def test_refresh_is_only_the_tap(tmp_path):
  calls = []
  c = picker.PickerController(FakeParams(), lambda: True, index_path=tmp_path / "index.json",
                              catalog=lambda sel: calls.append(sel) or {"bundles": [{}, {}]})
  c.snapshot()
  assert calls == []
  assert c.refresh_list() and calls == [picker.CATALOG_SELECTOR] and c.list_note == "2 models"
  bad = picker.PickerController(FakeParams(), lambda: True, index_path=tmp_path / "i.json",
                                catalog=lambda sel: (_ for _ in ()).throw(OSError("offline")))
  assert bad.refresh_list() is False and "could not" in bad.list_note and not bad.busy


def test_cancel_and_resume(tmp_path):
  p = FakeParams()
  c = picker.PickerController(p, lambda: True, index_path=tmp_path / "index.json")
  c.set_paused(True)
  assert c.paused() and p[dl.PAUSED_KEY] is True
  c.set_paused(False)
  assert not c.paused()


def test_short_names_and_states():
  assert picker.short("Fairy tale model (November 18, 2026)") == "Fairy tale model"
  assert picker.short("No date") == "No date"
  assert picker.shown_name(snap()) == "Default" and picker.shown_name(snap("b")) == "B"
  assert picker.download_state(None) == "not needed"
  assert picker.download_state({"state": dl.WAIT_WIFI, "msg": "long words"}) == dl.WAIT_WIFI
  assert picker.download_state({"state": dl.DOWNLOADING, "msg": "downloading 1 of 9 MB"}) == "downloading 1 of 9 MB"


def test_download_text():
  assert picker.download_text(None) == "not needed"
  assert picker.download_text({"state": "downloading", "msg": "downloading 5 of 900 MB", "name": "A"}) == "A: downloading 5 of 900 MB"


def test_the_page_is_in_the_menu_and_hidden_with_the_link_off(monkeypatch):
  from openpilot.selfdrive.ui.layouts.settings import bogpilot
  from openpilot.selfdrive.ui.bogpilot import onroad_policy
  pills = {p.key: p for s in bogpilot.menu_sections() for p in s.pills}
  pill = pills[picker.PAGE_KEY]
  monkeypatch.setattr(jetlink_adapter, "link_on_cached", lambda: False)
  assert pill.visible() is False
  monkeypatch.setattr(jetlink_adapter, "link_on_cached", lambda: True)
  assert pill.visible() is True
  assert onroad_policy.PAGE_CLASS[picker.PAGE_KEY] == onroad_policy.REBOOT
