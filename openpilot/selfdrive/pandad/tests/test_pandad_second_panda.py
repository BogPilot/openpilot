"""pandad.py and the second panda (AP2/AP2.5 powertrain bus): black panda acceptance, flashing gated on a development
bootstub, the "not used" alert, and that a setup with only the internal panda is untouched. No panda: everything is a fake."""
import json
import os

import pytest

from openpilot.common.basedir import BASEDIR
from openpilot.selfdrive.pandad import pandad

REAL_SHOW = pandad.show_second_panda_alert

INTERNAL = "aa" * 12
BLACK = "bb" * 12
RED = "cc" * 12
WHITE = "dd" * 12

TYPES = {INTERNAL: b"\x09", BLACK: b"\x03", RED: b"\x07", WHITE: b"\x01"}


class FakePanda:
  HW_TYPE_BLACK = b"\x03"
  SUPPORTED_DEVICES = [b"\x07", b"\x09", b"\x0a", b"\xb1", b"\x03"]
  INTERNAL_DEVICES = (b"\x09", b"\x0a")
  usb: list = []
  spi: list = []
  up_to_date_serials: set = set()
  bootstub_serials: set = set()
  bootstub_version = "DEV-cafe0001-DEBUG"
  app_version = "DEV-0000000-c-00000000-DEBUG"
  flash_raises = False
  ignition = False
  log: list = []

  def __init__(self, serial=None, **kwargs):
    self.serial = serial
    FakePanda.log.append(("open", serial))

  def __enter__(self): return self
  def __exit__(self, *a): return False

  @property
  def bootstub(self):
    return self.serial in FakePanda.bootstub_serials

  def get_type(self): return TYPES[self.serial]
  def is_internal(self): return self.serial in FakePanda.spi

  def get_mcu_type(self):
    from panda import McuType
    return McuType.F4 if TYPES[self.serial] == b"\x03" else McuType.H7

  def get_version(self):
    return FakePanda.bootstub_version if self.bootstub else FakePanda.app_version

  def up_to_date(self): return self.serial in FakePanda.up_to_date_serials
  def health(self): return {"ignition_line": FakePanda.ignition, "ignition_can": False}

  def reset(self, enter_bootstub=False, enter_bootloader=False, reconnect=True):
    FakePanda.log.append(("reset", self.serial, enter_bootstub, enter_bootloader))
    assert not enter_bootloader, "the ST bootloader (DFU) must never be used for a second panda"
    if enter_bootstub:
      FakePanda.bootstub_serials.add(self.serial)
    else:
      FakePanda.bootstub_serials.discard(self.serial)

  def flash(self):
    FakePanda.log.append(("flash", self.serial))
    assert self.bootstub
    assert is_dev_bootstub_now(), "never written over a release bootstub"
    if FakePanda.flash_raises:
      raise IOError("usb write failed")
    FakePanda.bootstub_serials.discard(self.serial)
    FakePanda.up_to_date_serials.add(self.serial)

  def recover(self, *a, **k):
    raise AssertionError("recover rewrites the bootstub and must never be used")

  @classmethod
  def spi_list(cls): return list(cls.spi)
  @classmethod
  def usb_list(cls): return list(cls.usb)


def is_dev_bootstub_now():
  return FakePanda.bootstub_version.endswith("-DEBUG")


class NoDFU:
  def __init__(self, *a, **k):
    raise AssertionError("DFU must never be used for a second panda")


@pytest.fixture(autouse=True)
def fake(monkeypatch):
  FakePanda.usb, FakePanda.spi = [], [INTERNAL]
  FakePanda.up_to_date_serials, FakePanda.bootstub_serials = {INTERNAL}, set()
  FakePanda.bootstub_version, FakePanda.ignition, FakePanda.log = "DEV-cafe0001-DEBUG", False, []
  FakePanda.app_version, FakePanda.flash_raises = "DEV-0000000-c-00000000-DEBUG", False
  alerts = []
  monkeypatch.setattr(pandad, "Panda", FakePanda)
  monkeypatch.setattr(pandad, "ExternalPanda", FakePanda)
  monkeypatch.setattr(pandad, "PandaDFU", NoDFU)
  monkeypatch.setattr(pandad, "_second_alert_shown", False)
  monkeypatch.setattr(pandad.os.path, "isfile", lambda p: True)

  def fake_set(show, reason=""):
    alerts.append((show, reason))
    pandad._second_alert_shown = show
  monkeypatch.setattr(pandad, "show_second_panda_alert", fake_set)
  return alerts


