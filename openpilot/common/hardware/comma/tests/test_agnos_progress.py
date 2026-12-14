import importlib.util
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("PyQt5.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtGui import QImage, QTransform
from PyQt5.QtWidgets import QApplication

PATH = Path(__file__).resolve().parents[1] / "agnos_progress.py"


def load():
  spec = importlib.util.spec_from_file_location("agnos_progress", PATH)
  mod = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(mod)
  return mod


def test_portrait_window_shows_landscape_screen_turned_counter_clockwise(tmp_path):
  # Weston on AGNOS 10.1 gives Qt a portrait screen; the sideways panel needs the landscape screen
  # turned 90 degrees counter-clockwise (what openpilot's own Qt windows get from the Weston buffer transform 270).
  mod = load()
  app = QApplication.instance() or QApplication([])
  manifest, log = tmp_path / "manifest.json", tmp_path / "log.txt"
  manifest.write_text(json.dumps([{"name": "boot", "size": 1000}, {"name": "system", "size": 9000}]))
  log.write_text("Downloading and writing system\nInstalling system: 47\n")

  screen = mod.Screen(str(manifest), str(log))
  screen.resize(2160, 1080)
  screen.poll()
  landscape = screen.grab().toImage().convertToFormat(QImage.Format_RGB32)

  window = mod.Rotated(screen)
  window.resize(1080, 2160)
  portrait = window.grab().toImage().convertToFormat(QImage.Format_RGB32)

  assert (landscape.width(), landscape.height()) == (2160, 1080)
  assert (portrait.width(), portrait.height()) == (1080, 2160)
  expected = landscape.transformed(QTransform().rotate(-90)).convertToFormat(QImage.Format_RGB32)
  assert expected.size() == portrait.size()
  # text edges are anti-aliased differently when drawn rotated, so allow a small share of differing pixels
  diff = sum(expected.pixel(x, y) != portrait.pixel(x, y) for y in range(0, 2160, 2) for x in range(0, 1080, 2))
  assert diff < 0.03 * (540 * 1080)
  del app
