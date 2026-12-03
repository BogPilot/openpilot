"""comma 4 home upload-stats chip: same toggle + manual-uploader gate and data as the comma 3X home card, scaled for
536x240 (headless: only the line model and the gate are exercised; the painter's text measuring is patched)."""
import importlib
import pathlib
from unittest import mock

import pytest

from openpilot.selfdrive.ui.bogpilot import upload_stats as US

NOW = 1_700_000_000
RSYNC_FULL = f"{NOW - 1} 1536 512 1024 wlan0 2147483648 34 -16777216 {NOW - 20}"
RSYNC_RATE_ONLY = f"{NOW - 1} 1536 512 - wlan0"
NEXTCLOUD_GROWING = f"{NOW - 1} 2048 - - wlan0 104857600 12 52428800 {NOW - 20} 0 0 L=104857600,12 V=0,0"
CAUGHT_UP = f"{NOW - 1} 12 - - wlan0 0 0 0 {NOW - 20}"


class _Params:
  def all_keys(self):
    return []


@pytest.fixture
def store(monkeypatch, tmp_path):
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  from openpilot.common.bogpilot_store import ParamStore
  return ParamStore(params=_Params())


@pytest.fixture
def chip_mod():
  try:
    return importlib.import_module("openpilot.selfdrive.ui.mici.widgets.upload_stats_chip")
  except (ImportError, OSError) as e:
    pytest.skip(f"UI stack unavailable here: {type(e).__name__}")


def _reader(store, path):
  return US.UploadStatsReader(path=str(path), gate=US.ToggleGate(store=store, clock=lambda: 0.0),
                              clock=lambda: 0.0, wall=lambda: NOW)


def _texts(chip_mod, line):
  return [t for t, *_ in chip_mod.chip_lines(US.make_view(US.parse(line), NOW))]


def test_lines_keep_rate_backlog_eta_and_all_sent(chip_mod):
  assert _texts(chip_mod, RSYNC_FULL) == ["12.6 Mbps \u2191", "2.0 GB \u00b7 34 left", "ETA 2 h 8 min"]
  assert _texts(chip_mod, CAUGHT_UP) == ["0.1 Mbps \u2191", "all sent"]


def test_growing_note_is_omitted_to_save_space(chip_mod):
  texts = _texts(chip_mod, NEXTCLOUD_GROWING)
  assert texts == ["16.8 Mbps \u2191", "100 MB \u00b7 12 left"]
  assert "growing" not in texts


def test_rate_only_when_the_backlog_scan_is_missing_or_old(chip_mod):
  assert _texts(chip_mod, RSYNC_RATE_ONLY) == ["12.6 Mbps \u2191"]
  old_scan = f"{NOW - 1} 1536 512 1024 wlan0 2147483648 34 -16777216 {NOW - 4000}"
  assert _texts(chip_mod, old_scan) == ["12.6 Mbps \u2191"]


def test_fit_shrinks_then_drops_a_line_that_does_not_fit(chip_mod):
  view = US.make_view(US.parse(RSYNC_FULL), NOW)
  lines = chip_mod.chip_lines(view)
  with mock.patch.object(chip_mod, "text_width", lambda t, px, w=None: len(t) * px * 0.5):
    kept = chip_mod.fit_lines(lines, 1000)
    assert [t for t, *_ in kept] == [t for t, *_ in lines]
    narrow = chip_mod.fit_lines(lines, 120)
    for t, px, *_ in narrow:
      assert len(t) * px * 0.5 <= 120 and px >= chip_mod.MIN_PX
    assert chip_mod.fit_lines(lines, 20) == []


def test_hidden_with_toggle_off_even_when_an_uploader_reports(store, tmp_path, chip_mod):
  f = tmp_path / "rate"
  f.write_text(RSYNC_FULL + "\n")
  chip = chip_mod.UploadStatsChip(reader=_reader(store, f))
  assert chip.refresh() is False and chip.view is None          # default OFF: logo only


def test_hidden_with_toggle_on_but_no_manual_uploader(store, tmp_path, chip_mod):
  store.put_bool(US.TOGGLE_KEY, True)
  chip = chip_mod.UploadStatsChip(reader=_reader(store, tmp_path / "missing"))
  assert chip.refresh() is False                                 # script not installed / not running: logo only
  f = tmp_path / "stale"
  f.write_text(f"{NOW - 600} 1536 512 - wlan0\n")
  assert chip_mod.UploadStatsChip(reader=_reader(store, f)).refresh() is False   # uploader stopped: hidden


@pytest.mark.parametrize("line", [RSYNC_FULL, NEXTCLOUD_GROWING])
def test_shown_with_toggle_on_and_either_uploader_reporting(store, tmp_path, chip_mod, line):
  store.put_bool(US.TOGGLE_KEY, True)
  f = tmp_path / "rate"
  f.write_text(line + "\n")
  chip = chip_mod.UploadStatsChip(reader=_reader(store, f))
  assert chip.refresh() is True and chip.view.rate.endswith("Mbps")


def test_paint_draws_nothing_without_a_view(chip_mod):
  assert chip_mod.paint(None, mock.Mock()) is None


def test_chip_adds_no_new_polling_or_uploader_code():
  import ast
  tree = ast.parse((pathlib.Path(__file__).parents[1] / "widgets" / "upload_stats_chip.py").read_text())
  imported = {n.module if isinstance(n, ast.ImportFrom) else a.name for n in ast.walk(tree)
              if isinstance(n, (ast.Import, ast.ImportFrom)) for a in (n.names if isinstance(n, ast.Import) else [n])}
  assert not imported & {"subprocess", "os", "socket", "shutil"}      # reads only through the shared upload_stats reader
  calls = {getattr(n.func, "id", getattr(n.func, "attr", "")) for n in ast.walk(tree) if isinstance(n, ast.Call)}
  assert not calls & {"open", "system", "Popen", "run"}


def test_home_draws_the_chip_only_through_refresh_gate():
  home = (pathlib.Path(__file__).parents[1] / "layouts" / "home.py").read_text()
  assert "UploadStatsChip()" in home and "if self._upload_chip.refresh():" in home
  assert "UPLOAD_CHIP_BOTTOM_PAD" in home and "UPLOAD_CHIP_TOP" not in home


def test_toggle_is_in_the_appearance_page_both_screens_share():
  try:
    bv = importlib.import_module("openpilot.selfdrive.ui.layouts.settings.bogpilot_visuals")
  except (ImportError, OSError) as e:
    pytest.skip(f"UI stack unavailable here: {type(e).__name__}")
  assert US.TOGGLE_KEY in bv.APPEARANCE_KEYS
