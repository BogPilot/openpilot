"""Jetlink offline without the model index: the index_missing progress, the offroad notice, the one-time onroad banner,
the fallback to the model the host has loaded, and the small-model reset of both swapped state buffers.

Pure Python: fakes only, no network, no USB, no GPU. Every notice is checked to stay silent with Jetlink off."""
import types

import pytest

from openpilot import jetlink_offline as off

jetlink_link = pytest.importorskip("jetlink.openpilot.link")
from jetlink.registry.index import NetworkError, RegistryError

SHA_LOADED = "a" * 64
SHA_OTHER = "b" * 64


class Clock:
  def __init__(self):
    self.t = 100.0

  def __call__(self):
    return self.t


# ---------------------------------------------------------------- offroad notice and onroad banner

def test_jetlink_off_gives_no_offroad_notice_and_no_banner(tmp_path, monkeypatch):
  missing = str(tmp_path / "index.json")   # never created
  assert off.index_notice(False, missing) is None
  reads = []
  banner = off.IndexMissingBanner(missing, link=lambda: False, host=lambda: reads.append("host") or True,
                                  offline=lambda: reads.append("net") or True)
  for started in (False, True, True, True):
    assert banner.update(started) is False
  assert reads == []   # with the link off nothing else is looked at

  class AM:
    def add_many(self, frame, alerts):
      raise AssertionError("no banner with Jetlink off")
  off.dispatch_banner(banner, AM(), 1, True)


def test_missing_index_sets_offroad_notice_until_fetched(tmp_path):
  path = tmp_path / "index.json"
  assert off.index_notice(True, str(path)) == off.OFFROAD
  path.write_text("{}")
  assert off.index_notice(True, str(path)) is None


def test_missing_index_shows_one_onroad_banner_per_drive(tmp_path):
  path = tmp_path / "index.json"
  clock = Clock()
  state = {"host": False, "offline": True}
  banner = off.IndexMissingBanner(str(path), link=lambda: True, host=lambda: state["host"],
                                  offline=lambda: state["offline"], clock=clock)
  assert banner.update(False) is False
  assert banner.update(True) is False          # no host on USB yet
  state["host"] = True
  clock.t += off.CHECK_PERIOD_S
  assert banner.update(True) is True           # connected over USB, index missing, offline
  clock.t += off.BANNER_SECONDS - 0.5
  assert banner.update(True) is True
  clock.t += 1.0
  assert banner.update(True) is False          # gone after its few seconds
  clock.t += 60.0
  assert banner.update(True) is False          # and not again this drive
  banner.update(False)                         # parked
  assert banner.update(True) is True           # next drive: once more


def test_banner_not_shown_online_or_with_index(tmp_path):
  path = tmp_path / "index.json"
  clock = Clock()
  banner = off.IndexMissingBanner(str(path), link=lambda: True, host=lambda: True, offline=lambda: False, clock=clock)
  assert banner.update(True) is False          # internet: the list can be fetched
  path.write_text("{}")
  banner = off.IndexMissingBanner(str(path), link=lambda: True, host=lambda: True, offline=lambda: True, clock=clock)
  assert banner.update(True) is False          # index there


def test_banner_alert_is_silent_and_small():
  try:
    from openpilot.selfdrive.selfdrived import events
  except ImportError:
    # no built msgq on this host: the same Alert shape, without cereal
    def Alert(*args):
      a = types.SimpleNamespace(alert_text_1=args[0], alert_text_2=args[1], audible_alert=args[6])
      return a
    events = types.SimpleNamespace(Alert=Alert, AlertStatus=types.SimpleNamespace(normal=0), AlertSize=types.SimpleNamespace(mid=2),
                                   Priority=types.SimpleNamespace(LOW=1), VisualAlert=types.SimpleNamespace(none=0),
                                   AudibleAlert=types.SimpleNamespace(none=0), ET=types.SimpleNamespace(PERMANENT="permanent"))
  a = off.banner_alert(events)
  assert a.alert_text_1 == off.TEXT and a.alert_text_2 == off.DETAIL
  assert a.audible_alert == events.AudibleAlert.none


