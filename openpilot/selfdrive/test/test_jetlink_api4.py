"""Jetlink 0.11.0 over BogPilot: the API 4 adapter, the Behavior Conditioning Model's extra input, and BogPilot's download
rules in Jetlink's new fetch run. Pure Python: fake params, fake Models, no network, no cameras."""
import sys
import types

import pytest

from openpilot import jetlink_adapter, jetlink_download as dl

pytest.importorskip("jetlink.openpilot.models")
pytest.importorskip("numpy")
GB = 1024 ** 3


class FakeParams(dict):
  def get(self, key, block=False):
    return dict.get(self, key)

  def put(self, key, value, block=False):
    self[key] = value



@pytest.fixture(autouse=True)
def provisioning_mode():
  dl.install(fetch_run=False)
  yield
  dl.install(fetch_run=False)


# -- API 4 -------------------------------------------------------------------------

def test_vendored_jetlink_is_0_11_0_and_api_4():
  import jetlink
  from jetlink.openpilot import API
  from jetlink.openpilot.hooks import COMPATIBLE
  assert jetlink.__version__ == "0.11.0"
  assert API == 4 and jetlink_adapter.API == 4 and jetlink_adapter.API in COMPATIBLE


def test_hooks_accept_the_adapter_and_refuse_another_api():
  from jetlink.openpilot.hooks import Hooks
  Hooks(jetlink_adapter.API, jetlink_adapter.adapter, link_on=lambda: False)
  with pytest.raises(ValueError):
    Hooks(99, jetlink_adapter.adapter, link_on=lambda: False)


def test_adapter_keys_keep_bogpilot_names_and_no_fetch_record():
  from jetlink.openpilot.stock import Stock
  keys = jetlink_adapter._adapter_class().KEYS
  assert keys.big_model == "JetlinkBigModel"
  assert keys.fetch is None and Stock.KEYS.fetch == "JetlinkFetch"
  for name in ("link", "offroad", "progress", "spec", "charge_phone"):
    assert getattr(keys, name) == getattr(Stock.KEYS, name)


def test_status_has_the_0_11_fields_with_defaults():
  from jetlink.openpilot.status import PROGRESS_CODES, Status
  assert "model_unsupported" in PROGRESS_CODES
  fields = Status._field_defaults
  assert fields["fetch"] is None and fields["downloaded"] is False and fields["standin_ref"] is None


# -- Behavior Conditioning Model ----------------------------------------------------

def queued_spec(extra=None, staged=True, cond_shape=(1, 1)):
  from jetlink.spec import ModelSpec
  shapes = {"img": (1, 12, 128, 256), "big_img": (1, 12, 128, 256), "features_buffer": (1, 25, 512), "desire_pulse": (1, 25, 8),
            "traffic_convention": (1, 2), "action_t": (1, 1)}
  if extra:
    shapes[extra] = cond_shape
  return ModelSpec(sha256="a" * 64, nbytes=1, frame_skip=4, input_shapes=shapes, output_shapes={"outputs": (1, 10)},
                   output_slices={}, checkpoint=None, extra_inputs=((extra,) if extra and staged else ()) if staged else None)


def test_behavior_cond_is_an_extra_input_sent_after_the_three():
  spec = queued_spec("behavior_cond")
  assert spec.extra_input_names == ("behavior_cond",)
  assert list(spec.packed_shapes)[-1] == "behavior_cond" and spec.packed_shapes["behavior_cond"] == (1,)
  assert spec.unstaged_inputs == () and spec.oversized_inputs == ()
  from jetlink.spec import ModelSpec
  assert ModelSpec.from_dict(spec.to_dict()).extra_inputs == ("behavior_cond",)


def test_a_model_without_extra_inputs_is_unchanged():
  spec = queued_spec()
  assert spec.extra_input_names == () and "behavior_cond" not in spec.packed_shapes


def fake_parts(values):
  return types.SimpleNamespace(models=types.SimpleNamespace(input_values=lambda ref, sha: dict(values)))


def test_extra_input_values_come_from_the_model_index():
  from jetlink.openpilot.link import extra_input_values
  assert extra_input_values(fake_parts({"behavior_cond": 1.0}), queued_spec("behavior_cond"), "ref") == {"behavior_cond": 1.0}
  assert extra_input_values(fake_parts({}), queued_spec(), "ref") == {}


@pytest.mark.parametrize("spec_kw,values", [({"extra": "behavior_cond"}, {}),                                  # no value known
                                            ({"extra": "behavior_cond", "staged": False}, {"behavior_cond": 1.0}),  # old server
                                            ({"extra": "behavior_cond", "cond_shape": (1, 100)}, {"behavior_cond": 1.0})])  # too big
def test_a_model_jetlink_cannot_feed_is_refused(spec_kw, values):
  from jetlink.openpilot.link import ModelUnsupported, extra_input_values
  with pytest.raises(ModelUnsupported) as e:
    extra_input_values(fake_parts(values), queued_spec(**spec_kw), "ref")
  assert e.value.code == "model_unsupported"


def test_bogpilot_modeld_needs_no_behavior_cond_plumbing():
  # BogPilot's modeld never sets behavior_cond; Jetlink fills it from the index value and keeps it until modeld gives one
  import inspect
  from jetlink.openpilot import model_state
  src = inspect.getsource(model_state.JetlinkModelState)
  assert "spec.input_values[name]" in src and "if name in inputs" in src


