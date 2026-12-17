"""Recording storage fallback (openpilot/system/manager/storage_fallback.py): when the NVMe drive that holds the
recording directory fails, recording moves to internal storage and the logger is restarted; when nothing can be done the
logger's process alert still shows. Nothing real is mounted, unmounted or signalled: the mount table, the block device
directory and every privileged command are stand-ins in a temp dir."""
import ast
import copy
import importlib.util
import os
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
MODULE_PATH = ROOT / "openpilot/system/manager/storage_fallback.py"
_spec = importlib.util.spec_from_file_location("storage_fallback_under_test", MODULE_PATH)
sf = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = sf
_spec.loader.exec_module(sf)

NVME = "36 25 259:1 / {mp} {opts} shared:1 - ext4 /dev/nvme0n1p1 {sopts}"
INTERNAL = "25 1 8:1 / /data rw shared:2 - ext4 /dev/sda1 rw"


class Box:
  """A fake device: /data/media/0/realdata under tmp, its mount table, and the block device directory."""

  def __init__(self, tmp_path):
    self.root = tmp_path / "data"
    self.parent = self.root / "media" / "0"
    self.log_root = self.parent / "realdata"
    self.parent.mkdir(parents=True)
    self.log_root.mkdir()
    self.mountinfo = tmp_path / "mountinfo"
    self.sysblock = tmp_path / "sys_dev_block"
    self.sysblock.mkdir()
    (self.sysblock / "259:1").mkdir()
    self.mount()

  def mount(self, point=None, ro=False, source_dev=True, mount_id="36"):
    """The NVMe mounted at point (default: the recording directory); None = no NVMe mount at all."""
    lines = [INTERNAL]
    if point is not False:
      point = str(point or self.log_root)
      lines.append(NVME.format(mp=point, opts="ro,nosuid" if ro else "rw,nosuid", sopts="ro" if ro else "rw")
                   .replace("36 ", mount_id + " ", 1))
    self.mountinfo.write_text("\n".join(lines) + "\n")
    dev = self.sysblock / "259:1"
    if source_dev and not dev.exists():
      dev.mkdir()
    if not source_dev and dev.exists():
      dev.rmdir()

  def unmount(self):
    self.mountinfo.write_text(INTERNAL + "\n")


class Log:
  def __init__(self):
    self.warnings, self.errors = [], []

  def warning(self, msg):
    self.warnings.append(msg)

  def error(self, msg):
    self.errors.append(msg)


class Worker:
  def __init__(self, cmd):
    self.cmd, self.status, self.killed = cmd, None, False

  def poll(self):
    return self.status

  def kill(self):
    self.killed = True
    self.status = -9

  def wait(self, timeout=None):
    return self.status


class Spawner:
  def __init__(self):
    self.workers = []

  def __call__(self, cmd):
    self.workers.append(Worker(cmd))
    return self.workers[-1]

  @property
  def last(self):
    return self.workers[-1]


class Clock:
  def __init__(self):
    self.t = 1000.0

  def __call__(self):
    return self.t

  def tick(self, s=1.0):
    self.t += s


class Managed:
  """What the manager keeps per process: .proc (exitcode, pid), shutting_down, signal(), stop()."""

  def __init__(self, name="loggerd", running=True):
    self.name = name
    self.proc = SimpleNamespace(exitcode=None if running else -11, pid=4242)
    self.shutting_down = False
    self.signals, self.stops = [], 0

  def signal(self, sig):
    self.signals.append(sig)

  def stop(self, retry=True, block=True, sig=None):
    self.stops += 1
    if self.proc is not None and self.proc.exitcode is not None:
      self.proc = None


def make(box, **kw):
  clock, spawn = Clock(), Spawner()
  fb = sf.RecordingStorageFallback(str(box.log_root) + "/", mountinfo=str(box.mountinfo), sys_dev_block=str(box.sysblock),
                                   spawn=spawn, clock=clock, **kw)
  return fb, spawn, clock


