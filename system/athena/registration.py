#!/usr/bin/env python3
"""BogPilot: offline device identity. This branch never registers with comma or Konik.

openpilot's stock register() blocked boot on a "registering device" screen while it waited for a
modem IMEI and then POSTed to api.commadotai.com (v2/pilotauth). BogPilot sends nothing, so the
device boots with the standard placeholder id UNREGISTERED_DONGLE_ID, which the rest of openpilot
already treats as "no server account": the manager skips athenad and the uploader, and the UI
skips every comma API request, pairing prompt and prime check.
"""
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog
from openpilot.system.hardware import HARDWARE


UNREGISTERED_DONGLE_ID = "UnregisteredDevice"


def is_registered_device() -> bool:
  dongle = Params().get("DongleId", encoding='utf-8')
  return dongle not in (None, UNREGISTERED_DONGLE_ID)


def register(show_spinner=False, register_konik=False) -> str | None:
  """Return UNREGISTERED_DONGLE_ID without any network call, spinner or modem wait.

  show_spinner and register_konik are accepted only so existing callers keep working; both are ignored.
  """
  params = Params()

  try:
    # Local read only (shown on the Device settings page); never sent anywhere.
    params.put("HardwareSerial", HARDWARE.get_serial())
  except Exception:
    cloudlog.exception("could not read hardware serial")

  params.put("DongleId", UNREGISTERED_DONGLE_ID)
  params.put("StockDongleId", UNREGISTERED_DONGLE_ID)
  return UNREGISTERED_DONGLE_ID


if __name__ == "__main__":
  print(register())