# -- download rules in the fetch run ------------------------------------------------

class FakeModels:
  def __init__(self, op, dest, size=4 << 20):
    self.op, self._dest, self._size, self.calls = op, dest, size, []

  def selected_model(self):
    return {"name": "Big One", "ref": "abc", "oid": "0" * 64, "size": self._size}

  def has_file(self, model):
    return False

  def model_path(self, model):
    return self._dest

  def fetch_shipped_model(self, progress=None, should_stop=None, retrying=None, *, transfer=None, block=None, delays=None):
    from jetlink.openpilot.fetch import stop_error
    self.calls.append({"transfer": transfer, "block": block, "delays": delays})
    for i in range(1, 5):
      why = "stopped" if should_stop is not None and should_stop() else (block() if block is not None else None)
      if why is not None:
        raise stop_error(why)
      if transfer is not None:
        transfer("downloading", i, 4, 1.0)
      if progress is not None:
        progress(i / 4)
    return self._dest


def fake(tmp_path, params):
  op = types.SimpleNamespace(get=params.get, put=params.put)
  m = FakeModels(op, tmp_path / "m.onnx")
  m.fetch = dl.guard(FakeModels.fetch_shipped_model).__get__(m)
  return m


def test_guard_passes_the_0_11_arguments_through(tmp_path):
  p = FakeParams({"IsOffroad": True})
  m = fake(tmp_path, p)
  seen, delays = [], iter(())
  assert m.fetch(transfer=lambda *a: seen.append(a), block=lambda: None, delays=delays) == tmp_path / "m.onnx"
  assert len(seen) == 4 and m.calls[0]["delays"] is delays and p[dl.STATE_KEY]["state"] == dl.DONE


def test_provisioning_run_cancel_is_a_plain_download_held(tmp_path):
  from jetlink.openpilot.fetch import NotAllowed
  m = fake(tmp_path, FakeParams({dl.PAUSED_KEY: True}))
  with pytest.raises(dl.DownloadHeld) as e:
    m.fetch(block=lambda: None)
  assert not isinstance(e.value, NotAllowed) and m.calls == []


@pytest.mark.parametrize("run", [False, True])
def test_no_extra_rules_while_driving_or_on_cellular(tmp_path, run):
  # Jetlink's own behavior: a download runs with the car on and on a metered connection, in both runs
  dl.install(fetch_run=run)
  p = FakeParams({"IsOffroad": False, "NetworkMetered": True})
  m = fake(tmp_path, p)
  assert m.fetch(block=lambda: None, delays=iter(())) == tmp_path / "m.onnx" and len(m.calls) == 1
  assert p[dl.STATE_KEY]["state"] == dl.DONE


def test_fetch_run_cancel_mid_download_is_a_stop(tmp_path, monkeypatch):
  from jetlink.openpilot.fetch import Stopped
  monkeypatch.setattr(dl, "CHECK_EVERY_S", 0.0)
  dl.install(fetch_run=True)
  p = FakeParams({})
  m = fake(tmp_path, p)
  with pytest.raises(Stopped):
    m.fetch(block=lambda: None, transfer=lambda s, g, t, sp: p.update({dl.PAUSED_KEY: True}) if g >= 1 else None)
  assert p[dl.STATE_KEY]["state"] == dl.PAUSED


def test_fetch_run_waits_for_resume(tmp_path, monkeypatch):
  monkeypatch.setattr(dl, "CHECK_EVERY_S", 0.0)
  dl.install(fetch_run=True)
  p = FakeParams({dl.PAUSED_KEY: True})
  m = fake(tmp_path, p)
  ticks = []

  def block():
    ticks.append(1)
    if len(ticks) == 3:
      p[dl.PAUSED_KEY] = False   # Resume
    return None
  assert m.fetch(block=block, delays=iter(())) == tmp_path / "m.onnx" and len(ticks) >= 3 and len(m.calls) == 1


def test_fetch_run_waiting_for_resume_obeys_jetlinks_stop(tmp_path, monkeypatch):
  from jetlink.openpilot.fetch import Stopped
  monkeypatch.setattr(dl, "CHECK_EVERY_S", 0.0)
  dl.install(fetch_run=True)
  m = fake(tmp_path, FakeParams({dl.PAUSED_KEY: True}))
  with pytest.raises(Stopped):
    m.fetch(block=lambda: "stopped")
  assert m.calls == []


def test_fetch_run_keeps_jetlinks_own_offline_block(tmp_path):
  from jetlink.openpilot.fetch import NotAllowed
  dl.install(fetch_run=True)
  m = fake(tmp_path, FakeParams({}))
  with pytest.raises(NotAllowed) as e:
    m.fetch(block=lambda: "offline")
  assert e.value.reason == "offline"


@pytest.mark.parametrize("main_name,expect", [("jetlink.openpilot.provision", [False]), ("jetlink.openpilot.fetch", [True]),
                                              ("openpilot.selfdrive.modeld.modeld", [])])
def test_adapter_installs_the_rules_in_both_download_runs(monkeypatch, main_name, expect):
  calls = []
  monkeypatch.setattr(dl, "install", lambda fetch_run=False: calls.append(fetch_run) or True)
  main = types.ModuleType("__main__")
  main.__spec__ = types.SimpleNamespace(name=main_name)
  monkeypatch.setitem(sys.modules, "__main__", main)
  jetlink_adapter.adapter()
  assert calls == expect