def test_settings_status_words_index_missing():
  ui = pytest.importorskip("openpilot.selfdrive.ui.jetlink_ui")
  st = types.SimpleNamespace(shown=True, phase="connecting", progress={"stage": "connect", "code": "index_missing",
                                                                        "msg": off.STATUS})
  saved = ui._status
  try:
    import time
    ui._status = (time.monotonic(), st, None)
    params = types.SimpleNamespace(get=lambda key: 1)
    assert ui.status_line(params) == "Connect to Wi-Fi once to fetch model list"
    params_off = types.SimpleNamespace(get=lambda key: 0)
    assert ui.status_line(params_off) == ""
  finally:
    ui._status = saved


# ---------------------------------------------------------------- open_link fallback

class Progress:
  def __init__(self):
    self.reports = []

  def report(self, stage, frac, msg="", drops=0, code=None, args=None):
    self.reports.append((msg, code))

  def report_with_eta(self, *a, **k):
    pass


def make_parts(tmp_path, identity_error):
  index = tmp_path / "index.json"

  def resolve(ref, sha):
    raise identity_error
  models = types.SimpleNamespace(
    selected_model=lambda: {"name": "Big", "ref": "big-ref", "oid": None, "size": None},
    hello_pick=lambda: None,
    heard=lambda hello, sent: hello,
    adopt=lambda: None,
    resolve=resolve,
    index_path=lambda: index,
    shipped_model_path=lambda: None,
    name_for=lambda sha: sha[:8],
    size_for=lambda sha: None,
    model_dir=lambda: tmp_path,
    input_values=lambda ref, sha: {},
  )
  spec = types.SimpleNamespace(ready_spec=lambda: None, load=lambda: None, store=lambda s: None, clear_ready=lambda *a: None)
  log = types.SimpleNamespace(warning=lambda *a, **k: None, error=lambda *a, **k: None, exception=lambda *a, **k: None)
  return types.SimpleNamespace(models=models, spec=spec, progress=Progress(), log=log), index


def run_open_link(monkeypatch, parts, hello):
  client = types.SimpleNamespace(hello=lambda timeout, pick: hello, close=lambda: None)
  link = types.SimpleNamespace(note_server=lambda h: None, close=lambda: None)
  asked = []
  monkeypatch.setattr(jetlink_link, "connect_patiently", lambda link: client)

  def ensure(parts, client, sha256, nbytes, path, **kw):
    asked.append((sha256, nbytes, kw.get("fetch")))
    return types.SimpleNamespace(input_values={})
  monkeypatch.setattr(jetlink_link, "ensure", ensure)
  monkeypatch.setattr(jetlink_link, "extra_input_values", lambda *a: {})
  result = jetlink_link.open_link(parts, link)
  return result, asked


def set_route(monkeypatch, kind):
  from jetlink.comma import network
  monkeypatch.setattr(network, "route_kind", lambda *a: kind)


def test_open_link_falls_back_to_loaded_model_offline(tmp_path, monkeypatch):
  parts, index = make_parts(tmp_path, NetworkError("could not fetch the index"))
  set_route(monkeypatch, "none")
  hello = {"loaded": SHA_LOADED, "cached_models": [SHA_LOADED, SHA_OTHER]}
  (client, spec), asked = run_open_link(monkeypatch, parts, hello)
  assert asked == [(SHA_LOADED, 0, False)]    # the host's loaded model, asked by its sha, no download asked
  assert all(code != "waiting_for_host" for _, code in parts.progress.reports)
  assert (off.STATUS, "index_missing") in parts.progress.reports


