# comma 3 (tici): launcher NVMe mount and overlay swap — divergences

References: comma openpilot release-tici `551d0884` (MIT): stock AGNOS 12.8 `/etc/fstab` line
`/dev/nvme0n1 /data/media auto discard,nosuid,nodev,nofail,x-systemd.device-timeout=5s 0 0`, and `selfdrived.py` lines
125-130 (loggerd ignored on tici when an NVMe drive is expected). Behaviour of the mount (wait for the device, mount on
the realdata directory, comma:comma 755) is documented in dragonpilot `launch_chffrplus.sh` `mount_nvme`; that code was
read for behaviour only and is not copied. The shell below is new. Divergence from `bogpilot-tesla-fix`, whose launcher
has no NVMe step and, in the overlay swap, runs the previous tree's `agnos.py`. Index entry for `DIVERGENCES_C3.md`.

## Why
- The 18.4 userspace dropped the NVMe fstab line (and `/data/media` creation), so nothing mounts the drive. Drive logs
  would go to internal storage and can fill it.
- The overlay swap ran `<old tree>/agnos.py --verify <incoming>/system/hardware/tici/agnos.json` and rebooted on success
  whenever the incoming `agnos.json` was not the symlink (a release from before the `openpilot/` move). On a branch that
  ships one composed manifest this could swap to and flash a manifest it did not compose.

## Ours
- `launch_env.sh` `c3_mount_nvme [device] [mount_point] [wait_seconds]`, defaults `/dev/nvme0n1p1`,
  `/data/media/0/realdata`, 10 s:
  - waits up to the limit for the block device; if it never appears, says so and returns;
  - if the mount point is not already a mount point, creates it and runs
    `sudo mount -o discard,nosuid,nodev <device> <mount_point>` (stock options, no `-t`, no `nofail`);
  - if mounted afterwards, `sudo chown comma:comma` and `sudo chmod 755` on the mount point only;
  - always returns 0, so boot continues; a failed mount or a partition with no recognised filesystem leaves logging on
    internal storage and says "it was not formatted".
- Partition 1 on the realdata directory, not the whole disk on `/data/media` as stock 12.8 mounted it. Other
  `/data/media` content (offline maps, screen recordings) stays on internal storage.
- The launcher calls it inside the `/AGNOS` block, after `agnos_init` (so `abctl --set_success` and any AGNOS update keep
  their place) and before the manager. The comma 3 gate stays the first statement after the environment.
- Nothing in the launcher formats, partitions, discards or wipes the drive, and nothing writes to `/persist`; the only
  privileged commands are `mount`, `chown` and `chmod`, on the mount point.
- Overlay swap: the previous tree's AGNOS verify and its reboot are removed. `agnos_init` is the only AGNOS step.

## Not done here
- The `loggerd` crash after an NVMe dropout is handled in `selfdrived`, not in the launcher: see the next section.
- Drive health checks and any repair or format of a drive. A drive that will not mount is left alone.
- Proving the mount on a real comma 3 (device node name, filesystem, mount point permissions) needs a device.

## selfdrived: a loggerd crash on a comma 3 with NVMe
Credit: comma openpilot release-tici `551d0884` (MIT), `selfdrive/selfdrived/selfdrived.py` lines 125-130 and the
alert check at lines 297-303. Matches stock comma 3 behaviour.
- Why: some comma 3 units with an NVMe drive see the drive drop out mid-drive, and loggerd then crashes on write. Stock
  does not raise the process alert for that one crash, so a logging fault does not end the drive.
- Ours: `nvme_expected()` is stock's condition, `/dev/nvme0n1` exists or `/persist/comma/living-in-the-moment` is not a
  file. `tici_ignored_processes()` returns `{loggerd}` only when the device type is `tici` and NVMe is expected, as
  stock does; on every other device, or without NVMe, it is empty. In `update_events` the set of stopped processes and
  its `process_not_running` log are unchanged (a loggerd crash is still logged); only the `processNotRunning` event,
  and the driver alert flag that follows it, leave out the ignored set. As in stock, with only loggerd down the other
  checks in that branch (camera health) still run.
- Every other process crash, including loggerd together with another process, still raises the alert. The existing
  brand rules (helper daemons, the AP1 GPS daemon) are unchanged. A partially built selfdrived ignores nothing.
- Test: `tools/bogpilot/tests/test_c3_loggerd_nvme.py`.