def run_loop(fb, clock, managed, log, seconds=3):
  for _ in range(seconds):
    fb.update({"loggerd": managed}, log)
    clock.tick()


# --- parsing -----------------------------------------------------------------------------------------------------

def test_parse_mountinfo_fields_escapes_and_read_only():
  text = ("40 25 259:1 / /mnt/with\\040space rw,nosuid shared:1 - ext4 /dev/nvme0n1p1 rw\n"
          "41 25 259:2 / /ro1 ro shared:1 - ext4 /dev/nvme0n1p2 rw\n"
          "42 25 259:3 / /ro2 rw shared:1 - ext4 /dev/nvme0n1p3 ro,errors=remount-ro\n"
          "garbage line\n")
  a, b, c = sf.parse_mountinfo(text)
  assert (a.mount_id, a.device, a.mount_point, a.source, a.read_only) == ("40", "259:1", "/mnt/with space", "/dev/nvme0n1p1", False)
  assert b.read_only and c.read_only


def test_mount_for_picks_the_deepest_and_latest_mount():
  mounts = sf.parse_mountinfo(INTERNAL + "\n" + NVME.format(mp="/data/media", opts="rw", sopts="rw") + "\n" +
                              NVME.format(mp="/data/media/0/realdata", opts="rw", sopts="rw").replace("36 ", "50 ", 1) + "\n")
  assert sf.mount_for(mounts, "/data/media/0/realdata").mount_id == "50"
  assert sf.mount_for(mounts, "/data/media/other").mount_id == "36"
  assert sf.mount_for(mounts, "/data/log").source == "/dev/sda1"
  assert sf.mount_for(mounts, "/elsewhere") is None


@pytest.mark.parametrize("source,expected", [("/dev/nvme0n1p1", True), ("/dev/nvme0n1", True), ("/dev/nvme1n2p3", True),
                                             ("/dev/sda1", False), ("/dev/mmcblk0p1", False), ("/dev/nvme0n1p1x", False),
                                             ("tmpfs", False)])
def test_only_nvme_sources_count(source, expected):
  assert sf.is_nvme(sf.Mount("1", "1:1", "/x", source, False)) is expected


# --- the watcher: healthy, failed, no fallback ---------------------------------------------------------------------

def test_healthy_nvme_keeps_recording_to_nvme(tmp_path):
  box = Box(tmp_path)
  fb, spawn, clock = make(box)
  logger, log = Managed(), Log()
  run_loop(fb, clock, logger, log, seconds=60)
  assert spawn.workers == [] and logger.signals == [] and logger.stops == 0
  assert log.warnings == [] and log.errors == [] and not fb.attempted


def test_device_without_a_drive_is_never_touched(tmp_path):
  box = Box(tmp_path)
  box.unmount()
  fb, spawn, clock = make(box)
  logger, log = Managed(), Log()
  run_loop(fb, clock, logger, log, seconds=60)
  assert spawn.workers == [] and logger.signals == [] and not fb.attempted


def test_no_mount_table_disables_the_watcher(tmp_path):
  box = Box(tmp_path)
  fb = sf.RecordingStorageFallback(str(box.log_root), mountinfo=str(tmp_path / "missing"), spawn=Spawner())
  assert fb.enabled is False
  fb.update({"loggerd": Managed()}, Log())


