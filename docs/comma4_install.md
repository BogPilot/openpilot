# Installing BogPilot on a comma 4

> [!NOTE]
> The comma 4 is confirmed working on the Autopilot 1 Model S. Autopilot 1 Model X and Pre-Autopilot Model S are
> untested on the comma 4. The comma 3X remains the supported device for every car.

## AGNOS 19.9 on a fresh comma 4

`bogpilot-tesla` is openpilot 0.11.2 and runs on AGNOS 19.9, the AGNOS version of stock openpilot 0.11.2.
A comma 4 that is new, reset, or freshly flashed may have a newer AGNOS. Over SSH, `cat /VERSION` shows it.

When the AGNOS version is not 19.9, the first start after the install changes AGNOS to 19.9. This is the normal
openpilot AGNOS update, the same one stock openpilot runs when its AGNOS version changes. On a device with a newer
AGNOS it moves AGNOS back to 19.9. A comma 4 on AGNOS 20.8 is downgraded to AGNOS 19.9
automatically this way during installation, so AGNOS 19.9 does not need to be installed first. On AGNOS 20.x the
update shows the BogPilot progress screen while it downloads and writes AGNOS 19.9.

- The update downloads the AGNOS 19.9 system image from comma, so Wi-Fi is needed. This step can take a long time.
- Keep the comma 4 powered and on Wi-Fi until the update finishes. It reboots on its own when done.
- If the update is interrupted, it starts again on the next start.
- After the update, `cat /VERSION` shows 19.9.

Installing a newer stock openpilot later updates AGNOS again in the same way.

## Install steps

1. On the setup screen, connect to Wi-Fi, choose custom software and enter
   `installer.bogpilot.app/bogpilot-tesla`
2. Wait for the download and the first start, including the AGNOS update above if your device needs it.
3. The installer sets the BogPilot boot image, so it shows from the first boot after installing.

Testing branches use the same host:

| Branch | Install URL |
|---|---|
| `bogpilot-tesla` (release) | `installer.bogpilot.app/bogpilot-tesla` |
| `bogpilot-tesla-alpha` (alpha, new fixes land here first) | `installer.bogpilot.app/bogpilot-tesla-alpha` |
| `bogpilot-tesla-connect` (comma connect features) | `installer.bogpilot.app/connect` or `installer.bogpilot.app/bogpilot-tesla-connect` |
| `bogpilot-1.0-testing` (BogPilot 1.0 testing, openpilot 1.0, AGNOS 20.8) | `installer.bogpilot.app/bp1.0-test` |

## If the install stops at 10%

A new or freshly flashed comma 4 comes with stock openpilot stored on it. The installer first tries to update that
stored copy to `bogpilot-tesla`. A stalled download is stopped after 60 s and tried again (up to 3 times), and if
updating the stored copy fails, the installer downloads a clean copy on its own. A failed install shows the reason
on the screen and returns to setup. If the screen still stays at 10% for more than 5 minutes:

1. Power cycle the comma 4. Setup starts again.
2. Install stock openpilot (choose the normal openpilot install).
3. In stock openpilot, go to Settings > Software > uninstall openpilot.
4. On the setup screen, install `installer.bogpilot.app/bogpilot-tesla` again. This time it downloads a clean
   copy.
