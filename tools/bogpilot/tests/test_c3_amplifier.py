"""comma 3 branch: the speaker amplifier gets the stock comma 3 configuration on the tici and nothing anywhere else.

Host-only: the I2C bus is replaced by a recorder, so no register is touched."""
import hashlib
import importlib.util
from pathlib import Path

import pytest

AMP_PY = Path(__file__).resolve().parents[3] / "openpilot/common/hardware/comma/amplifier.py"

# sha256 of repr([tuple(c) for c in table]); equal to comma release-tici 0.10.0 system/hardware/tici/amplifier.py
# BASE_CONFIG and CONFIGS["tici"].
BASE_SHA = "f1890e4ed786436f7d6ea901dafb8fe7b25fdb1b7f43e4764be1b8407282275d"
TICI_SHA = "71209b63ba32606da5155102f518312571e365e7cb5e16590e6d0221209c8cc7"


def _load():
  spec = importlib.util.spec_from_file_location("amplifier_c3_under_test", AMP_PY)
  mod = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(mod)
  return mod


class RecordingBus:
  opened = 0
  writes: list = []

  def __init__(self, bus):
    RecordingBus.opened += 1
    self.regs = {}

  def __enter__(self):
    return self

  def __exit__(self, *a):
    return False

  def read_byte_data(self, addr, reg, force=False):
    return self.regs.get(reg, 0)

  def write_byte_data(self, addr, reg, val, force=False):
    self.regs[reg] = val
    RecordingBus.writes.append((addr, reg, val))


@pytest.fixture
def amp(monkeypatch):
  mod = _load()
  RecordingBus.opened = 0
  RecordingBus.writes = []
  monkeypatch.setattr(mod, "SMBus", RecordingBus)
  return mod


def _sha(table):
  return hashlib.sha256(repr([tuple(c) for c in table]).encode()).hexdigest()


def test_tables_are_stock_comma3():
  mod = _load()
  assert set(mod.CONFIGS) == {"tici"}
  assert _sha(mod.BASE_CONFIG) == BASE_SHA
  assert _sha(mod.CONFIGS["tici"]) == TICI_SHA


def test_tici_writes_base_then_tici_between_shutdown_on_and_off(amp):
  assert amp.Amplifier().initialize_configuration("tici") is True
  regs = [r for _, r, _ in RecordingBus.writes]
  assert len(regs) == 1 + len(amp.BASE_CONFIG) + len(amp.CONFIGS["tici"]) + 1
  assert regs[0] == 0x51 and regs[-1] == 0x51
  assert RecordingBus.writes[0][2] & 0x80 == 0     # global shutdown asserted first
  assert RecordingBus.writes[-1][2] & 0x80 == 0x80  # and released last
  # the comma 3 speaker is on the right channel only: the left speaker routing and volume are never written
  assert 0x2B not in regs and 0x3D not in regs
  assert all(a == 0x10 for a, _, _ in RecordingBus.writes)


@pytest.mark.parametrize("model", ["tizi", "mici", "", "comma tici", "TICI", "unknown"])
def test_any_other_model_is_refused_without_touching_i2c(amp, model):
  assert amp.Amplifier().initialize_configuration(model) is False
  assert RecordingBus.opened == 0 and RecordingBus.writes == []


def test_default_model_comes_from_the_device_tree(amp, monkeypatch):
  monkeypatch.setattr(amp, "read_model", lambda: "tici")
  assert amp.Amplifier().initialize_configuration() is True
  monkeypatch.setattr(amp, "read_model", lambda: "tizi")
  RecordingBus.writes = []
  assert amp.Amplifier().initialize_configuration() is False
  assert RecordingBus.writes == []


def test_read_model_parses_and_fails_closed(amp, monkeypatch, tmp_path):
  model = tmp_path / "model"
  model.write_bytes(b"comma tici\x00")
  real_open = open
  monkeypatch.setattr("builtins.open", lambda p, *a, **k: real_open(model if p == "/sys/firmware/devicetree/base/model" else p, *a, **k))
  assert amp.read_model() == "tici"
  model.unlink()
  assert amp.read_model() == ""


def test_shutdown_toggle_unchanged(amp):
  assert amp.Amplifier().set_global_shutdown(True) is True
  assert [r for _, r, _ in RecordingBus.writes] == [0x51]