@pytest.mark.parametrize("failure", ["read_only", "device_gone", "unmounted"])
def test_failed_nvme_switches_to_internal_and_restarts_loggerd(tmp_path, failure):
  box = Box(tmp_path)
  fb, spawn, clock = make(box)
  logger, log = Managed(running=True), Log()
  run_loop(fb, clock, logger, log, seconds=2)  # healthy first: the drive is seen
  assert spawn.workers == []
  {"read_only": lambda: box.mount(ro=True), "device_gone": lambda: box.mount(source_dev=False), "unmounted": box.unmount}[failure]()
  run_loop(fb, clock, logger, log, seconds=2)
  assert len(spawn.workers) == 1
  cmd = spawn.last.cmd
  assert cmd[0] == sys.executable and cmd[1:3] == ["-m", sf.__name__]
  assert cmd[3:] == ["recover", str(box.log_root), "36", str(box.log_root)]
  assert logger.signals == []  # nothing is restarted before the worker has switched the storage
  spawn.last.status = 0
  fb.update({"loggerd": logger}, log)
  assert logger.signals == [signal.SIGINT]  # a running logger is asked to stop
  logger.proc.exitcode = 0  # it exits
  clock.tick()
  fb.update({"loggerd": logger}, log)
  assert logger.stops == 1 and logger.proc is None  # dropped, so the manager starts a fresh one
  assert any("internal storage" in w for w in log.warnings) and log.errors == []
  run_loop(fb, clock, logger, log, seconds=30)
  assert len(spawn.workers) == 1  # one attempt per manager run


def test_dead_loggerd_is_cleared_for_a_fresh_start_after_the_switch(tmp_path):
  box = Box(tmp_path)
  fb, spawn, clock = make(box)
  logger, log = Managed(), Log()
  run_loop(fb, clock, logger, log, seconds=1)
  box.mount(ro=True)
  logger.proc.exitcode = -11  # loggerd died on the write error
  run_loop(fb, clock, logger, log, seconds=2)
  spawn.last.status = 0
  fb.update({"loggerd": logger}, log)
  assert logger.signals == [] and logger.stops == 1 and logger.proc is None


def test_a_logger_that_ignores_the_stop_is_killed_after_the_grace_time(tmp_path):
  box = Box(tmp_path)
  fb, spawn, clock = make(box)
  logger, log = Managed(), Log()
  run_loop(fb, clock, logger, log, seconds=1)
  box.mount(ro=True)
  run_loop(fb, clock, logger, log, seconds=2)
  spawn.last.status = 0
  fb.update({"loggerd": logger}, log)
  clock.tick(sf.RESTART_GRACE_S - 1)
  fb.update({"loggerd": logger}, log)
  assert logger.signals == [signal.SIGINT]
  clock.tick(2)
  fb.update({"loggerd": logger}, log)
  assert logger.signals == [signal.SIGINT, signal.SIGKILL]


def test_loggerd_death_with_a_healthy_looking_drive_is_checked_by_a_write(tmp_path):
  box = Box(tmp_path)
  fb, spawn, clock = make(box)
  logger, log = Managed(running=True), Log()
  run_loop(fb, clock, logger, log, seconds=3)
  assert spawn.workers == []  # a running logger never triggers a write check
  logger.proc.exitcode = -11
  run_loop(fb, clock, logger, log, seconds=2)
  assert [w.cmd[3] for w in spawn.workers] == ["check"]
  spawn.last.status = sf.EXIT_OK  # the write works: the drive is fine, leave everything alone
  run_loop(fb, clock, logger, log, seconds=10)
  assert len(spawn.workers) == 1 and not fb.attempted and logger.stops == 0  # backed off
  clock.tick(sf.PROBE_BACKOFF_S)
  run_loop(fb, clock, logger, log, seconds=2)
  assert [w.cmd[3] for w in spawn.workers] == ["check", "check"]


def test_loggerd_death_with_a_failing_write_switches_to_internal(tmp_path):
  box = Box(tmp_path)
  fb, spawn, clock = make(box)
  logger, log = Managed(running=False), Log()
  run_loop(fb, clock, logger, log, seconds=2)
  assert [w.cmd[3] for w in spawn.workers] == ["check"]
  spawn.last.status = sf.EXIT_WRITE_FAILED  # I/O errors on a mount that still looks fine
  fb.update({"loggerd": logger}, log)
  assert [w.cmd[3] for w in spawn.workers] == ["check", "recover"] and fb.attempted
  spawn.last.status = 0
  fb.update({"loggerd": logger}, log)
  assert logger.stops == 1 and logger.proc is None


