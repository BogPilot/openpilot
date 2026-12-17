"""Keep drives recording when the recording drive fails.

A comma 3 records drives to an NVMe drive mounted on the recording directory. When that drive stops working (the
mount turns read-only, the device disappears, the mount goes away, or writes fail and the logger dies) the logger
cannot write and every following drive is lost. This module watches the mount that holds the recording directory and,
when an NVMe drive there has failed, switches recording to internal storage and restarts the logger.

Nothing here is specific to one device: the recording directory comes from the caller, and a device with no NVMe drive
mounted on it is never touched. The check is a few string operations on the mount table once a second.

What runs as root, and only after the failed mount has been checked again by the worker:
- sudo -n umount --lazy -- <the failed NVMe mount point>
- sudo -n chown --no-dereference -- <uid>:<gid> <that same directory>, only when the directory left behind by the
  unmount belongs to someone else.
Every other step (creating the recording directories, the write check) runs as the openpilot user. At most one
recovery is attempted per manager run; when it cannot finish, nothing is changed further and the logger keeps its
process alert.
"""
from __future__ import annotations

import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass

MOUNTINFO = "/proc/self/mountinfo"
SYS_DEV_BLOCK = "/sys/dev/block"
NVME_SOURCE = re.compile(r"/dev/nvme[0-9]+n[0-9]+(p[0-9]+)?")
STORAGE_PROCESSES = ("loggerd",)  # the processes that write into the recording directory

CHECK_INTERVAL_S = 1.0   # how often the mount table is read
PROBE_BACKOFF_S = 30.0   # between write checks while the logger is down and the drive looks fine
RESTART_GRACE_S = 5.0    # a logger told to stop gets this long before it is killed
WORKER_TIMEOUT_S = 20.0  # a worker that has not finished by then is killed and counted as failed
SUDO_TIMEOUT_S = 5

CHECK, RECOVER = "check", "recover"
EXIT_OK, EXIT_FAILED, EXIT_WRITE_FAILED = 0, 1, 4


class RecoveryError(Exception):
  pass


@dataclass(frozen=True)
class Mount:
  mount_id: str
  device: str       # major:minor
  mount_point: str
  source: str
  read_only: bool


def _unescape(field: str) -> str:
  return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def parse_mountinfo(text: str) -> list[Mount]:
  mounts = []
  for line in text.splitlines():
    left, sep, right = line.partition(" - ")
    fields, tail = left.split(), right.split()
    if not sep or len(fields) < 6 or len(tail) < 3:
      continue
    read_only = "ro" in fields[5].split(",") or "ro" in tail[2].split(",")
    mounts.append(Mount(fields[0], fields[2], _unescape(fields[4]), _unescape(tail[1]), read_only))
  return mounts


def within(path: str, directory: str) -> bool:
  directory = directory.rstrip("/")
  return path == directory or path.startswith(directory + "/")


def mount_for(mounts: list[Mount], path: str) -> Mount | None:
  """The mount that holds path: the deepest mount point above it; of several on the same point, the last one listed."""
  best = None
  for mount in mounts:
    if within(path, mount.mount_point) and (best is None or len(mount.mount_point) >= len(best.mount_point)):
      best = mount
  return best


def is_nvme(mount: Mount | None) -> bool:
  return mount is not None and NVME_SOURCE.fullmatch(mount.source) is not None


def drive_failed(mount: Mount, sys_dev_block: str = SYS_DEV_BLOCK) -> bool:
  """Read-only, or the block device behind the mount no longer exists."""
  return mount.read_only or not os.path.exists(os.path.join(sys_dev_block, mount.device))


def _normal(path: str) -> str:
  return os.path.normpath(path)


def write_check(log_root: str) -> None:
  """Write, flush and sync one byte in the recording directory. Raises OSError when the drive cannot take it."""
  with tempfile.TemporaryFile(dir=log_root) as probe:
    probe.write(b"0")
    probe.flush()
    os.fsync(probe.fileno())


