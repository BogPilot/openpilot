#!/usr/bin/env python3
"""Runs the stock AGNOS flash for BogPilot 0.9.7 and reports progress to the status screen.

Used only by launch_chffrplus.sh, and only after system/ui/bogpilot_status.py has a frame on screen.
It runs exactly what the stock updater runs - "<agnos.py> --swap <manifest>" from this branch - and
only reads that command's output. Partition writes, hash checks, retries and the slot switch are all
done by the stock agnos.py; nothing here touches a partition or the boot splash.

Exit code is agnos.py's exit code (0: the other slot holds the pinned AGNOS and is now active).
Any problem in this file itself also returns non-zero so the launcher falls back to the stock updater.

Standard library only; works on Python 3.8+.
"""
import json
import os
import re
import subprocess
import sys
import time

STATUS_FILE = os.environ.get("BOGPILOT_STATUS_FILE", "/tmp/bogpilot_status.json")
LOG_DIR = "/data/bogpilot_logs"
KEEP_LOGS = 5

RE_PROGRESS = re.compile(r"^Installing (\S+): (\d+)\s*$")
RE_WRITING = re.compile(r"Downloading and writing (\S+)")
RE_ALREADY = re.compile(r"Already flashed (\S+)")
RE_RETRY = re.compile(r"Failed to download (\S+), retrying \((\d+)\)")

FRIENDLY = {"boot": "kernel", "system": "system image", "abl": "bootloader", "xbl": "bootloader",
            "xbl_config": "bootloader config", "devcfg": "device config", "aop": "power firmware"}


class Progress:
  def __init__(self, manifest_path, target_version, started):
    self.target = target_version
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
    self.current = ""
    self.retry = ""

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

  def feed(self, line):
    line = line.strip()
    m = RE_PROGRESS.match(line)
    if m:
      name, p = m.group(1), min(100, int(m.group(2)))
      self.current, self.retry = name, ""
      self.done[name] = p / 100.0
      what = FRIENDLY.get(name, name)
      if name == "system":
        detail = "Downloading and writing the %s (about 1 GB download) - %d%%" % (what, p)
      else:
        detail = "Writing the %s - %d%%" % (what, p)
      self.write("Installing AGNOS %s..." % self.target, detail, self.overall())
      return
    m = RE_WRITING.search(line)
    if m:
      self.current = m.group(1)
      self.write("Installing AGNOS %s..." % self.target, "Downloading the %s" % FRIENDLY.get(self.current, self.current), self.overall())
      return
    m = RE_ALREADY.search(line)
    if m:
      self.done[m.group(1)] = 1.0
      self.write("Installing AGNOS %s..." % self.target, "The %s is already in place" % FRIENDLY.get(m.group(1), m.group(1)), self.overall())
      return
    m = RE_RETRY.search(line)
    if m:
      self.write("Waiting for the network...", "Download of the %s failed - retry %d of 10 in 10 s. Check Wi-Fi or cellular."
                 % (FRIENDLY.get(m.group(1), m.group(1)), int(m.group(2)) + 1), self.overall())
      return
    if "Verification failed. Flashing AGNOS" in line:
      self.write("Installing AGNOS %s..." % self.target, "Preparing the other system slot", self.overall())
    elif "Verification succeeded. Swapping" in line:
      self.write("Switching system slot...", "AGNOS %s is written and verified" % self.target, 100)
    elif "Swap failed" in line:
      self.write("Switching system slot...", "Retrying the slot switch", 100)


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
  if len(argv) != 4:
    print("usage: bogpilot_agnos_progress.py <agnos.py> <manifest> <target agnos version>", file=sys.stderr)
    return 2
  agnos_py, manifest, target = argv[1], argv[2], argv[3]
  started = int(time.time())
  try:
    with open(STATUS_FILE) as f:
      started = int(json.load(f).get("started") or started)
  except Exception:
    pass
  prog = Progress(manifest, target, started)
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
  logline("BogPilot AGNOS change: current AGNOS %s -> pinned %s; running: %s --swap %s" % (cur, target, agnos_py, manifest))
  prog.write("Installing AGNOS %s..." % target, "Checking the other system slot", None)

  # Same command and environment the stock updater uses (magic starts it with PYTHONPATH=/data/pythonpath).
  env = dict(os.environ)
  env["PYTHONPATH"] = "/data/pythonpath"
  env.pop("DRM_FD", None)
  try:
    proc = subprocess.Popen([agnos_py, "--swap", manifest], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            env=env, universal_newlines=True, bufsize=1)
  except Exception as e:
    logline("could not start agnos.py: %r" % (e,))
    return 3

  assert proc.stdout is not None
  for line in proc.stdout:
    logline(line)
    try:
      prog.feed(line)
    except Exception:
      pass
  rc = proc.wait()
  logline("agnos.py exited with %d" % rc)
  if rc == 0:
    prog.write("Restarting into AGNOS %s..." % target, "BogPilot 0.9.7 starts after the restart", 100,
               note="The screen goes dark for a moment - this is normal")
  else:
    prog.write("AGNOS update didn't finish", "Opening the standard updater to try again", prog.overall())
  if log is not None:
    log.close()
  return rc


if __name__ == "__main__":
  try:
    sys.exit(main(sys.argv))
  except Exception:
    sys.exit(4)