def test_open_link_uses_cached_model_when_nothing_loaded(tmp_path, monkeypatch):
  parts, index = make_parts(tmp_path, NetworkError("could not fetch the index"))
  set_route(monkeypatch, "none")
  (_, _), asked = run_open_link(monkeypatch, parts, {"loaded": None, "cached_models": [SHA_OTHER]})
  assert asked[0][0] == SHA_OTHER


def test_open_link_offline_without_host_model_reports_index_missing(tmp_path, monkeypatch):
  parts, index = make_parts(tmp_path, NetworkError("could not fetch the index"))
  set_route(monkeypatch, "none")
  with pytest.raises(jetlink_link.IndexMissing) as e:
    run_open_link(monkeypatch, parts, {"loaded": None, "cached_models": []})
  assert e.value.code == "index_missing" and e.value.waiting == off.STATUS
  assert (off.STATUS, "index_missing") in parts.progress.reports


def test_open_link_online_registry_error_is_unchanged(tmp_path, monkeypatch):
  parts, index = make_parts(tmp_path, RegistryError("the model index does not know big-ref"))
  index.write_text("{}")
  set_route(monkeypatch, "wifi")
  with pytest.raises(RegistryError):
    run_open_link(monkeypatch, parts, {"loaded": SHA_LOADED})


# ---------------------------------------------------------------- small-model reset of swapped state buffers

class FakeTensor:
  """A state buffer: assign(0) marks it zeroed when realized."""
  def __init__(self, name):
    self.name, self.value, self.pending = name, None, None

  def assign(self, v):
    self.pending = v
    return self


def fake_tinygrad(monkeypatch):
  import sys
  mod = types.ModuleType("tinygrad")

  class Tensor:
    @staticmethod
    def realize(*ts):
      for t in ts:
        t.value, t.pending = t.pending, None

  def TinyJit(fn):
    return fn
  mod.Tensor, mod.TinyJit = Tensor, TinyJit
  monkeypatch.setitem(sys.modules, "tinygrad", mod)


def swapping_state():
  """openpilot 1.0's layout: input and next-state output are separate buffers, swapped every frame."""
  import numpy as np
  a, b = FakeTensor("hidden_in"), FakeTensor("hidden_out")
  state = types.SimpleNamespace(state_pairs={"hidden_state": "next_hidden_state"},
                                input_queues={"hidden_state": a}, outputs={"next_hidden_state": b},
                                packed_input=np.ones(4, dtype=np.float32))

  def frame():
    for t in (state.input_queues["hidden_state"], state.outputs["next_hidden_state"]):
      t.value = 1.0
    state.input_queues["hidden_state"], state.outputs["next_hidden_state"] = \
      state.outputs["next_hidden_state"], state.input_queues["hidden_state"]
  return state, frame


def test_reset_zeroes_both_swapped_state_buffers(monkeypatch):
  pytest.importorskip("numpy")
  warp = pytest.importorskip("jetlink.openpilot.warp")
  fake_tinygrad(monkeypatch)
  for frames in (2, 3):
    state, frame = swapping_state()
    reset = warp.reset_for_stock(state)
    for _ in range(frames):
      frame()
    reset()
    bufs = [state.input_queues["hidden_state"], state.outputs["next_hidden_state"]]
    assert [t.value for t in bufs] == [0, 0], f"after {frames} frames"
    assert not state.packed_input.any()


def test_reset_aliased_state_buffer_once(monkeypatch):
  """0.11.2's layout: the next-state output is a view of the input buffer."""
  np = pytest.importorskip("numpy")
  warp = pytest.importorskip("jetlink.openpilot.warp")
  fake_tinygrad(monkeypatch)
  a = FakeTensor("hidden")
  a.value = 1.0
  state = types.SimpleNamespace(state_pairs={"hidden_state": "next_hidden_state"}, input_queues={"hidden_state": a},
                                outputs={"next_hidden_state": a}, packed_input=np.ones(2, dtype=np.float32))
  warp.reset_for_stock(state)()
  assert a.value == 0