def flashed():
  return [e for e in FakePanda.log if e[0] == "flash"]


def test_flashing_is_on_with_one_try_per_start():
  assert pandad.SECOND_PANDA_AUTO_FLASH is True
  assert pandad.SECOND_PANDA_FLASH_TRIES == 1


def test_only_the_internal_panda_changes_nothing(fake):
  statuses, tries = pandad.check_second_pandas(1)
  assert statuses == [] and tries == 1
  assert FakePanda.log == [] and fake == [(False, "")]   # nothing opened; alert hide is a no-op unless shown (below)


def test_alert_is_only_removed_after_this_process_showed_it(monkeypatch):
  calls = []
  import openpilot.selfdrive.selfdrived.alertmanager as am
  monkeypatch.setattr(am, "set_offroad_alert", lambda alert, show, extra_text=None: calls.append((alert, show, extra_text)))
  monkeypatch.setattr(pandad, "_second_alert_shown", False)
  REAL_SHOW(False)
  assert calls == []
  REAL_SHOW(True, "why")
  REAL_SHOW(False)
  assert calls == [(pandad.SECOND_PANDA_ALERT, True, "why"), (pandad.SECOND_PANDA_ALERT, False, None)]


def test_up_to_date_black_panda_is_used_without_alert(fake):
  FakePanda.usb = [BLACK]
  FakePanda.up_to_date_serials.add(BLACK)
  statuses, _ = pandad.check_second_pandas(1)
  assert statuses[0]["action"] == "use" and statuses[0]["black_panda"]
  assert flashed() == [] and fake[-1][0] is False


def test_out_of_date_black_panda_is_never_flashed_with_the_switch_off(fake):
  FakePanda.usb = [BLACK]
  statuses, tries = pandad.check_second_pandas(1, auto_flash=False)
  assert statuses[0]["state"] == pandad.SP_OUT_OF_DATE and statuses[0]["action"] == "alert"
  assert flashed() == [] and tries == 1
  assert not any(e[0] == "reset" for e in FakePanda.log)
  assert fake[-1] == (True, pandad.SECOND_PANDA_REASONS[pandad.SP_OUT_OF_DATE])


def test_dev_bootstub_and_wrong_firmware_flashes_once_by_default(fake):
  FakePanda.usb = [BLACK]
  statuses, tries = pandad.check_second_pandas(pandad.SECOND_PANDA_FLASH_TRIES)
  assert flashed() == [("flash", BLACK)] and tries == 0
  assert statuses[0]["action"] == "use" and statuses[0]["bootstub_kind"] == pandad.BS_DEVELOPMENT
  assert not any(e[0] == "reset" and e[3] for e in FakePanda.log)          # never the ST bootloader / DFU
  # the same start never tries again, even if the panda were out of date again
  FakePanda.up_to_date_serials.discard(BLACK)
  statuses, tries = pandad.check_second_pandas(tries)
  assert flashed() == [("flash", BLACK)] and statuses[0]["action"] == "alert"


def test_retail_release_bootstub_is_never_flashed_and_alert_says_why(fake):
  FakePanda.usb = [BLACK]
  FakePanda.app_version = "v1.7.3-abcdef12-RELEASE"
  FakePanda.bootstub_version = "v1.7.3-abcdef12-RELEASE"
  statuses, tries = pandad.check_second_pandas(1)
  assert flashed() == [] and tries == 1
  assert not any(e[0] == "reset" for e in FakePanda.log)                   # decided read only: not even a reset
  assert statuses[0]["state"] == pandad.SP_NEEDS_DEV_BOOTSTUB and statuses[0]["action"] == "alert"
  assert fake[-1] == (True, pandad.SECOND_PANDA_REASONS[pandad.SP_NEEDS_DEV_BOOTSTUB])
  assert "development bootloader" in fake[-1][1]


