import importlib.util
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("PyQt5.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QTransform
from PyQt5.QtWidgets import QApplication

PATH = Path(__file__).resolve().parents[1] / "agnos_progress.py"


def load():
  spec = importlib.util.spec_from_file_location("agnos_progress", PATH)
  mod = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(mod)
  return mod


def make_screen(mod, tmp_path):
  manifest, log = tmp_path / "manifest.json", tmp_path / "log.txt"
  manifest.write_text(json.dumps([{"name": "boot", "size": 1000}, {"name": "system", "size": 9000}]))
  log.write_text("Downloading and writing system\nInstalling system: 47\n")
  screen = mod.Screen(str(manifest), str(log))
  screen.resize(2160, 1080)
  screen.poll()
  return screen


def rgb(image):
  return image.convertToFormat(QImage.Format_RGB32)


def differing_pixels(a, b):
  assert a.size() == b.size()
  return sum(a.pixel(x, y) != b.pixel(x, y) for y in range(0, a.height(), 2) for x in range(0, a.width(), 2))


@pytest.mark.parametrize("degrees, turn", [(90, 90), (-90, -90)])
def test_portrait_window_shows_landscape_screen_turned(tmp_path, degrees, turn):
  # The panel is mounted sideways. Weston shows a surface turned 90 degrees counter-clockwise, so the screen has to be
  # drawn into the portrait window turned 90 degrees clockwise (what a Weston buffer transform 270 produces) to be upright.
  mod = load()
  app = QApplication.instance() or QApplication([])
  screen = make_screen(mod, tmp_path)
  landscape = rgb(screen.grab().toImage())

  window = mod.Rotated(screen, degrees)
  window.resize(1080, 2160)
  portrait = rgb(window.grab().toImage())

  assert (landscape.width(), landscape.height()) == (2160, 1080)
  assert (portrait.width(), portrait.height()) == (1080, 2160)
  expected = rgb(landscape.transformed(QTransform().rotate(turn)))
  # text edges are anti-aliased differently when drawn rotated, so allow a small share of differing pixels
  assert differing_pixels(expected, portrait) < 0.03 * (540 * 1080)
  # and the other direction must be clearly different
  wrong = rgb(landscape.transformed(QTransform().rotate(-turn)))
  assert differing_pixels(wrong, portrait) > 0.1 * (540 * 1080)
  del app


def test_default_turn_is_clockwise(tmp_path):
  mod = load()
  app = QApplication.instance() or QApplication([])
  screen = make_screen(mod, tmp_path)
  assert mod.Rotated(screen).degrees == 90
  del app


@pytest.mark.parametrize("orientation, width, height, portrait", [
  (Qt.PortraitOrientation, 1080, 2160, True),            # portrait mode, no Weston output rotation
  (Qt.PortraitOrientation, 2160, 1080, True),            # landscape mode with Weston output rotation 90: Qt reports landscape size
  (Qt.InvertedPortraitOrientation, 2160, 1080, True),    # landscape mode with Weston output rotation 270
  (Qt.LandscapeOrientation, 2160, 1080, False),
  (Qt.InvertedLandscapeOrientation, 1080, 2160, False),  # portrait mode with output rotation 90
  (Qt.PrimaryOrientation, 1080, 2160, True),             # orientation not reported: fall back to the screen size
  (Qt.PrimaryOrientation, 2160, 1080, False),
])
def test_frame_is_portrait(orientation, width, height, portrait):
  assert load().frame_is_portrait(orientation, width, height) is portrait


@pytest.mark.parametrize("width, height, portrait, size", [
  (2160, 1080, True, (1080, 2160)),   # Qt reports the landscape mode but the frame is portrait: the window still is portrait
  (1080, 2160, True, (1080, 2160)),
  (2160, 1080, False, (2160, 1080)),
])
def test_window_size(width, height, portrait, size):
  assert load().window_size(width, height, portrait) == size


def test_override_file(tmp_path):
  mod = load()
  f = tmp_path / "rot"
  assert mod.read_override(str(f)) == ""
  f.write_text("CW\n")
  assert mod.read_override(str(f)) == "cw"


def test_landscape_window_draws_the_screen_as_is(tmp_path):
  mod = load()
  app = QApplication.instance() or QApplication([])
  screen = make_screen(mod, tmp_path)
  landscape = rgb(screen.grab().toImage())
  window = mod.Rotated(screen)
  window.resize(2160, 1080)
  assert differing_pixels(landscape, rgb(window.grab().toImage())) == 0
  del app


def test_window_shape_follows_the_size_weston_gives_it(tmp_path):
  # Weston may size the window differently from what Qt reported at start, so the window itself decides
  mod = load()
  app = QApplication.instance() or QApplication([])
  window = mod.Rotated(make_screen(mod, tmp_path))
  window.resize(1080, 2160)
  assert window.is_turned()
  window.resize(2160, 1080)
  assert not window.is_turned()
  del app

