"""The overlay-update swap in launch_chffrplus.sh must not run any AGNOS step of its own: stock ran the previous
tree's agnos.py there against the incoming manifest, which on a comma 3 branch could flash a manifest it did not compose."""
import importlib.util
import os
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("c3_launch_sandbox", HERE / "c3_launch_sandbox.py")
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)


def _overlay_box(tmp_path, tici_symlink):
  box, calls, model = sb.make_box(tmp_path, b"comma tici\x00")
  log_dir, staging = tmp_path / "log", tmp_path / "staging"
  sb.make_launch_files(box, model, log_dir, staging)
  # the tree that is running now: its agnos.py becomes old_openpilot/.../agnos.py after the swap
  old_agnos = box / "openpilot/common/hardware/comma/agnos.py"
  old_agnos.parent.mkdir(parents=True)
  sb.write_stub(box, "agnos.py", calls)
  (box / "bin/agnos.py").rename(old_agnos)
  (box / ".git").mkdir()
  overlay_init = box / ".overlay_init"
  overlay_init.write_text("")
  later = time.time() + 100
  os.utime(overlay_init, (later, later))

  # the finalized tree: same launcher, a manager stub, and an agnos.json that is a plain file (a pre-move layout)
  fin = staging / "finalized"
  (fin / "openpilot/system/manager").mkdir(parents=True)
  sb.make_launch_files(fin, model, log_dir, staging)
  (fin / "openpilot/system/manager/manager.py").write_text(f'#!/bin/sh\necho manager_started >> "{calls}"\n')
  (fin / "openpilot/system/manager/manager.py").chmod(0o755)
  (fin / "prebuilt").write_text("")
  (fin / "system/hardware/tici").mkdir(parents=True)
  if tici_symlink:
    (fin / "system/hardware/tici/agnos.json").symlink_to("../../../openpilot/system/hardware/comma/agnos.json")
  else:
    (fin / "system/hardware/tici/agnos.json").write_text("{}")
  (fin / ".overlay_consistent").write_text("")
  return box, calls, staging


def _swap(tmp_path, tici_symlink):
  box, calls, staging = _overlay_box(tmp_path, tici_symlink)
  rc, out, err = sb.run_launcher(box, timeout=4)
  return rc, out, err, calls.read_text() if calls.exists() else "", staging


def test_swap_runs_no_agnos_step_for_a_pre_move_layout(tmp_path):
  rc, out, err, calls, staging = _swap(tmp_path, tici_symlink=False)
  assert "Valid overlay update found, installing" in out
  # the swap happened and the new tree started its manager
  assert (staging / "old_openpilot").is_dir() and "manager_started" in calls
  # and nothing verified, swapped or rebooted on the way
  assert "agnos.py" not in calls and "sudo reboot" not in calls and "abctl" not in calls


def test_swap_with_the_symlinked_manifest_also_runs_no_agnos_step(tmp_path):
  rc, out, err, calls, staging = _swap(tmp_path, tici_symlink=True)
  assert (staging / "old_openpilot").is_dir() and "manager_started" in calls
  assert "agnos.py" not in calls and "sudo reboot" not in calls
