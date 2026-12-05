"""Python side of the comma 3 identity gate: manager.main() refuses first, and HardwareComma.set_ir_power()
treats a comma 3 as having no IR LEDs. The real files are loaded with every other import stubbed, since the
device stack does not import on a host."""
import __future__
import ast
import importlib.util
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[3]
MANAGER_PY = ROOT / "openpilot/system/manager/manager.py"
HARDWARE_PY = ROOT / "openpilot/common/hardware/comma/hardware.py"
DEVICE_ID_PY = ROOT / "openpilot/common/hardware/comma/device_id.py"
DEVICE_ID_MOD = "openpilot.common.hardware.comma.device_id"


def _load_device_id():
  spec = importlib.util.spec_from_file_location(DEVICE_ID_MOD, DEVICE_ID_PY)
  mod = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(mod)
  return mod


def _imported_modules(path):
  names = set()
  for node in ast.walk(ast.parse(path.read_text())):
    if isinstance(node, ast.ImportFrom) and node.module:
      names.add(node.module)
    elif isinstance(node, ast.Import):
      names.update(a.name for a in node.names)
  return names


def _load_with_stubs(path, name, monkeypatch, device_id_override=None, extra=None):
  """Execute path with every import it makes replaced by a MagicMock (except the real device_id)."""
  stubs = {}
  for mod_name in _imported_modules(path):
    if mod_name.split(".")[0] in ("openpilot", "opendbc", "panda"):
      stubs[mod_name] = mock.MagicMock(name=mod_name)
  stubs[DEVICE_ID_MOD] = device_id_override or _load_device_id()
  stubs.update(extra or {})
  for k, v in stubs.items():
    monkeypatch.setitem(sys.modules, k, v)
  # `from a.b import c` reads attribute c off a.b, so the parent stubs must hand out the same objects
  spec = importlib.util.spec_from_file_location(name, path)
  mod = importlib.util.module_from_spec(spec)
  # postponed annotations: the device code uses `X | None`, which a 3.9 host interpreter cannot evaluate
  code = compile(path.read_text(), str(path), "exec", flags=__future__.annotations.compiler_flag, dont_inherit=True)
  exec(code, mod.__dict__)
  return mod, stubs


def _gated_device_id(model_path, log_dir):
  """The real device_id module, pointed at a fake model file and log dir."""
  real = _load_device_id()
  gated = mock.MagicMock(wraps=real)
  gated.require_supported = lambda: real.require_supported(str(model_path), str(log_dir))
  return gated, real


def test_main_calls_the_gate_before_anything_else():
  tree = ast.parse(MANAGER_PY.read_text())
  main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
  first = main.body[0]
  assert isinstance(first, ast.Expr) and isinstance(first.value, ast.Call) and first.value.func.id == "require_supported"
  assert main.body[1].value.func.id == "manager_init"


@pytest.mark.parametrize("model", [b"comma tizi\x00", b"comma mici\x00", b"Dell Inc.\x00", b"", None], ids=["tizi", "mici", "pc", "empty", "missing"])
def test_manager_main_refuses_before_any_step(tmp_path, monkeypatch, model):
  model_path = tmp_path / "model"
  if model is not None:
    model_path.write_bytes(model)
  dev, device_id = _gated_device_id(model_path, tmp_path / "log")
  # the comma 3 branch behaviour: with the test-branch flag off a comma 3X is refused like every other device
  monkeypatch.setattr(device_id, "TIZI_TEST_BRANCH", False)
  mgr, stubs = _load_with_stubs(MANAGER_PY, "c3_manager_refuse", monkeypatch, device_id_override=dev)
  init = mock.Mock()
  monkeypatch.setattr(mgr, "manager_init", init)
  monkeypatch.setattr(mgr, "require_supported", dev.require_supported)
  with pytest.raises(device_id.DeviceNotSupported):
    mgr.main()
  init.assert_not_called()
  # nothing from the device stack ran: no bootlog, no params, no process start
  for name in ("save_bootlog", "ensure_running"):
    assert not getattr(mgr, name).called
  assert not stubs["openpilot.common.params"].Params.called


