"""Positive comma 3 (tici) identification. This branch runs on a comma 3 and refuses everything else.

The only identity source is the devicetree model string, `comma tici` after trailing NUL / whitespace
are stripped (the same file comma's own hardware.py and hardware.h read, see release-tici
system/hardware/tici/hardware.h get_name()/get_device_type()). /AGNOS and /TICI exist on every AGNOS
device, including the comma 3X and the comma four, so they say nothing about the model.

There is no fallback: a missing, unreadable, empty, oversized or differently named model file is a
refusal, never a guess. This module imports nothing from openpilot so it can run before anything else
starts and be tested on a host. Shell twin: c3_require_tici() in launch_env.sh. C++ twin: device_id.h.
See docs/tesla/DIVERGENCES_C3.md.
"""
import os
import time
from typing import Optional

MODEL_PATH = "/sys/firmware/devicetree/base/model"
TICI_MODEL = b"comma tici"
# Test branch only (see TEST_BRANCH.md). When False, require_supported() is exactly require_tici().
# Only the manager gate uses require_supported(); is_tici()/require_tici() stay strict, and the panda code relies on that
# so that nothing ever flashes the F4 image onto a comma 3X panda.
TIZI_TEST_BRANCH = True
TIZI_MODEL = b"comma tizi"
# devicetree model strings are short; anything bigger is not a real model file
MAX_MODEL_BYTES = 256
# bytes stripped from both ends before the exact compare (the file is NUL terminated)
_STRIP = b"\x00 \t\n\r\x0b\x0c"

REFUSAL_LOG_DIR = "/data/log"
REFUSAL_LOG_PREFIX = "bogpilot_c3_refused_"


class DeviceNotSupported(RuntimeError):
  """Raised when the running hardware is not a comma 3 (tici)."""


def normalize_model(raw: bytes) -> bytes:
  return raw.strip(_STRIP)


def model_is_tici(raw: Optional[bytes]) -> bool:
  """Exact compare, nothing else matches: no prefix, no substring, no case folding."""
  return raw is not None and len(raw) <= MAX_MODEL_BYTES and normalize_model(raw) == TICI_MODEL


def model_is_supported(raw: Optional[bytes]) -> bool:
  """A comma 3, or a comma 3X when this is the test branch. Same exact-compare rule, nothing else matches."""
  if model_is_tici(raw):
    return True
  return TIZI_TEST_BRANCH and raw is not None and len(raw) <= MAX_MODEL_BYTES and normalize_model(raw) == TIZI_MODEL


def model_is_tizi_test(raw: Optional[bytes]) -> bool:
  """True only on the test branch, and only for a model that is exactly "comma tizi"."""
  return TIZI_TEST_BRANCH and raw is not None and len(raw) <= MAX_MODEL_BYTES and normalize_model(raw) == TIZI_MODEL


def read_model(path: str = MODEL_PATH) -> Optional[bytes]:
  """Raw model bytes, or None if the file is missing, unreadable or oversized."""
  try:
    with open(path, "rb") as f:
      raw = f.read(MAX_MODEL_BYTES + 1)
  except OSError:
    return None
  return raw if len(raw) <= MAX_MODEL_BYTES else None


def is_tici(path: str = MODEL_PATH) -> bool:
  return model_is_tici(read_model(path))


def is_tizi_test(path: str = MODEL_PATH) -> bool:
  return model_is_tizi_test(read_model(path))


def _write_refusal_log(reason: str, log_dir: str) -> None:
  # Best effort, never raises. Only the first refusal is logged so a supervisor that restarts the
  # launcher cannot fill the disk with one file per second.
  try:
    if any(n.startswith(REFUSAL_LOG_PREFIX) for n in os.listdir(log_dir)):
      return
  except OSError:
    pass
  try:
    os.makedirs(log_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    with open(os.path.join(log_dir, f"{REFUSAL_LOG_PREFIX}{stamp}.log"), "x") as f:
      f.write(reason + "\n")
  except OSError:
    pass


def require_tici(path: str = MODEL_PATH, log_dir: str = REFUSAL_LOG_DIR) -> None:
  """Return only on a comma 3; otherwise log the reason and raise DeviceNotSupported."""
  raw = read_model(path)
  if model_is_tici(raw):
    return
  shown = "unreadable or missing" if raw is None else repr(normalize_model(raw))
  reason = f"unsupported hardware: model {shown}; this build runs only on a comma 3 ({TICI_MODEL.decode()})"
  _write_refusal_log(reason, log_dir)
  raise DeviceNotSupported(reason)


def require_supported(path: str = MODEL_PATH, log_dir: str = REFUSAL_LOG_DIR) -> None:
  """Test branch gate: return on a comma 3, or on a comma 3X while TIZI_TEST_BRANCH; otherwise log and raise."""
  raw = read_model(path)
  if model_is_supported(raw):
    return
  shown = "unreadable or missing" if raw is None else repr(normalize_model(raw))
  allowed = f"{TICI_MODEL.decode()} or {TIZI_MODEL.decode()}, test branch" if TIZI_TEST_BRANCH else TICI_MODEL.decode()
  reason = f"unsupported hardware: model {shown}; this build runs only on a comma 3 ({allowed})"
  _write_refusal_log(reason, log_dir)
  raise DeviceNotSupported(reason)
