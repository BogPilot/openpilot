# Installing BogPilot on a comma 4

> [!NOTE]
> The comma 4 is confirmed working on the Autopilot 1 Model S. Autopilot 1 Model X and Pre-Autopilot Model S are
> untested on the comma 4. The comma 3X remains the supported device for every car.

## AGNOS 20.8 on a comma 4

`bogpilot-1.0-testing` is BogPilot 1.0 testing, based on openpilot 1.0, and runs on AGNOS 20.8. It is in very early
alpha testing; we highly recommend the openpilot 0.11.2 branches instead (`installer.bogpilot.app/bogpilot-tesla`, or
`installer.bogpilot.app/connect` for the comma connect features).
A comma 4 that already runs another BogPilot branch may be on a different AGNOS. Over SSH, `cat /VERSION` shows it.

When the AGNOS version is not 20.8, the first start after the install changes AGNOS to 20.8. This is the normal
openpilot AGNOS update, the same one stock openpilot runs when its AGNOS version changes.

- The update downloads the AGNOS 20.8 system image, so Wi-Fi is needed. This step can take a long time.
- Keep the comma 4 powered and on Wi-Fi until the update finishes. It reboots on its own when done.
- If the update is interrupted, it starts again on the next start.
- After the update, `cat /VERSION` shows 20.8.

Installing a newer stock openpilot later updates AGNOS again in the same way.

## Install steps

1. On the setup screen, connect to Wi-Fi, choose custom software and enter
   `installer.bogpilot.app/bp1.0-test`
2. Wait for the download and the first start, including the AGNOS update above if your device needs it.
3. The installer sets the BogPilot boot image, so it shows from the first boot after installing.

Other branches use the same host:

| Branch | Install URL |
|---|---|
| `bogpilot-1.0-testing` (this branch, BogPilot 1.0 testing) | `installer.bogpilot.app/bp1.0-test` |
| `bogpilot-tesla` (release, recommended) | `installer.bogpilot.app/bogpilot-tesla` |
| `bogpilot-tesla-alpha` (alpha, new fixes land here first) | `installer.bogpilot.app/bogpilot-tesla-alpha` |
| `bogpilot-tesla-connect` (comma connect features) | `installer.bogpilot.app/connect` or `installer.bogpilot.app/bogpilot-tesla-connect` |

## If the install stops at 10%

A new or freshly flashed comma 4 comes with stock openpilot stored on it. The installer first tries to update that
stored copy to `bogpilot-1.0-testing`. A stalled download is stopped after 60 s and tried again (up to 3 times), and if
updating the stored copy fails, the installer downloads a clean copy on its own. A failed install shows the reason
on the screen and returns to setup. If the screen still stays at 10% for more than 5 minutes:

1. Power cycle the comma 4. Setup starts again.
2. Install stock openpilot (choose the normal openpilot install).
3. In stock openpilot, go to Settings > Software > uninstall openpilot.
4. On the setup screen, install `installer.bogpilot.app/bp1.0-test` again. This time it downloads a clean
   copy.