def test_manager_main_runs_on_a_comma_3(tmp_path, monkeypatch):
  model_path = tmp_path / "model"
  model_path.write_bytes(b"comma tici\x00")
  dev, _ = _gated_device_id(model_path, tmp_path / "log")
  mgr, _ = _load_with_stubs(MANAGER_PY, "c3_manager_accept", monkeypatch, device_id_override=dev)
  init = mock.Mock()
  monkeypatch.setattr(mgr, "manager_init", init)
  monkeypatch.setattr(mgr, "require_supported", dev.require_supported)
  monkeypatch.setenv("PREPAREONLY", "1")
  mgr.main()
  init.assert_called_once()


@pytest.mark.parametrize("model", [b"comma tizi\x00", b"comma tizi", b"\x00comma tizi\n"], ids=["nul", "bare", "padded"])
def test_manager_main_runs_on_a_comma_3x_on_the_test_branch(tmp_path, monkeypatch, model):
  model_path = tmp_path / "model"
  model_path.write_bytes(model)
  dev, device_id = _gated_device_id(model_path, tmp_path / "log")
  assert device_id.TIZI_TEST_BRANCH is True
  mgr, _ = _load_with_stubs(MANAGER_PY, "c3_manager_tizi", monkeypatch, device_id_override=dev)
  init = mock.Mock()
  monkeypatch.setattr(mgr, "manager_init", init)
  monkeypatch.setattr(mgr, "require_supported", dev.require_supported)
  monkeypatch.setenv("PREPAREONLY", "1")
  mgr.main()
  init.assert_called_once()


@pytest.mark.parametrize("model", [b"comma tizi2\x00", b"Comma Tizi", b"comma  tizi", b"tizi", b"comma tizicomma tici", b"comma tici\x00comma tizi"],
                         ids=["suffix", "case", "space", "bare-name", "double", "embedded-nul"])
def test_test_branch_does_not_widen_the_match_beyond_exact_tizi(tmp_path, monkeypatch, model):
  model_path = tmp_path / "model"
  model_path.write_bytes(model)
  _, device_id = _gated_device_id(model_path, tmp_path / "log")
  assert not device_id.model_is_supported(model)
  with pytest.raises(device_id.DeviceNotSupported):
    device_id.require_supported(str(model_path), str(tmp_path / "log"))


def test_strict_gate_and_panda_gate_still_refuse_a_comma_3x(tmp_path):
  # is_tici()/require_tici() are what the panda DFU guard uses: the test branch must never loosen them
  _, device_id = _gated_device_id(tmp_path / "model", tmp_path / "log")
  assert device_id.TIZI_TEST_BRANCH is True
  assert not device_id.model_is_tici(b"comma tizi\x00")
  model_path = tmp_path / "model"
  model_path.write_bytes(b"comma tizi\x00")
  assert not device_id.is_tici(str(model_path))
  with pytest.raises(device_id.DeviceNotSupported):
    device_id.require_tici(str(model_path), str(tmp_path / "log"))


def _hardware_comma(monkeypatch):
  base = type("HardwareBase", (), {})
  extra = {"openpilot.common.hardware.base": mock.MagicMock(HardwareBase=base)}
  mod, _ = _load_with_stubs(HARDWARE_PY, "c3_hardware_comma", monkeypatch, extra=extra)
  return mod.HardwareComma


@pytest.mark.parametrize("device, writes", [("tici", False), ("mici", True)])
def test_set_ir_power_is_a_no_op_on_a_comma_3(monkeypatch, device, writes):
  hw = _hardware_comma(monkeypatch)
  fake_self = mock.Mock()
  fake_self.get_device_type.return_value = device
  opener = mock.mock_open()
  with mock.patch("builtins.open", opener):
    hw.set_ir_power(fake_self, 50)
  assert opener.called == writes
