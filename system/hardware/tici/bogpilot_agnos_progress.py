#!/usr/bin/env python3
"""Runs the stock AGNOS flash for BogPilot 0.9.7 and reports progress to the BogPilot update screen.

system/ui/bogpilot_agnos_updater.py hands this file to AGNOS's own updater code as its "updater" program,
so it is started only after the user taps Install, as "<this file> --swap <manifest>". It runs exactly
what the stock updater runs - "<agnos.py> --swap <manifest>" from this branch, with the stock updater's
PYTHONPATH - and only reads that command's output. Partition writes, hash checks, retries and the slot
switch are all done by the stock agnos.py; nothing here touches a partition or the boot splash.

- stdout: the "Installing <partition>: <percent>" lines, passed through unchanged, so the stock progress
  text keeps working even if the BogPilot drawing is not used.
- $BOGPILOT_STATUS_FILE: stage, detail and overall percent for the BogPilot progress screen.
- /data/bogpilot_logs/agnos_downgrade_*.log: the full agnos.py output (last 5 kept).
- Exit code: agnos.py's exit code (0: the other slot holds the pinned AGNOS and is now active).
  SIGTERM stops agnos.py first (a stopped flash is resumed by the next run; the running slot is untouched).

Standard library only; works on Python 3.8+.
"""
import json
import os
import re
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STATUS_FILE = os.environ.get("BOGPILOT_STATUS_FILE", "/tmp/bogpilot_status.json")
AGNOS_PY = os.environ.get("BOGPILOT_AGNOS_PY", os.path.join(HERE, "agnos.py"))
TARGET = os.environ.get("BOGPILOT_AGNOS_VERSION", "")
LOG_DIR = "/data/bogpilot_logs"
KEEP_LOGS = 5

RE_PROGRESS = re.compile(r"^Installing (\S+): (\d+)\s*$")
RE_WRITING = re.compile(r"Downloading and writing (\S+)")
RE_ALREADY = re.compile(r"Already flashed (\S+)")
RE_RETRY = re.compile(r"Failed to download (\S+), retrying \((\d+)\)")

FRIENDLY = {"boot": "kernel", "system": "system image", "abl": "bootloader", "xbl": "bootloader",
            "xbl_config": "bootloader config", "devcfg": "device config", "aop": "power firmware"}

_child = None


def _on_term(*_):
  if _child is not None and _child.poll() is None:
    try:
      _child.terminate()
      _child.wait(timeout=15)
    except Exception:
      try:
        _child.kill()
      except Exception:
        pass
  sys.exit(143)


class Progress:
  def __init__(self, manifest_path, target_version, started):
    self.target = target_version or "update"
    self.started = started
    self.sizes = {}
    try:
      with open(manifest_path) as f:
        for p in json.load(f):
          self.sizes[str(p["name"])] = max(1, int(p.get("size") or 1))
    except Exception:
      pass
    self.total = sum(self.sizes.values()) or 1
    self.done = {}  # partition -> fraction 0..1

  def overall(self):
    if not self.sizes:
      return None
    return round(100.0 * sum(self.sizes.get(k, 0) * v for k, v in self.done.items()) / self.total, 1)

  def write(self, stage, detail, percent, note=None):
    st = {"stage": stage, "detail": detail, "percent": percent, "started": self.started, "updated": int(time.time())}
    if note:
      st["note"] = note
    try:
      tmp = STATUS_FILE + ".tmp"
      with open(tmp, "w") as f:
        json.dump(st, f)
      os.replace(tmp, STATUS_FILE)
    except Exception:
      pass

  def installing(self):
    return "Installing AGNOS %s..." % self.target

  def feed(self, line):
    """Returns True for a progress line that the stock updater also understands."""
    line = line.strip()
    m = RE_PROGRESS.match(line)
    if m:
      name, p = m.group(1), min(100, int(m.group(2)))
      self.done[name] = p / 100.0
      what = FRIENDLY.get(name, name)
      if name == "system":
        detail = "Downloading and writing the %s (about 1 GB download) - %d%%" % (what, p)
      else:
        detail = "Writing the %s - %d%%" % (what, p)
      self.write(self.installing(), detail, self.overall())
      return True
    m = RE_WRITING.search(line)
    if m:
      self.write(self.installing(), "Downloading the %s" % FRIENDLY.get(m.group(1), m.group(1)), self.overall())
      return False
    m = RE_ALREADY.search(line)
    if m:
      self.done[m.group(1)] = 1.0
      self.write(self.installing(), "The %s is already in place" % FRIENDLY.get(m.group(1), m.group(1)), self.overall())
      return False
    m = RE_RETRY.search(line)
    if m:
      self.write("Waiting for the network...", "Download of the %s failed - retry %d of 10 in 10 s. Check Wi-Fi or cellular."
                 % (FRIENDLY.get(m.group(1), m.group(1)), int(m.group(2)) + 1), self.overall())
      return False
    if "Verification failed. Flashing AGNOS" in line:
      self.write(self.installing(), "Preparing the other system slot", self.overall())
    elif "Verification succeeded. Swapping" in line:
      self.write("Switching system slot...", "AGNOS %s is written and verified" % self.target, 100)
    elif "Swap failed" in line:
      self.write("Switching system slot...", "Retrying the slot switch", 100)
    return False