def test_bootstub_only_retail_panda_is_never_flashed(fake):
  FakePanda.usb = [BLACK]
  FakePanda.bootstub_serials = {BLACK}
  FakePanda.bootstub_version = "v1.7.3-abcdef12-RELEASE"
  statuses, _ = pandad.check_second_pandas(1)
  assert flashed() == [] and statuses[0]["state"] == pandad.SP_NEEDS_DEV_BOOTSTUB


def test_unknown_app_version_counts_as_not_development(fake):
  FakePanda.usb = [BLACK]
  FakePanda.app_version = "weird"
  statuses, _ = pandad.check_second_pandas(1)
  assert flashed() == [] and statuses[0]["bootstub_kind"] == pandad.BS_UNKNOWN
  assert statuses[0]["state"] == pandad.SP_NEEDS_DEV_BOOTSTUB


def test_matching_firmware_is_never_flashed(fake):
  FakePanda.usb = [BLACK]
  FakePanda.up_to_date_serials.add(BLACK)
  statuses, tries = pandad.check_second_pandas(1)
  assert flashed() == [] and tries == 1 and statuses[0]["action"] == "use"
  assert not any(e[0] == "reset" for e in FakePanda.log)


def test_flash_failure_shows_alert_and_car_keeps_its_cruise(fake):
  FakePanda.usb = [BLACK]
  FakePanda.flash_raises = True
  statuses, tries = pandad.check_second_pandas(1)
  assert flashed() == [("flash", BLACK)] and tries == 0
  assert statuses[0]["state"] == pandad.SP_FLASH_FAILED and statuses[0]["action"] == "alert"
  assert fake[-1] == (True, pandad.SECOND_PANDA_REASONS[pandad.SP_FLASH_FAILED])


def test_bootstub_recheck_stops_a_write_even_if_the_app_said_debug(fake):
  # a running -DEBUG app with a bootstub that, read directly, is not -DEBUG: nothing is written
  FakePanda.usb = [BLACK]
  FakePanda.bootstub_version = "v1.7.3-abcdef12-RELEASE"
  statuses, tries = pandad.check_second_pandas(1)
  assert flashed() == [] and tries == 0
  assert ("reset", BLACK, False, False) in FakePanda.log
  assert statuses[0]["state"] == pandad.SP_NEEDS_DEV_BOOTSTUB


def test_switch_on_flashes_through_the_development_bootstub_only(fake):
  FakePanda.usb = [BLACK]
  statuses, tries = pandad.check_second_pandas(1, auto_flash=True)
  assert flashed() == [("flash", BLACK)] and tries == 0
  assert statuses[0]["action"] == "use" and fake[-1][0] is False


@pytest.mark.parametrize("ignition", [True, None])
def test_switch_on_never_flashes_with_the_car_on_or_unknown(fake, monkeypatch, ignition):
  FakePanda.usb = [BLACK]
  monkeypatch.setattr(pandad, "internal_ignition_on", lambda: ignition)
  statuses, tries = pandad.check_second_pandas(1, auto_flash=True)
  assert flashed() == [] and tries == 1 and statuses[0]["action"] == "alert"


def test_switch_on_tries_are_limited(fake):
  FakePanda.usb = [BLACK]
  statuses, tries = pandad.check_second_pandas(0, auto_flash=True)
  assert flashed() == [] and statuses[0]["action"] == "alert" and tries == 0


def test_bootstub_only_black_panda_with_development_bootstub_gets_its_app(fake):
  FakePanda.usb = [BLACK]
  FakePanda.bootstub_serials = {BLACK}
  statuses, _ = pandad.check_second_pandas(1)
  assert flashed() == [("flash", BLACK)] and statuses[0]["action"] == "use"


def test_bootstub_only_black_panda_with_the_switch_off(fake):
  FakePanda.usb = [BLACK]
  FakePanda.bootstub_serials = {BLACK}
  statuses, _ = pandad.check_second_pandas(1, auto_flash=False)
  assert statuses[0]["state"] == pandad.SP_BOOTSTUB and statuses[0]["action"] == "alert" and flashed() == []


def test_missing_firmware_file_is_reported_never_flashed(fake, monkeypatch):
  FakePanda.usb = [BLACK]
  monkeypatch.setattr(pandad.os.path, "isfile", lambda p: False)
  statuses, _ = pandad.check_second_pandas(1, auto_flash=True)
  assert statuses[0]["state"] == pandad.SP_NO_FIRMWARE and flashed() == []


