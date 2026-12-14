#!/usr/bin/env python3
"""
AGNOS update progress screen for older AGNOS releases that cannot run the raylib updater
(no pyray, e.g. AGNOS 10.1). It only displays progress: it follows the log agnos.py writes and
never touches the flash. If this screen fails to start or exits, the update keeps running.

usage: agnos_progress.py <manifest.json> <agnos log file>
"""
import json
import os
import re
import sys

os.environ.setdefault("XDG_RUNTIME_DIR", "/var/tmp/weston")
os.environ.setdefault("QT_QPA_PLATFORM", "wayland")

from PyQt5.QtCore import Qt, QTimer  # noqa: E402
from PyQt5.QtGui import QFont  # noqa: E402
from PyQt5.QtWidgets import QApplication, QLabel, QProgressBar, QVBoxLayout, QWidget  # noqa: E402

PROGRESS_RE = re.compile(r"Installing (\S+): (\d+)")
WRITING_RE = re.compile(r"Downloading and writing (\S+)")
DONE_RE = re.compile(r"Already flashed (\S+)")


class Progress:
  def __init__(self, manifest_path):
    self.sizes = {p["name"]: int(p["size"]) for p in json.load(open(manifest_path))}
    self.total = max(sum(self.sizes.values()), 1)
    self.pct = dict.fromkeys(self.sizes, 0)
    self.status = "Preparing update..."
    self.rebooting = False

  def feed(self, line):
    if m := PROGRESS_RE.search(line):
      name, p = m.group(1), min(int(m.group(2)), 100)
      if name in self.pct:
        self.pct[name] = p
        self.status = "Installing AGNOS update..."
    elif m := WRITING_RE.search(line):
      self.status = "Downloading AGNOS update..."
    elif m := DONE_RE.search(line):
      if m.group(1) in self.pct:
        self.pct[m.group(1)] = 100
    elif "retrying" in line:
      self.status = "Waiting for network, retrying..."
    elif "Verification succeeded" in line:
      self.pct = dict.fromkeys(self.sizes, 100)
      self.status = "Update installed. Rebooting..."
      self.rebooting = True

  def overall(self):
    return int(sum(self.sizes[n] * self.pct[n] for n in self.sizes) / self.total)


class Screen(QWidget):
  def __init__(self, manifest_path, log_path):
    super().__init__()
    self.log_path = log_path
    self.offset = 0
    self.buf = ""
    self.parent_pid = os.getppid()
    self.progress = Progress(manifest_path)

    self.setStyleSheet("""
      QWidget { background-color: black; color: white; font-family: Inter; }
      QLabel#brand { font-size: 60px; font-weight: 600; color: #8a8a8a; }
      QLabel#title { font-size: 90px; font-weight: 600; }
      QLabel#body { font-size: 50px; color: #c8c8c8; }
      QLabel#status { font-size: 50px; color: #c8c8c8; }
      QProgressBar { border: none; border-radius: 10px; background-color: #333333; height: 70px; }
      QProgressBar::chunk { border-radius: 10px; background-color: #36a2eb; }
    """)
    layout = QVBoxLayout(self)
    layout.setContentsMargins(150, 120, 150, 150)
    layout.setSpacing(40)
    for text, name in (("BogPilot", "brand"), ("Updating AGNOS", "title"),
                       ("Keep the device powered on. This takes a few minutes and the device "
                        "restarts by itself when the update is done.", "body")):
      label = QLabel(text)
      label.setObjectName(name)
      label.setWordWrap(True)
      layout.addWidget(label)
    layout.addStretch()
    self.status = QLabel(self.progress.status)
    self.status.setObjectName("status")
    layout.addWidget(self.status)
    self.bar = QProgressBar()
    self.bar.setRange(0, 100)
    self.bar.setTextVisible(False)
    self.bar.setFixedHeight(70)
    layout.addWidget(self.bar)

    self.timer = QTimer(self)
    self.timer.timeout.connect(self.poll)
    self.timer.start(250)
    self.poll()

  def poll(self):
    # leave if the launch script that started us is gone
    if os.getppid() != self.parent_pid:
      QApplication.quit()
      return
    try:
      if os.path.getsize(self.log_path) < self.offset:  # log restarted
        self.offset, self.buf = 0, ""
      with open(self.log_path, errors="replace") as f:
        f.seek(self.offset)
        data = f.read()
        self.offset = f.tell()
    except OSError:
      return
    lines = (self.buf + data).split("\n")
    self.buf = lines.pop()
    for line in lines:
      self.progress.feed(line)
    self.bar.setValue(self.progress.overall())
    self.status.setText(self.progress.status)


def main():
  app = QApplication(sys.argv[:1])
  app.setFont(QFont("Inter"))
  screen = Screen(sys.argv[1], sys.argv[2])
  shot = os.environ.get("AGNOS_PROGRESS_SCREENSHOT")
  if shot:  # test hook: render once and save an image
    screen.resize(2160, 1080)
    screen.poll()
    screen.grab().save(shot)
    return 0
  screen.setCursor(Qt.BlankCursor)
  screen.showFullScreen()
  return app.exec_()


if __name__ == "__main__":
  sys.exit(main())
