# comma 3 (tici): launcher NVMe mount and overlay swap — divergences

References: comma openpilot release-tici `551d0884` (MIT): stock AGNOS 12.8 `/etc/fstab` line
`/dev/nvme0n1 /data/media auto discard,nosuid,nodev,nofail,x-systemd.device-timeout=5s 0 0`, and `selfdrived.py` lines
125-130 (loggerd ignored on tici when an NVMe drive is expected). The mount waits for the device, mounts it on
the realdata directory as comma:comma 755, with the stock fstab options above. The shell below is new. Divergence from `bogpilot-tesla-fix`, whose launcher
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
  - with no device argument (the launcher call) or with `/dev/nvme0n1p1`, mounts partition 1 when it exists; while
    partition 1 is absent and `/dev/nvme0n1` holds ext4 with no partition table (checked with
    `sudo blkid -o value -s TYPE` and `-s PTTYPE`, read-only), mounts the whole disk `/dev/nvme0n1` at once, without waiting
    out the limit. Stock AGNOS 12.6/12.8 formatted the comma 3 NVMe drive as whole-disk ext4. A whole disk that is not
    ext4, or that has a partition table, is never mounted; the wait continues for partition 1 and then gives up. Any
    other device argument is used as given;
  - if the mount point is not already a mount point, creates it and runs
    `sudo mount -o discard,nosuid,nodev <device> <mount_point>` (stock options, no `-t`, no `nofail`);
  - if mounted afterwards, `sudo chown comma:comma` and `sudo chmod 755` on the mount point only;
  - always returns 0, so boot continues; a failed mount or a partition with no recognised filesystem leaves logging on
    internal storage and says "it was not formatted".
- The filesystem on the realdata directory, not on `/data/media` as stock 12.8 mounted the whole disk there.
  Partition 1 is preferred; the whole disk is used only when there is no partition 1 and it is ext4. Other
  `/data/media` content (offline maps, screen recordings) stays on internal storage.
- The launcher calls it inside the `/AGNOS` block, after `agnos_init` (so `abctl --set_success` and any AGNOS update keep
  their place) and before the manager. The comma 3 gate stays the first statement after the environment.
- Nothing in the launcher formats, partitions, discards or wipes the drive, and nothing writes to `/persist`; the only
  privileged commands are `mount`, `chown` and `chmod`, on the mount point.
- Overlay swap: the previous tree's AGNOS verify and its reboot are removed. `agnos_init` is the only AGNOS step.

## Not done here
- The `loggerd` crash after an NVMe dropout is not handled in the launcher or in `selfdrived`: the manager moves
  recording to internal storage, see `DIVERGENCES_C3.md`, "Recording storage: internal fallback when the NVMe drive fails".
- Drive health checks and any repair or format of a drive. A drive that will not mount is left alone.
- Proving the mount on a real comma 3 (device node name, filesystem, mount point permissions) needs a device.

## selfdrived: a loggerd crash on a comma 3 with NVMe
Removed. An earlier version of this branch copied comma's comma 3 release, which raised no process alert for a `loggerd`
crash on a comma 3 with NVMe. Current comma openpilot has no such exception and neither does this branch: a dead
`loggerd` raises `processNotRunning`. Recording after an NVMe failure is handled by the manager's storage fallback, see
`DIVERGENCES_C3.md`, "Recording storage: internal fallback when the NVMe drive fails".