def test_external_h7_with_dev_bootstub_and_wrong_firmware_is_flashed_like_a_black_panda(fake):
  FakePanda.usb = [RED]
  statuses, tries = pandad.check_second_pandas(1)
  assert flashed() == [("flash", RED)] and tries == 0
  assert statuses[0]["action"] == "use" and not statuses[0]["black_panda"] and statuses[0]["flashable"]
  assert not any(e[0] == "reset" and e[3] for e in FakePanda.log)          # never the ST bootloader / DFU
  assert fake[-1][0] is False


def test_external_h7_with_retail_release_bootstub_is_never_flashed(fake):
  FakePanda.usb = [RED]
  FakePanda.app_version = "v1.7.3-abcdef12-RELEASE"
  FakePanda.bootstub_version = "v1.7.3-abcdef12-RELEASE"
  statuses, tries = pandad.check_second_pandas(1)
  assert flashed() == [] and tries == 1
  assert statuses[0]["state"] == pandad.SP_NEEDS_DEV_BOOTSTUB and statuses[0]["action"] == "alert"


def test_external_h7_never_flashed_with_the_car_on_or_the_switch_off(fake, monkeypatch):
  FakePanda.usb = [RED]
  statuses, _ = pandad.check_second_pandas(1, auto_flash=False)
  assert flashed() == [] and statuses[0]["action"] == "alert"
  monkeypatch.setattr(pandad, "internal_ignition_on", lambda: True)
  statuses, _ = pandad.check_second_pandas(1)
  assert flashed() == [] and statuses[0]["action"] == "alert"


def test_external_h7_bootstub_recheck_stops_a_write(fake):
  FakePanda.usb = [RED]
  FakePanda.bootstub_version = "v1.7.3-abcdef12-RELEASE"
  statuses, _ = pandad.check_second_pandas(1)
  assert flashed() == [] and statuses[0]["state"] == pandad.SP_NEEDS_DEV_BOOTSTUB


def test_external_h7_up_to_date_is_used_without_flashing(fake):
  FakePanda.usb = [RED]
  FakePanda.up_to_date_serials.add(RED)
  statuses, tries = pandad.check_second_pandas(1)
  assert flashed() == [] and tries == 1 and statuses[0]["action"] == "use"


def test_unsupported_old_panda_is_reported(fake):
  FakePanda.usb = [WHITE]
  statuses, _ = pandad.check_second_pandas(1, auto_flash=True)
  assert statuses[0]["state"] == pandad.SP_UNSUPPORTED and flashed() == []


def test_development_bootstub_check():
  assert pandad.is_development_bootstub("DEV-15c229fa-c-98393bba-DEBUG")
  assert pandad.is_development_bootstub("v1.7.3-abcdef12-DEBUG\n")
  for v in ("v1.7.3-abcdef12-RELEASE", "", "unknown", None):
    assert not pandad.is_development_bootstub(v)


def test_alert_is_defined_like_the_other_offroad_alerts():
  with open(os.path.join(BASEDIR, "openpilot/selfdrive/selfdrived/alerts_offroad.json")) as f:
    alert = json.load(f)[pandad.SECOND_PANDA_ALERT]
  assert "%1" in alert["text"] and "cruise control" in alert["text"]
  with open(os.path.join(BASEDIR, "openpilot/common/params_keys.h")) as f:
    assert f'"{pandad.SECOND_PANDA_ALERT}", {{CLEAR_ON_MANAGER_START, JSON}}' in f.read()


def test_pandad_cc_accepts_a_black_panda_only_as_the_second_panda():
  with open(os.path.join(BASEDIR, "openpilot/selfdrive/pandad/pandad.cc")) as f:
    src = f.read()
  supported = src[src.index("static bool is_supported_extra_panda"):src.index("Panda *connect(")]
  assert "BLACK_PANDA" in supported
  assert "bus_offset == 0 && panda->hw_type == cereal::PandaState::PandaType::BLACK_PANDA" in src
  assert "!panda->is_internal() && panda->hw_type != cereal::PandaState::PandaType::BLACK_PANDA" in src