def test_a_logger_that_was_stopped_on_purpose_is_not_a_failure(tmp_path):
  box = Box(tmp_path)
  fb, spawn, clock = make(box)
  logger, log = Managed(running=False), Log()
  logger.shutting_down = True
  run_loop(fb, clock, logger, log, seconds=5)
  assert spawn.workers == []


def test_hung_write_check_counts_as_a_failed_drive(tmp_path):
  box = Box(tmp_path)
  fb, spawn, clock = make(box)
  logger, log = Managed(running=False), Log()
  run_loop(fb, clock, logger, log, seconds=2)
  clock.tick(sf.WORKER_TIMEOUT_S + 1)
  fb.update({"loggerd": logger}, log)
  assert spawn.workers[0].killed
  assert [w.cmd[3] for w in spawn.workers] == ["check", "recover"]


def test_no_fallback_possible_keeps_the_logger_alert(tmp_path):
  box = Box(tmp_path)
  fb, spawn, clock = make(box)
  logger, log = Managed(), Log()
  run_loop(fb, clock, logger, log, seconds=1)
  box.mount(ro=True)
  logger.proc.exitcode = -11
  run_loop(fb, clock, logger, log, seconds=2)
  spawn.last.status = sf.EXIT_FAILED  # the worker could not unmount or prepare internal storage
  fb.update({"loggerd": logger}, log)
  run_loop(fb, clock, logger, log, seconds=30)
  assert logger.signals == [] and logger.stops == 0 and logger.proc is not None  # nothing restarted, nothing cleared
  assert len(spawn.workers) == 1  # and no second attempt
  assert any("failed" in e for e in log.errors)
  # the process alert is stock: the dead logger raises processNotRunning
  events, _ = run_update_block({"loggerd"})
  assert events == ["processNotRunning"]


def test_worker_that_never_finishes_is_killed_and_the_alert_stays(tmp_path):
  box = Box(tmp_path)
  fb, spawn, clock = make(box)
  logger, log = Managed(), Log()
  run_loop(fb, clock, logger, log, seconds=1)
  box.mount(ro=True)
  run_loop(fb, clock, logger, log, seconds=2)
  clock.tick(sf.WORKER_TIMEOUT_S + 1)
  fb.update({"loggerd": logger}, log)
  assert spawn.last.killed and logger.signals == [] and log.errors


# --- the worker: what it checks and what runs as root -------------------------------------------------------------

class Run:
  def __init__(self, box, fail_umount=False, keep_mount=False):
    self.box, self.fail_umount, self.keep_mount, self.calls = box, fail_umount, keep_mount, []

  def __call__(self, cmd, **kw):
    self.calls.append(cmd)
    assert kw["check"] is True and kw["timeout"] == sf.SUDO_TIMEOUT_S and kw["stdin"] == subprocess.DEVNULL
    if cmd[2] == "umount":
      if self.fail_umount:
        raise subprocess.CalledProcessError(32, cmd)
      if not self.keep_mount:
        self.box.unmount()


def switch(box, run, mount_id="36", mount_point=None, **kw):
  sf.switch_to_internal(str(box.log_root), mount_id, str(mount_point or box.log_root), mountinfo=str(box.mountinfo),
                        sys_dev_block=str(box.sysblock), run=run, **kw)


def test_switch_detaches_only_the_failed_mount_and_leaves_a_writable_directory(tmp_path):
  box = Box(tmp_path)
  box.mount(ro=True)
  run = Run(box)
  switch(box, run)
  assert run.calls == [["sudo", "-n", "umount", "--lazy", "--", str(box.log_root)]]
  assert box.log_root.is_dir() and list(box.log_root.iterdir()) == []  # the write check left nothing behind


def test_switch_works_when_the_drive_was_mounted_above_the_recording_directory(tmp_path):
  box = Box(tmp_path)
  box.log_root.rmdir()
  box.mount(point=box.root / "media", source_dev=False)
  run = Run(box)
  switch(box, run, mount_point=box.root / "media")
  assert run.calls == [["sudo", "-n", "umount", "--lazy", "--", str(box.root / "media")]]
  assert box.log_root.is_dir()  # media/0/realdata created on internal storage


