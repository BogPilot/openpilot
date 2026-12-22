# bogpilot-tesla-c3 beta testing on a comma 3

This guide is for beta testers with a comma 3 (device tree model `comma tici`). It is not for the comma 3X or the
comma 4. You are always responsible for driving: keep your hands on the wheel and your eyes on the road, and be ready
to take over at any time.

What this branch does on first start: it checks that the device is a comma 3, then updates AGNOS from the version it
is on to this branch's AGNOS (18.4 userspace with the comma 3's 12.8 boot and bootloader), then starts BogPilot. It
starts from any AGNOS that boots: an older one (stock 12.8, or an earlier 12.x, 10.x or 9.x) is moved forward, and a newer
one (19.9, 20.x) is downgraded to the same set. Stock openpilot 0.10.0 on AGNOS 12.8 is still the best-known start, and
a start from a newer AGNOS is unverified on comma 3 hardware. If the new AGNOS does not boot and
the device falls back, every new swap is refused until that attempt is cleared (see `docs/tici/AGNOS_C3.md`, rule
3a, and "If the AGNOS update holds" below).

Report every time in US Eastern time (ET) and every temperature in degrees Fahrenheit (°F).

## Before you start
1. Check over SSH what `cat /VERSION` prints and write it down. If you want the best-known start, flash stock with
   flash.comma.ai (AGNOS 12.8, openpilot 0.10.0 `release-tici`).
2. Turn on SSH with your own key, and check that you can log in. Every recovery step below needs SSH or a PC.
3. Keep the device on power for the whole install. Have a PC with your web browser ready for flash.comma.ai in case you need to
   go back to stock.

## Install
4. On the setup screen choose Custom Software and enter `https://installer.bogpilot.app/bogpilot-tesla-c3`. If that
   address gives an error, enter `BogPilot/bogpilot-tesla-c3` instead (comma's installer host, which also works on
   AGNOS 12.8; see `docs/tici/INSTALLER.md`).
5. Do not interrupt the AGNOS step. The device shows the AGNOS update progress and reboots by itself. Do not unplug it,
   and do not hold the power button.
   - There is no measured install time for a comma 3 yet, so write down how long it took. If the screen stays on
     the plain background for over 30 minutes, log in over SSH and collect the logs in step 6 before you do
     anything else. openpilot is never started on the wrong AGNOS. The updater is tried again until it succeeds:
     after 5 failed tries it waits 5 minutes between tries, the screen says why and what to do during each wait, and
     `/data/log/agnos_c3_updater_failed_*.log` has the details (see "If the AGNOS update holds" below).
6. Send back, with the ET time you started and the time it finished:
   - `/data/log/agnos_c3_*.log` and `/data/log/bogpilot_c3_refused_*.log` (if any),
   - `/data/bogpilot_installer.log`,
   - `/tmp/launch_log`,
   - the measurement report below.
   Do not send drive logs, videos, your dongle ID, your VIN or locations.

## Measure (no driving needed)
Run the measurement script over SSH. It only reads system files and listens to openpilot's own messages; it writes
nothing but its report in `/data/log` (`c3_measure_<date>_<time>_ET.json` and `.txt`), and the report has no VIN,
no GPS and no dongle ID.

- Boot time: power the device on, log in as soon as SSH answers, and run
  `python3 /data/openpilot/tools/bogpilot/c3_measure.py --wait-ui 300 --seconds 60`.
  `boot to UI` is the time from kernel start until the UI drew its first frame.
- Steady state, parked with the car on (onroad) for at least 5 minutes first:
  `python3 /data/openpilot/tools/bogpilot/c3_measure.py --seconds 120`.

The report has: UI frames per second and frame time (`uiDebug`), model rate, frame drops and execution time
(`modelV2`), camera frame rates, the highest CPU and GPU temperatures in °F (`deviceState`; it flags a GPU at or over
203 °F, the stock comma 3 throttle point), memory use, whether the NVMe drive is mounted, the kernel version, the
model string, `/VERSION`, the boot slot (`abctl --boot_slot`), the list of AGNOS logs, and the count of `arm-smmu`
faults in `dmesg`. Also tell us, by eye: does touch work, is the picture the right way up, and is the brightness
normal.

## Panda USB check (no driving needed)
Run the read-only check in `docs/tici/PANDA_USB_CHECK.md` once after the install (`id comma`, the panda's USB node
permissions and pandad's startup line) and send its output with the ET time.

## If the screen is black or wrong
Log in over SSH and send the output of these, with the ET time:
- `journalctl -u magic --no-pager | tail -50` (the display broker on this AGNOS)
- `cat /proc/bus/input/devices` (touch)
- `cat /sys/devices/platform/vendor/vendor:gpio-som-id/som_id` (screen orientation)
- `cat /sys/class/backlight/panel0-backlight/bl_power /sys/class/backlight/panel0-backlight/brightness`
- `dmesg | grep -i arm-smmu`

## If the AGNOS update holds
The device shows a hold screen while it waits between update tries, and the update screen during each try. Take a
photo of it and write down the ET time. The screen names only what you can do without SSH, because SSH cannot be
turned on before the install reaches the menu:
- "AGNOS update stopped" (a swap was already tried): every new swap is refused until that attempt is cleared, a reboot
  or power-cycle does not clear this, and the way back is flash.comma.ai from a computer with your web browser.
- "AGNOS update did not finish" (no swap was tried): the update is tried again by itself every few minutes, so keep the
  device powered and connected; a power-cycle also runs it again; flash.comma.ai goes back to stock instead.

On some AGNOS versions the screen cannot be drawn (it needs pyray, or PyQt5 when pyray is missing; stock AGNOS 12.8 has
pyray and no PyQt5, so it uses pyray, as comma's own setup screen does) and stays on the stock "Update failed"
screen or the plain background; then the steps below still apply. The full hold message is also in the logs
(`/tmp/launch_log` and `/data/log/agnos_c3_updater_failed_*.log`). If you already had SSH on, send the logs in step 6
first. Details, including the steps that need SSH:
- If `/data/log/agnos_c3_swap_attempted` exists, a swap to the new AGNOS was already tried and the device fell back.
  The swap stays refused, also after a reboot or power-cycle; the device keeps trying every 5 minutes, and each try is
  refused while the file exists. The three ways out:
  1. Only if SSH was already on: read the run logs in `/data/log` (`agnos_c3_*.log`) first, then remove
     `/data/log/agnos_c3_swap_attempted` by hand. The next try (at most 5 minutes later) or a reboot then makes one
     more attempt, so only do it once the logs show why the last one failed.
  2. A factory reset, which wipes `/data` and the record with it (only from a menu, which this hold does not reach).
  3. flash.comma.ai back to stock (see "Going back to stock" below).
- If that file does not exist, no swap was tried: the device tries again every 5 minutes, and a power-cycle runs the
  update again at once.

## Going back to stock
Use flash.comma.ai from a PC with your web browser. It writes stock AGNOS 12.8 to both slots and erases `/data` (your settings
and logs on the device are lost, so copy the logs above first). Then install stock openpilot as usual. Do not try to
install an older openpilot directly on top of this branch's AGNOS; always start again from a fresh stock flash.
