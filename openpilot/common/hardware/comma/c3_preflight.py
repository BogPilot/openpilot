"""Safety checks for flashing AGNOS on the comma 3 (tici) branch.

Standard library only: this runs on the flash path, before openpilot's own
Python dependencies are known to work (AGNOS system images differ in which
extra packages they ship, e.g. pyserial is missing on some).

Rules enforced here (each one has a host test with a fake abctl):
  1. Run only on a device whose devicetree model is exactly "comma tici".
  2. Forward only: flash only from stock AGNOS 12.8 (running slot's abl and boot
     equal the 12.8 images), or treat an already-composed device as done.
  3. abctl's exit code is not trusted. --set_active succeeds only when its
     output has the success line and no failure text; the running slot is
     read back afterwards and must be unchanged (it only changes on reboot).
  4. Only the inactive slot is ever written or marked unbootable.
  5. Every retry loop is bounded.
"""
from __future__ import annotations

import datetime
import os
import subprocess
import time

MODEL_PATH = "/sys/firmware/devicetree/base/model"
TICI_MODEL = "comma tici"

ABCTL = "abctl"
ABCTL_TIMEOUT_S = 30
SET_ACTIVE_MAX_TRIES = 5
SET_ACTIVE_RETRY_DELAY_S = 2.0

# printed by abctl when the UFS boot LUN was switched
SET_ACTIVE_SUCCESS = "lun as boot lun"
# any of these (case-insensitive) means set_active did not fully apply, whatever the exit code
SET_ACTIVE_FAILURE = ("failed", "no such file or directory", "error")

LOG_DIR = "/data/log"


class C3SafetyError(Exception):
  pass


# ---- 1. positive device identification ----

def read_model(path: str = MODEL_PATH) -> str | None:
  try:
    with open(path, "rb") as f:
      raw = f.read(256)
  except OSError:
    return None
  try:
    return raw.replace(b"\x00", b"").decode("ascii").strip()
  except UnicodeDecodeError:
    return None


def is_tici(path: str = MODEL_PATH) -> bool:
  return read_model(path) == TICI_MODEL


def require_tici(path: str = MODEL_PATH) -> None:
  model = read_model(path)
  if model != TICI_MODEL:
    raise C3SafetyError(f"this branch only runs on a comma 3 (model {model!r} != {TICI_MODEL!r}); nothing was written")


# ---- abctl, with a timeout and its output captured ----

def run_abctl(args: list, runner=subprocess.run, timeout: float = ABCTL_TIMEOUT_S) -> tuple:
  """Returns (returncode, combined stdout+stderr). A timeout or missing binary is returncode -1."""
  try:
    r = runner([ABCTL] + [str(a) for a in args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
               encoding="utf-8", errors="replace", timeout=timeout)
  except (OSError, subprocess.TimeoutExpired) as e:
    return -1, f"abctl {' '.join(str(a) for a in args)}: {e}"
  return r.returncode, r.stdout or ""


def read_boot_slot(runner=subprocess.run) -> str:
  rc, out = run_abctl(["--boot_slot"], runner)
  slot = out.strip()
  if rc != 0 or slot not in ("_a", "_b"):
    raise C3SafetyError(f"cannot read the running slot (rc={rc}, output={out.strip()!r})")
  return slot


def slot_number(suffix: str) -> int:
  return {"_a": 0, "_b": 1}[suffix]


def inactive_slot_number(running_suffix: str) -> int:
  return 1 - slot_number(running_suffix)


def require_inactive(target_slot_number: int, runner=subprocess.run) -> str:
  """Re-read the running slot and refuse if target is not the other slot. Returns the running suffix."""
  running = read_boot_slot(runner)
  if target_slot_number not in (0, 1) or target_slot_number == slot_number(running):
    raise C3SafetyError(f"refusing to touch slot {target_slot_number}: device is running {running}")
  return running


def set_active_output_ok(out: str) -> bool:
  low = out.lower()
  return SET_ACTIVE_SUCCESS in low and not any(bad in low for bad in SET_ACTIVE_FAILURE)


def set_unbootable_checked(target_slot_number: int, runner=subprocess.run, log=None) -> None:
  running = require_inactive(target_slot_number, runner)
  rc, out = run_abctl(["--set_unbootable", target_slot_number], runner)
  if log:
    log(f"abctl --set_unbootable {target_slot_number} (running {running}) rc={rc} out={out.strip()!r}")
  if rc != 0:
    raise C3SafetyError(f"abctl --set_unbootable {target_slot_number} failed rc={rc}: {out.strip()!r}")


def set_active_checked(target_slot_number: int, runner=subprocess.run, log=None,
                       max_tries: int = SET_ACTIVE_MAX_TRIES, delay_s: float = SET_ACTIVE_RETRY_DELAY_S,
                       sleep=time.sleep) -> bool:
  """Switch the next boot to target. True only if abctl's output proves it; never reboots.

  On False the caller must not reboot: the device stays on the running slot.
  """
  running = require_inactive(target_slot_number, runner)
  for attempt in range(1, max(1, max_tries) + 1):
    rc, out = run_abctl(["--set_active", target_slot_number], runner)
    ok = rc == 0 and set_active_output_ok(out)
    if log:
      log(f"abctl --set_active {target_slot_number} try {attempt}/{max_tries} rc={rc} ok={ok} out={out.strip()!r}")
    if ok:
      after = read_boot_slot(runner)
      if after != running:
        raise C3SafetyError(f"running slot changed from {running} to {after} without a reboot")
      return True
    if attempt < max_tries:
      sleep(delay_s)
  return False


# ---- 2. forward-only preflight ----

def forward_only_decision(os_version: str, running_abl_hash: str, running_boot_hash: str,
                          stock_version: str, stock_abl_hash: str, stock_boot_hash: str,
                          target_version: str) -> str:
  """'flash' from stock 12.8, 'already' when the running slot is the composed set; else raise."""
  stock_fw = running_abl_hash == stock_abl_hash and running_boot_hash == stock_boot_hash
  if os_version == stock_version and stock_fw:
    return "flash"
  if os_version == target_version and stock_fw:
    return "already"
  raise C3SafetyError(f"unsupported starting point (AGNOS {os_version!r}, stock abl/boot={stock_fw}): "
                      f"flash stock AGNOS {stock_version} with flash.comma.ai first; nothing was written")


def read_os_version(path: str = "/VERSION") -> str:
  try:
    with open(path) as f:
      return f.read().strip()
  except OSError:
    return ""


# ---- append-only run log ----

class RunLog:
  """One new file per run under /data/log, opened with O_EXCL so it never overwrites."""

  def __init__(self, log_dir: str = LOG_DIR, cloudlog=None, now=None):
    self.cloudlog = cloudlog
    self.path = None
    self.f = None
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    try:
      os.makedirs(log_dir, exist_ok=True)
      for n in range(100):
        p = os.path.join(log_dir, f"agnos_c3_{stamp}" + (f"_{n}" if n else "") + ".log")
        try:
          self.f = open(p, "x")
          self.path = p
          break
        except FileExistsError:
          continue
    except OSError:
      self.f = None

  def __call__(self, msg: str) -> None:
    line = f"{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')} {msg}"
    if self.cloudlog is not None:
      self.cloudlog.info(msg)
    if self.f is not None:
      self.f.write(line + "\n")
      self.f.flush()
      os.fsync(self.f.fileno())

  def close(self) -> None:
    if self.f is not None:
      self.f.close()
      self.f = None