def test_switch_takes_ownership_of_a_directory_left_behind_by_someone_else(tmp_path, monkeypatch):
  box = Box(tmp_path)
  box.mount(ro=True)
  uid = os.getuid()
  monkeypatch.setattr(sf.os, "getuid", lambda: uid + 1)  # the leftover directory is "not ours"
  run = Run(box)
  switch(box, run)
  assert run.calls == [["sudo", "-n", "umount", "--lazy", "--", str(box.log_root)],
                       ["sudo", "-n", "chown", "--no-dereference", "--", f"{uid + 1}:{os.getgid()}", str(box.log_root)]]


def test_switch_after_the_drive_is_already_unmounted_needs_no_root(tmp_path):
  box = Box(tmp_path)
  box.unmount()
  box.log_root.rmdir()
  run = Run(box)
  switch(box, run)
  assert run.calls == [] and box.log_root.is_dir()


@pytest.mark.parametrize("what", ["wrong_id", "healthy", "internal_source", "mount_point_elsewhere"])
def test_switch_refuses_when_the_mount_is_not_the_failed_drive(tmp_path, what):
  box = Box(tmp_path)
  box.mount(ro=(what != "healthy"))
  run = Run(box)
  kw = {}
  if what == "wrong_id":
    kw["mount_id"] = "99"
  elif what == "internal_source":
    box.mountinfo.write_text(INTERNAL.replace("/data ", str(box.log_root) + " ") + "\n")
  elif what == "mount_point_elsewhere":
    kw["mount_point"] = box.root / "log"
  with pytest.raises(sf.RecoveryError):
    switch(box, run, **kw)
  assert run.calls == []  # not a single root command


def test_switch_stops_when_the_unmount_fails_or_does_not_take_effect(tmp_path):
  box = Box(tmp_path)
  box.mount(ro=True)
  with pytest.raises(subprocess.CalledProcessError):
    switch(box, Run(box, fail_umount=True))
  with pytest.raises(sf.RecoveryError):
    switch(box, Run(box, keep_mount=True))


def test_switch_refuses_a_recording_directory_that_is_a_symlink(tmp_path):
  box = Box(tmp_path)
  box.unmount()
  elsewhere = tmp_path / "elsewhere"
  elsewhere.mkdir()
  box.log_root.rmdir()
  box.log_root.symlink_to(elsewhere)
  with pytest.raises(sf.RecoveryError):
    switch(box, Run(box))


def test_only_umount_and_chown_are_ever_run_as_root():
  src = MODULE_PATH.read_text()
  tree = ast.parse(src)
  sudo_calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_sudo"]
  verbs = sorted(ast.literal_eval(n.args[1]).__getitem__(0) if isinstance(n.args[1], ast.List) and all(isinstance(e, ast.Constant) for e in n.args[1].elts)
                 else n.args[1].elts[0].value for n in sudo_calls)
  assert verbs == ["chown", "umount"]
  assert src.count('"sudo"') == 1 and "shell=True" not in src and "os.system" not in src


@pytest.mark.parametrize("mode,patch,code", [("check", ("write_check", None), 0),
                                              ("check", ("write_check", OSError(5, "I/O error")), 4),
                                              ("recover", ("switch_to_internal", None), 0),
                                              ("recover", ("switch_to_internal", sf.RecoveryError("no")), 1),
                                              ("recover", ("switch_to_internal", OSError(13, "denied")), 1),
                                              ("recover", ("switch_to_internal", subprocess.CalledProcessError(1, "sudo")), 1),
                                              ("bogus", ("write_check", None), 1)])
def test_worker_exit_codes(monkeypatch, mode, patch, code):
  name, exc = patch

  def fake(*a, **k):
    if exc is not None:
      raise exc
  monkeypatch.setattr(sf, name, fake)
  assert sf.main([mode, "/data/media/0/realdata", "36", "/data/media/0/realdata"]) == code


