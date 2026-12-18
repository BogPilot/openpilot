# comma 3 beta check: can openpilot reach the panda over USB?

For beta testers with a comma 3 (device tree model `comma tici`) running bogpilot-tesla-c3. The comma 3X and the
comma 4 talk to their panda over SPI, so this check does not apply to them. It only reads; it changes nothing.

## Why
The comma 3's internal panda is a USB device (vendor id `3801`, product `ddcc` when it runs its app, `ddee` in its
bootloader). AGNOS 18.4 has no udev rule for vendor `3801`; it does not need one, and the launch script adds a narrow one anyway. The default rule gives every USB
device node mode `664`, user `root`, group `root`, and the `comma` user that runs openpilot is a member of group
`root`, so openpilot can open the panda. comma's own comma 3 release on AGNOS 12.8 worked the same way. The host tests
check these facts in the 18.4 image (`tools/bogpilot/tests/test_c3_agnos_usb_access.py`); this check confirms them on a
real device.

## Run (over SSH, car on or off, device on power)
1. Who the openpilot user is:
   ```
   id comma
   ```
   Expected: `uid=1000(comma) gid=1000(comma)` and a groups list that includes `0(root)`, for example
   `groups=1000(comma),0(root),4(adm),6(disk),20(dialout),27(sudo),29(audio),44(video),103(netdev),999(systemd-journal),1001(gpio),1002(gpu)`.
   The order of the groups can differ. What matters: `0(root)` is in the list.
2. The panda's USB node and its permissions:
   ```
   for d in /sys/bus/usb/devices/*; do
     [ -f "$d/idVendor" ] || continue
     case "$(cat $d/idVendor):$(cat $d/idProduct)" in
       3801:ddcc|3801:ddee|bbaa:ddcc|bbaa:ddee)
         n=$(printf '/dev/bus/usb/%03d/%03d' "$(cat $d/busnum)" "$(cat $d/devnum)")
         echo "$(cat $d/idVendor):$(cat $d/idProduct) $n"
         stat -c '%a %U:%G %n' "$n";;
     esac
   done
   ```
   Expected (the bus and device numbers differ from device to device and after every reset):
   ```
   3801:ddcc /dev/bus/usb/001/002
   664 root:root /dev/bus/usb/001/002
   ```
   `666 root:root` is also fine: the launch script's rule for the panda ids (see step 4) sets that mode.
   No output at all means no panda was found on USB; say so in your report.
3. What openpilot saw at startup:
   ```
   grep -h 'usb_access\|permission denied' /data/log/swaglog.* | tail -5
   ```
   Expected: a `pandad.usb_access` line with `"state": "ok"`, your uid `1000`, a groups list with `0`, and the node
   with `"mode"` `"0664"` or `"0666"` and `"access": true`. A `permission denied` line means the panda is present but
   openpilot cannot open it (not a missing panda); please report it with the output of step 4. On an AGNOS newer than
   18.4 a `pandad.usb_access_wait` line may also appear: pandad waited up to 15 s for the panda's node to become
   usable (its `result` and `waited_ms` say how it ended); please report it too.
4. The launch rule (written at every boot, gone at the next):
   ```
   cat /run/udev/rules.d/99-panda-usb.rules
   ```
   Expected: five lines, all `MODE="0666"`: `idVendor 3801` with `idProduct ddcc` and with `ddee`, `idVendor bbaa`
   with `ddcc` and with `ddee`, and `idVendor 0483` with `df11`. No file, or
   a line saying the rule was not applied in the launch output, is worth reporting; the panda can still work through
   the 0664 default.

## Send back
The output of the four steps, with the ET time you ran them. The output has no VIN, GPS or dongle ID; do not add any.
