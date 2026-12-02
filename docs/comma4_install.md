# Installing BogPilot on a comma 4

> [!WARNING]
> comma 4 support is untested on real hardware. The supported device is the comma 3X.

## AGNOS 19.9 on a fresh comma 4

`bogpilot-tesla` is openpilot 0.11.2 and runs on AGNOS 19.9, the AGNOS version of stock openpilot 0.11.2.
A comma 4 that is new, reset, or freshly flashed may have a newer AGNOS. Over SSH, `cat /VERSION` shows it.

When the AGNOS version is not 19.9, the first start after the install changes AGNOS to 19.9. This is the normal
openpilot AGNOS update, the same one stock openpilot runs when its AGNOS version changes. On a device with a newer
AGNOS it moves AGNOS back to 19.9.

- The update downloads the AGNOS 19.9 system image from comma, so Wi-Fi is needed. This step can take a long time.
- Keep the comma 4 powered and on Wi-Fi until the update finishes. It reboots on its own when done.
- If the update is interrupted, it starts again on the next start.
- After the update, `cat /VERSION` shows 19.9.

Installing a newer stock openpilot later updates AGNOS again in the same way.

## Install steps

1. On the setup screen, connect to Wi-Fi, choose custom software and enter
   `installer.comma.ai/BogPilot/bogpilot-tesla`
2. Wait for the download and the first start, including the AGNOS update above if your device needs it.
3. The BogPilot boot image shows from the boot after BogPilot first starts.

## If the install stops at 10%

A new or freshly flashed comma 4 comes with stock openpilot stored on it. The installer first tries to update that
stored copy to `bogpilot-tesla`, and this can stall at 10%. If the screen stays at 10% for more than 5 minutes:

1. Power cycle the comma 4. Setup starts again.
2. Install stock openpilot (choose the normal openpilot install).
3. In stock openpilot, go to Settings > Software > uninstall openpilot.
4. On the setup screen, install `installer.comma.ai/BogPilot/bogpilot-tesla` again. This time it downloads a clean
   copy.
