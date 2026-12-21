"""pandad.py with more than one panda attached: only the internal panda is checked or flashed. No panda needed."""
import pytest

from openpilot.selfdrive.pandad import pandad

INTERNAL = "aa" * 12
EXTERNAL = "bb" * 12


class FakePanda:
  """Records which serial it is opened with and everything done to it."""
  opened: list = []
  flashed: list = []
  usb: list = []
  spi: list = []
  up_to_date_serials: set = set()
  bootstub = False

  def __init__(self, serial=None, **kwargs):
    self.serial = serial
    FakePanda.opened.append(serial)

  def __enter__(self):
    return self

  def __exit__(self, *a):
    return False

  def get_version(self):
    return "DEV-cafe0001-DEBUG"

  def get_type(self):
    return b"\x09"

  def up_to_date(self):
    return self.serial in FakePanda.up_to_date_serials

  def flash(self):
    FakePanda.flashed.append(self.serial)

  @classmethod
  def spi_list(cls):
    return list(cls.spi)

  @classmethod
  def usb_list(cls):
    return list(cls.usb)

  @staticmethod
  def wait_for_panda(serial, timeout):
    serials = FakePanda.usb + FakePanda.spi      # Panda.list(): USB pandas come first
    return serial in serials if serial is not None else bool(serials)


@pytest.fixture(autouse=True)
def fake(monkeypatch, tmp_path):
  from pathlib import Path

  from opendbc.car.tesla_ap1.preap import params as pp
  monkeypatch.setattr(pp, "_params_dir", Path(tmp_path))
  FakePanda.opened, FakePanda.flashed = [], []
  FakePanda.usb, FakePanda.spi, FakePanda.up_to_date_serials = [], [], set()
  monkeypatch.setattr(pandad, "Panda", FakePanda)
  monkeypatch.setattr(pandad, "ExternalPanda", FakePanda)
  monkeypatch.setattr(pandad.time, "sleep", lambda s: None)
  return FakePanda


def test_internal_serial_is_the_spi_panda_never_the_usb_one(fake):
  fake.usb, fake.spi = [EXTERNAL], [INTERNAL]
  assert pandad.internal_panda_serial() == INTERNAL
  assert pandad.find_internal_panda(timeout=1) == INTERNAL


def test_single_internal_panda_is_checked_by_serial(fake):
  fake.spi = [INTERNAL]
  fake.up_to_date_serials = {INTERNAL}
  assert pandad.panda_ready() is True
  assert fake.opened == [INTERNAL]


def test_external_panda_is_never_the_one_that_is_checked(fake):
  fake.usb, fake.spi = [EXTERNAL], [INTERNAL]
  fake.up_to_date_serials = {INTERNAL}            # the external one is out of date: that must not matter here
  assert pandad.panda_ready() is True
  assert fake.opened == [INTERNAL]
  fake.up_to_date_serials = set()                 # now the internal one is out of date: not ready, and still no external open
  fake.opened.clear()
  assert pandad.panda_ready() is False
  assert fake.opened == [INTERNAL]


def test_only_an_external_panda_is_not_mistaken_for_the_internal_one(fake):
  fake.usb = [EXTERNAL]
  fake.up_to_date_serials = {EXTERNAL}
  with pytest.raises(RuntimeError):
    pandad.find_internal_panda(timeout=0.2)
  assert pandad.panda_ready() is False
  assert EXTERNAL not in fake.opened


def test_no_external_panda_keeps_the_old_behaviour(fake):
  # a bench machine with no SPI panda, or a test double: serial None, exactly as before
  assert pandad.find_internal_panda(timeout=1) is None


def test_flash_only_touches_the_internal_panda(fake, monkeypatch):
  fake.usb, fake.spi = [EXTERNAL], [INTERNAL]
  monkeypatch.setattr(pandad.HARDWARE, "recover_internal_panda", lambda: None)
  monkeypatch.setattr(pandad.Panda, "wait_for_dfu", staticmethod(lambda serial, timeout: True), raising=False)

  class FakeDFU:
    def __init__(self, *a): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def recover(self, *a, **k): pass

  monkeypatch.setattr(pandad, "PandaDFU", FakeDFU)
  monkeypatch.setattr(pandad, "require_c3_flasher", lambda: None)
  pandad.flash_panda()
  assert fake.flashed == [INTERNAL]
  assert EXTERNAL not in fake.opened


def test_external_report_reads_and_never_flashes(fake):
  fake.usb, fake.spi = [EXTERNAL], [INTERNAL]
  report = pandad.external_panda_report()
  assert len(report) == 1 and report[0].startswith(EXTERNAL) and "out of date, not used" in report[0]
  fake.up_to_date_serials = {EXTERNAL}
  assert "up to date" in pandad.external_panda_report()[0]
  assert fake.flashed == []
  assert INTERNAL not in fake.opened


def test_no_external_panda_means_no_report(fake):
  fake.spi = [INTERNAL]
  assert pandad.external_panda_report() == []