# --- selfdrived: the stock alert is back -------------------------------------------------------------------------

SELFDRIVED = ROOT / "openpilot/selfdrive/selfdrived/selfdrived.py"
SRC = SELFDRIVED.read_text()
TREE = ast.parse(SRC)


def _update_block():
  cls = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "SelfdriveD")
  fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "update_events")
  body = fn.body
  start = next(i for i, n in enumerate(body) if ast.unparse(n).startswith("not_running = {p.name"))
  end = next(i for i in range(start, len(body))
             if isinstance(body[i], ast.If) and "processNotRunning" in ast.unparse(body[i].body))
  block = body[start:end + 1]  # the set, its log line, the ui exemption, the driver-alert flag, the processNotRunning if
  last = block[-1]
  assert isinstance(last, ast.If) and "processNotRunning" in ast.unparse(last.body)
  block[-1] = copy.deepcopy(last)
  block[-1].orelse = []
  return block


def run_update_block(down, brand="tesla"):
  events, logs = [], []
  procs = [SimpleNamespace(name=n, running=n not in down, shouldBeRunning=True)
           for n in ("loggerd", "controlsd", "modeld", "pandad", "qcomgpsd")]
  sm = {"managerState": SimpleNamespace(processes=procs)}
  self = SimpleNamespace(CP=SimpleNamespace(brand=brand), not_running_prev=None, events=SimpleNamespace(add=events.append),
                         bogpilot_not_running=None,
                         sm=type("SM", (), {"recv_frame": {"managerState": 1}, "__getitem__": lambda s, k: sm[k]})())
  ns = {"self": self, "EventName": SimpleNamespace(processNotRunning="processNotRunning"),
        "cloudlog": SimpleNamespace(event=lambda *a, **k: logs.append(k["not_running"])),
        "ignored_processes": lambda CP: set(), "RESTARTED_UI_PROCESSES": frozenset({"ui"})}
  exec(compile(ast.Module(body=_update_block(), type_ignores=[]), "u", "exec"), ns)
  return events, (logs, self.bogpilot_not_running)


def test_a_dead_loggerd_raises_the_process_alert_again():
  events, (logs, flag) = run_update_block({"loggerd"})
  assert events == ["processNotRunning"] and flag is True and logs == [{"loggerd"}]


@pytest.mark.parametrize("proc", ["controlsd", "modeld", "pandad"])
def test_other_crashes_still_alert(proc):
  assert run_update_block({proc})[0] == ["processNotRunning"]
  assert run_update_block({proc, "loggerd"})[0] == ["processNotRunning"]


def test_nothing_down_means_no_alert():
  assert run_update_block(set())[0] == []


def test_selfdrived_has_no_nvme_or_loggerd_exemption():
  for text in ("nvme", "living-in-the-moment", "tici_ignored_processes", "ignored_processes(self.CP)" + " - "):
    assert text not in SRC.replace("p.name not in ignored_processes(self.CP)", "")
  assert "p.name not in ignored_processes(self.CP)" in SRC  # the brand rules are unchanged


# --- the manager runs it ------------------------------------------------------------------------------------------

def test_manager_runs_the_watcher_before_it_starts_processes_and_closes_it_on_cleanup():
  src = (ROOT / "openpilot/system/manager/manager.py").read_text()
  assert "storage_fallback = RecordingStorageFallback(Paths.log_root())" in src
  assert src.index("storage_fallback.update(managed_processes, cloudlog)") < src.index("ensure_running(managed_processes.values(), started")
  cleanup = src[src.index("def manager_cleanup()"):src.index("def manager_thread()")]
  assert "storage_fallback.close(cloudlog)" in cleanup


def test_module_has_no_device_stack_imports():
  tree = ast.parse(MODULE_PATH.read_text())
  names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
  names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
  assert not [n for n in names if n.split(".")[0] in ("openpilot", "opendbc", "cereal", "msgq")]