def _sudo(run, command: list[str]) -> None:
  run(["sudo", "-n", *command], check=True, timeout=SUDO_TIMEOUT_S, stdin=subprocess.DEVNULL,
      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def switch_to_internal(log_root: str, mount_id: str, mount_point: str, mountinfo: str = MOUNTINFO,
                       sys_dev_block: str = SYS_DEV_BLOCK, run=subprocess.run) -> None:
  """Detach the failed NVMe mount from the recording directory and prepare the internal directory under it.
  Raises RecoveryError (or OSError / subprocess errors) and changes nothing more as soon as a check fails."""
  log_root, mount_point = _normal(log_root), _normal(mount_point)
  if not within(log_root, mount_point):
    raise RecoveryError("the mount point is not above the recording directory")

  def table():
    with open(mountinfo) as f:
      return parse_mountinfo(f.read())

  mount = mount_for(table(), log_root)
  if mount is not None:
    if mount.mount_id != mount_id or mount.mount_point != mount_point or not is_nvme(mount) \
       or not drive_failed(mount, sys_dev_block):
      raise RecoveryError("the failed drive mount changed before it was detached")
    _sudo(run, ["umount", "--lazy", "--", mount_point])
    if is_nvme(mount_for(table(), log_root)):
      raise RecoveryError("the drive is still mounted after the unmount")

  # the directory left behind has to live on the internal filesystem, next to its parent
  parent = os.path.dirname(mount_point)
  internal_dev = os.stat(parent).st_dev
  if not os.path.lexists(mount_point):
    os.mkdir(mount_point)
  info = os.lstat(mount_point)
  if not stat.S_ISDIR(info.st_mode) or info.st_dev != internal_dev:
    raise RecoveryError("the recording mount point is not a directory on internal storage")
  if info.st_uid != os.getuid():
    _sudo(run, ["chown", "--no-dereference", "--", f"{os.getuid()}:{os.getgid()}", mount_point])

  path = mount_point
  for part in [p for p in os.path.relpath(log_root, mount_point).split(os.sep) if p and p != "."]:
    path = os.path.join(path, part)
    os.makedirs(path, exist_ok=True)
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_dev != internal_dev:
      raise RecoveryError("the recording directory is outside internal storage")

  write_check(log_root)
  if is_nvme(mount_for(table(), log_root)):
    raise RecoveryError("a drive was mounted again while the write check ran")


class RecordingStorageFallback:
  """Called once per manager loop. Starts at most one worker process at a time and, after a recovery, restarts the
  processes that write into the recording directory."""

  def __init__(self, log_root: str, mountinfo: str = MOUNTINFO, sys_dev_block: str = SYS_DEV_BLOCK,
               spawn=subprocess.Popen, clock=time.monotonic):
    self.log_root = _normal(log_root)
    self.mountinfo, self.sys_dev_block, self.spawn, self.clock = mountinfo, sys_dev_block, spawn, clock
    self.enabled = os.path.exists(mountinfo)  # no mount table (a host without procfs): nothing to watch
    self.observed: Mount | None = None        # the NVMe mount last seen holding the recording directory
    self.attempted = False
    self.worker = None
    self.worker_mode = ""
    self.worker_deadline = 0.0
    self.next_check = 0.0
    self.next_probe = 0.0
    self.restart: dict = {}
    self.kill_at = 0.0

  def close(self, log=None) -> None:
    if self.worker is None:
      return
    self.worker.kill()
    try:
      self.worker.wait(timeout=1)
    except subprocess.TimeoutExpired:
      if log is not None:
        log.error("recording storage worker did not exit")
    self.worker = None

  def update(self, processes, log) -> None:
    if not self.enabled:
      return
    now = self.clock()
    self._reap(now, processes, log)
    self._restart_step(now, processes)
    if self.attempted or self.worker is not None or now < self.next_check:
      return
    self.next_check = now + CHECK_INTERVAL_S
    try:
      self._look(now, processes, log)
    except (OSError, ValueError) as e:
      log.error(f"recording storage check failed: {e}")

  def _look(self, now, processes, log) -> None:
    with open(self.mountinfo) as f:
      mount = mount_for(parse_mountinfo(f.read()), self.log_root)
    if is_nvme(mount):
      self.observed = mount
      if drive_failed(mount, self.sys_dev_block):
        self._recover(now, log, "the recording drive is read-only or gone")
      elif now >= self.next_probe and self._logger_died(processes):
        self._start(now, CHECK)
    elif self.observed is not None:
      self._recover(now, log, "the recording drive is no longer mounted")

  def _logger_died(self, processes) -> bool:
    for name in STORAGE_PROCESSES:
      p = processes.get(name)
      if p is not None and p.proc is not None and p.proc.exitcode is not None and not p.shutting_down:
        return True
    return False

  def _recover(self, now, log, why: str) -> None:
    self.attempted = True
    log.warning(f"{why}: switching recording to internal storage")
    self._start(now, RECOVER)

  def _start(self, now, mode: str) -> None:
    obs = self.observed
    self.worker = self.spawn([sys.executable, "-m", __name__, mode, self.log_root, obs.mount_id, obs.mount_point])
    self.worker_mode, self.worker_deadline = mode, now + WORKER_TIMEOUT_S

  def _reap(self, now, processes, log) -> None:
    if self.worker is None:
      return
    status = self.worker.poll()
    if status is None:
      if now < self.worker_deadline:
        return
      self.close(log)
      status = -signal.SIGKILL
    self.worker = None
    if self.worker_mode == CHECK:
      if status == EXIT_OK:
        self.next_probe = now + PROBE_BACKOFF_S
      else:
        self._recover(now, log, "the recording drive cannot be written")
    elif status == EXIT_OK:
      log.warning("recording now goes to internal storage, restarting the logger")
      self._begin_restart(now, processes)
    else:
      log.error(f"switching recording to internal storage failed (worker status {status}); the logger alert stays")

  def _begin_restart(self, now, processes) -> None:
    for name in STORAGE_PROCESSES:
      p = processes.get(name)
      if p is None or p.proc is None:
        continue
      self.restart[name] = p.proc
      if p.proc.exitcode is None:
        p.signal(signal.SIGINT)
    self.kill_at = now + RESTART_GRACE_S
    self._restart_step(now, processes)

  def _restart_step(self, now, processes) -> None:
    for name, child in list(self.restart.items()):
      p = processes[name]
      if p.proc is not child:
        del self.restart[name]
      elif child.exitcode is not None:
        p.stop(block=False)  # drops the dead process so the manager starts a fresh one
        del self.restart[name]
      elif now >= self.kill_at:
        p.signal(signal.SIGKILL)


def main(argv: list[str]) -> int:
  mode, log_root, mount_id, mount_point = argv
  try:
    if mode == CHECK:
      write_check(_normal(log_root))
    elif mode == RECOVER:
      switch_to_internal(log_root, mount_id, mount_point)
    else:
      return EXIT_FAILED
  except OSError as e:
    print(f"recording storage {mode}: {type(e).__name__}: {e}", file=sys.stderr)
    return EXIT_WRITE_FAILED if mode == CHECK else EXIT_FAILED
  except (RecoveryError, subprocess.SubprocessError) as e:
    print(f"recording storage {mode}: {e}", file=sys.stderr)
    return EXIT_FAILED
  return EXIT_OK


if __name__ == "__main__":
  sys.exit(main(sys.argv[1:]))
