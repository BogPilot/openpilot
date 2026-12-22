# Going back to stock on a comma 3

This returns a comma 3 running this branch (AGNOS 18.4 with the 12.8 abl/boot)
to stock: AGNOS 12.8 with openpilot from `commaai/openpilot` release-tici
(v0.10.0). It is also the way out of a device that no longer boots.

**It erases the device.** Everything on `/data` (settings, routes, SSH keys,
installed software) is gone afterwards. Copy anything you want to keep first, if
the device still boots.

## Supported way: flash.comma.ai

These steps are comma's, from https://flash.comma.ai/ and
https://comma.ai/support/flash-your-comma. If they ever differ from what
flash.comma.ai shows, follow flash.comma.ai.

You need:
- A computer with your web browser (one that supports WebUSB) on Windows, macOS,
  Linux or Android.
- A good USB-C data cable. **Not** the cable that came with the comma device;
  that one is not a standard USB-C cable. A USB 3 cable is faster.
- A second USB-C cable and a charger to power the device.

Steps (comma 3 / 3X, as shown on flash.comma.ai):
1. Open https://flash.comma.ai/ and pick the comma 3/3X.
2. Windows only: install the USB driver with Zadig as the site shows (vendor ID
   `05C6`, product ID `9008`).
3. Unplug the device.
4. Wait for the light on the back to turn fully off.
5. Connect **port 1** to the computer.
6. Connect **port 2** to the computer or a power brick.
7. Linux only: the site asks you to unbind the device from the `qcserial` driver
   with a command it shows.
8. Click to start, then pick the device whose name starts with `QUSB_BULK`.
9. Leave it plugged in until it finishes. The screen stays blank the whole time;
   that is normal. It can take 30 minutes or more.
10. When it is done, finish setup on the device and install stock openpilot.

What it does (from comma's flash tool source, github.com/commaai/flash at
`74af1c034273cbb294a095a1b3b5a42070a680bf`):
- Detects the device type over USB; a comma 3 gets the release-tici manifest
  (`src/config.js`, `src/utils/manager.js` lines 250-258), i.e. AGNOS 12.8.
- Erases all six storage LUNs except the partition tables and `persist`
  (`manager.js` lines 340-375), so `/data` is wiped.
- Writes every A/B partition to **both** slots (`manager.js` lines 408-418), sets
  slot A active and reboots.

Because both slots are rewritten with stock 12.8, this also clears any half-done
slot switch.

If it fails: try another cable (low-quality cables are the usual cause), another
USB port without a hub, or another computer. "Fastboot mode" on the screen means
outdated instructions; start again from step 3.

## While the device still boots

There is no tested in-place way back. Installing stock openpilot through setup
on an 18.4 device would have stock 0.10.0 try to install AGNOS 12.8 from 18.4,
and its updater may not show on 18.4. Use flash.comma.ai instead.

Do not switch slots by hand with `abctl --set_active`. On AGNOS 19.9 it was seen
to exit 0 after only half applying, which left a device unbootable until it was
reflashed.

## Not confirmed on a comma 3 yet

- The port, light and button behaviour above is comma's text for "comma 3/3X";
  it has not been tried on a comma 3 running this branch.
- Whether a comma 3 stuck after a half-applied slot switch still shows up as
  `QUSB_BULK` (QDL mode) with the steps above.
- How long a full flash takes on a comma 3.
