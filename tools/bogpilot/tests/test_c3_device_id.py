import importlib.util
import os
import stat
from pathlib import Path

import pytest

# loaded by path: importing the openpilot.common.hardware package pulls in the whole device stack,
# and the identity gate has to work (and be testable) without it
_PATH = Path(__file__).resolve().parents[3] / "openpilot/common/hardware/comma/device_id.py"
_spec = importlib.util.spec_from_file_location("c3_device_id", _PATH)
device_id = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(device_id)

ACCEPTED = [
  b"comma tici\x00",
  b"comma tici",
  b"comma tici\n",
  b"comma tici\x00\x00\x00",
  b"  comma tici \x00",
]

REFUSED = {
  "tizi": b"comma tizi\x00",
  "mici": b"comma mici\x00",
  "empty": b"",
  "nul_only": b"\x00",
  "comma_only": b"comma\x00",
  "tici_without_prefix": b"tici\x00",
  "tici2": b"comma tici2\x00",
  "tici_prefix_of_longer": b"comma tici-x\x00",
  "leading_garbage": b"xcomma tici\x00",
  "tici_inside_longer": b"a comma tici b\x00",
  "double_space": b"comma  tici\x00",
  "upper_case": b"Comma Tici\x00",
  "embedded_nul": b"comma\x00tici\x00",
  "pc": b"Dell Inc. OptiPlex\x00",
  "unknown": b"unknown device\x00",
  "oversized": b"comma tici" + b"\x00" * 300,
}


def _model(tmp_path, data):
  p = tmp_path / "model"
  p.write_bytes(data)
  return str(p)


@pytest.mark.parametrize("data", ACCEPTED)
def test_tici_accepted(tmp_path, data):
  path = _model(tmp_path, data)
  assert device_id.is_tici(path)
  device_id.require_tici(path, str(tmp_path / "log"))
  assert not (tmp_path / "log").exists()


@pytest.mark.parametrize("data", REFUSED.values(), ids=REFUSED.keys())
def test_everything_else_refused(tmp_path, data):
  path = _model(tmp_path, data)
  assert not device_id.is_tici(path)
  with pytest.raises(device_id.DeviceNotSupported):
    device_id.require_tici(path, str(tmp_path / "log"))


def test_missing_model_file_refused(tmp_path):
  path = str(tmp_path / "does_not_exist")
  assert device_id.read_model(path) is None
  assert not device_id.is_tici(path)
  with pytest.raises(device_id.DeviceNotSupported, match="unreadable or missing"):
    device_id.require_tici(path, str(tmp_path / "log"))


def test_directory_instead_of_model_file_refused(tmp_path):
  assert not device_id.is_tici(str(tmp_path))
  with pytest.raises(device_id.DeviceNotSupported):
    device_id.require_tici(str(tmp_path), str(tmp_path / "log"))


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_unreadable_model_file_refused(tmp_path):
  path = _model(tmp_path, b"comma tici\x00")
  os.chmod(path, 0)
  try:
    assert not device_id.is_tici(path)
    with pytest.raises(device_id.DeviceNotSupported, match="unreadable or missing"):
      device_id.require_tici(path, str(tmp_path / "log"))
  finally:
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def test_default_path_is_the_devicetree_model():
  # same file comma's hardware.py / hardware.h read; /AGNOS and /TICI are never used
  assert device_id.MODEL_PATH == "/sys/firmware/devicetree/base/model"
  src = _PATH.read_text()
  assert '"/AGNOS"' not in src and '"/TICI"' not in src


def test_refusal_is_logged_once_and_states_the_reason(tmp_path):
  log_dir = tmp_path / "log"
  for _ in range(3):
    with pytest.raises(device_id.DeviceNotSupported):
      device_id.require_tici(_model(tmp_path, b"comma mici\x00"), str(log_dir))
  logs = list(log_dir.glob(device_id.REFUSAL_LOG_PREFIX + "*.log"))
  assert len(logs) == 1
  text = logs[0].read_text()
  assert "comma mici" in text and "comma tici" in text


def test_unwritable_log_dir_still_refuses(tmp_path):
  blocker = tmp_path / "file_not_dir"
  blocker.write_text("x")
  with pytest.raises(device_id.DeviceNotSupported):
    device_id.require_tici(_model(tmp_path, b"comma tizi\x00"), str(blocker / "log"))


def test_model_is_tici_none_and_types():
  assert not device_id.model_is_tici(None)
  assert device_id.model_is_tici(b"comma tici\x00")
