"""Shared sandbox for the comma 3 launcher host tests: a throwaway copy of the launch scripts whose device paths
point into a temp dir, with every privileged or device-touching command replaced by a recorder on PATH."""
import os
import shutil
import signal
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODEL_PATH = "/sys/firmware/devicetree/base/model"
STAGING = "/data/safe_staging"
LOG_DEFAULT = "${2:-/data/log}"

# recorded by name; a stub's exit status can be set per test with a `<name>.rc` file
RECORDED = ("sudo", "abctl", "tmux", "ln", "reboot", "python3", "mountpoint", "sleep", "mkfs", "mkfs.ext4", "mke2fs",
            "wipefs", "parted", "sgdisk", "fdisk", "dd", "nvme", "blkdiscard", "umount")


def write_stub(box, name, calls, body=""):
  stub = box / "bin" / name
  stub.write_text(f'#!/bin/sh\necho "{name} $*" >> "{calls}"\n{body}')
  stub.chmod(0o755)


def make_launch_files(dest, model, log_dir, staging, extra_subs=()):
  """Copy launch_env.sh / launch_chffrplus.sh with the real device paths pointed at temp paths."""
  env_src = (ROOT / "launch_env.sh").read_text()
  assert env_src.count(MODEL_PATH) == 1 and env_src.count(LOG_DEFAULT) == 1
  env_src = env_src.replace(MODEL_PATH, str(model)).replace(LOG_DEFAULT, f"${{2:-{log_dir}}}").replace(STAGING, str(staging))
  launcher = (ROOT / "launch_chffrplus.sh").read_text().replace(STAGING, str(staging))
  for old, new in extra_subs:
    # each device path is replaced where it appears in either script, and must appear somewhere
    assert old in env_src or old in launcher, old
    env_src, launcher = env_src.replace(old, new), launcher.replace(old, new)
  (dest / "launch_env.sh").write_text(env_src)
  (dest / "launch_chffrplus.sh").write_text(launcher)
  (dest / "launch_chffrplus.sh").chmod(0o755)


def make_box(tmp_path, model_bytes, name="box", extra_stubs=()):
  box = tmp_path / name
  (box / "openpilot/system/manager").mkdir(parents=True)
  (box / "bin").mkdir()
  calls = tmp_path / "calls.txt"
  for stub in RECORDED + tuple(extra_stubs):
    write_stub(box, stub, calls)
  # the launcher ends in `while true; do sleep 1`: a real short sleep keeps that loop from spinning
  write_stub(box, "sleep", calls, "exec /bin/sleep 0.05\n")
  mgr = box / "openpilot/system/manager/manager.py"
  mgr.write_text(f'#!/bin/sh\necho manager_started >> "{calls}"\n')
  mgr.chmod(0o755)
  (box / "prebuilt").write_text("")
  model = tmp_path / "model"
  if model_bytes is not None:
    model.write_bytes(model_bytes)
  return box, calls, model


def run_launcher(box, timeout, extra_env=None):
  env = {"PATH": f"{box / 'bin'}:/usr/bin:/bin", "HOME": str(box), **(extra_env or {})}
  p = subprocess.Popen([str(box / "launch_chffrplus.sh")], cwd=box, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, start_new_session=True)
  try:
    out, err = p.communicate(timeout=timeout)
  except subprocess.TimeoutExpired:
    os.killpg(p.pid, signal.SIGKILL)  # the exact process group started here
    out, err = p.communicate()
    return None, out, err
  return p.returncode, out, err
