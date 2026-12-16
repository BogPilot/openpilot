#!/usr/bin/env python3
import json
import os
import signal
import subprocess
import time

# NOTE: Do NOT import anything here that needs be built (e.g. params)
from openpilot.common.basedir import BASEDIR
from openpilot.common.spinner import Spinner
from openpilot.common.text_window import TextWindow
from openpilot.common.hardware import HARDWARE, AGNOS


class StatusScreenSink:
  """Feeds openpilot/system/ui/bogpilot_status.py (started by launch_chffrplus.sh) instead of opening a
  second display client. Cosmetic: every method swallows errors, so the build never depends on it."""
  def __init__(self, pid: int, path: str):
    self.pid, self.path = pid, path
    self.started = int(time.time())
    self.attempt = 1
    try:
      with open(path) as f:
        self.started = int(json.load(f).get("started") or self.started)
    except Exception:
      pass

  def write(self, stage: str, detail: str, percent: float | None) -> None:
    try:
      tmp = self.path + ".tmp"
      with open(tmp, "w") as f:
        json.dump({"stage": stage, "detail": detail, "percent": percent, "started": self.started, "updated": int(time.time())}, f)
      os.replace(tmp, self.path)
    except Exception:
      pass

  def update_progress(self, cur: float, total: float) -> None:
    pct = round(100. * cur / total, 1) if total else None
    if pct is None or pct < 1:
      stage = "Preparing build environment..."
    elif pct < 99:
      stage = "Building BogPilot..."
    else:
      stage = "Finishing build..."
    detail = "Compiling messaging, car interfaces, driving & UI modules"
    if self.attempt > 1:
      detail = f"Retrying with fewer parallel jobs (attempt {self.attempt} of 3)"
    self.write(stage, detail, pct)

  def close(self) -> None:
    # hand the display back (e.g. before the build-error TextWindow)
    try:
      os.kill(self.pid, signal.SIGTERM)
      for _ in range(20):
        os.kill(self.pid, 0)
        time.sleep(0.1)
    except Exception:
      pass


def make_spinner():
  try:
    pid = int(os.environ.get("BOGPILOT_STATUS_PID", "0"))
    path = os.environ.get("BOGPILOT_STATUS_FILE", "")
    if pid > 0 and path:
      os.kill(pid, 0)  # status screen alive: use it
      return StatusScreenSink(pid, path)
  except Exception:
    pass
  return Spinner()


def build() -> None:
  spinner = make_spinner()
  spinner.update_progress(0, 100)

  HARDWARE.set_power_save(False)
  if AGNOS:
    os.sched_setaffinity(0, range(8))  # ensure we can use the isolcpus cores

  # building with all cores can result in using too much memory, so retry serially
  compile_output: list[bytes] = []
  for attempt, parallelism in enumerate(([], ["-j4"], ["-j1"]), start=1):
    compile_output.clear()
    if isinstance(spinner, StatusScreenSink):
      spinner.attempt = attempt
    with subprocess.Popen(["scons", *parallelism], cwd=BASEDIR, env={**os.environ, "PWD": BASEDIR}, stderr=subprocess.PIPE) as scons:
      assert scons.stderr is not None

      # Read progress from stderr and update spinner
      while scons.poll() is None:
        try:
          line = scons.stderr.readline()
          if line is None:
            continue
          line = line.rstrip()

          prefix = b'progress: '
          if line.startswith(prefix):
            progress = float(line[len(prefix):])
            spinner.update_progress(100 * min(1., progress / 100.), 100.)
          elif len(line):
            compile_output.append(line)
            print(line.decode('utf8', 'replace'))
        except Exception:
          pass

      # Drain and close the pipe before retrying or returning.
      for line in scons.stderr.read().split(b'\n'):
        line = line.rstrip()
        if len(line):
          compile_output.append(line)

    if scons.returncode == 0:
      break

  os.sync()

  if scons.returncode != 0:
    # Build failed log errors
    error_s = b"\n".join(compile_output).decode('utf8', 'replace')

    # Show TextWindow
    spinner.close()
    if not os.getenv("CI"):
      with TextWindow("openpilot failed to build\n \n" + error_s) as t:
        t.wait_for_exit()
    exit(1)

if __name__ == "__main__":
  build()