def open_log():
  try:
    os.makedirs(LOG_DIR, exist_ok=True)
    old = sorted(f for f in os.listdir(LOG_DIR) if f.startswith("agnos_downgrade_") and f.endswith(".log"))
    for f in old[:max(0, len(old) - (KEEP_LOGS - 1))]:
      try:
        os.unlink(os.path.join(LOG_DIR, f))
      except Exception:
        pass
    return open(os.path.join(LOG_DIR, time.strftime("agnos_downgrade_%Y%m%d_%H%M%S.log")), "a", buffering=1)
  except Exception:
    return None


def main(argv):
  global _child
  if len(argv) != 3 or argv[1] != "--swap":
    print("usage: bogpilot_agnos_progress.py --swap <manifest>", file=sys.stderr)
    return 2
  manifest = argv[2]
  signal.signal(signal.SIGTERM, _on_term)
  prog = Progress(manifest, TARGET, int(time.time()))
  log = open_log()

  def logline(s):
    if log is not None:
      try:
        log.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s.rstrip("\n") + "\n")
      except Exception:
        pass

  try:
    with open("/VERSION") as f:
      cur = f.read().strip()
  except Exception:
    cur = "?"
  logline("BogPilot AGNOS change (Install tapped): current AGNOS %s -> pinned %s; running: %s --swap %s" % (cur, TARGET, AGNOS_PY, manifest))
  prog.write(prog.installing(), "Checking the other system slot", None)

  # Same command and environment the stock updater uses (magic starts it with PYTHONPATH=/data/pythonpath).
  env = dict(os.environ)
  env["PYTHONPATH"] = "/data/pythonpath"
  env.pop("DRM_FD", None)
  try:
    _child = subprocess.Popen([AGNOS_PY, "--swap", manifest], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              env=env, universal_newlines=True, bufsize=1)
  except Exception as e:
    logline("could not start agnos.py: %r" % (e,))
    prog.write("AGNOS update didn't finish", "Could not start the update", None)
    return 3

  assert _child.stdout is not None
  for line in _child.stdout:
    logline(line)
    try:
      if prog.feed(line):
        sys.stdout.write(line if line.endswith("\n") else line + "\n")
        sys.stdout.flush()
    except Exception:
      pass
  rc = _child.wait()
  logline("agnos.py exited with %d" % rc)
  if rc == 0:
    prog.write("Restarting into AGNOS %s..." % prog.target, "BogPilot 0.9.7 starts after the restart", 100,
               note="The screen goes dark for a moment - this is normal")
  else:
    prog.write("AGNOS update didn't finish", "Tap Reboot to try again - this device still starts its current system", prog.overall())
  if log is not None:
    log.close()
  return rc


if __name__ == "__main__":
  try:
    sys.exit(main(sys.argv))
  except SystemExit:
    raise
  except Exception:
    sys.exit(4)
