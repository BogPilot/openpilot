#!/usr/bin/env bash

export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1

# models get lower priority than ui
# - ui is ~5ms
# - modeld is 20ms
# - DM is 10ms
# in order to run ui at 60fps (16.67ms), we need to allow
# it to preempt the model workloads. we have enough
# headroom for this until ui is moved to the CPU.
export QCOM_PRIORITY=12

if [ -z "$AGNOS_VERSION" ]; then
  export AGNOS_VERSION="18.4"
fi

export STAGING_ROOT="/data/safe_staging"

# comma 3 (tici) device gate. This branch runs only on a comma 3: the devicetree model, with trailing
# NULs and whitespace stripped, must be exactly "comma tici". There is no fallback. /AGNOS and /TICI
# exist on every AGNOS device (comma 3X and comma four too), so they are never consulted. Any
# problem reading the file (missing, unreadable, oversized, a missing tool) counts as a refusal.
# Compared as hex so NULs survive the shell. Twin of device_id.py; keep the two in step.
# usage: c3_require_tici [model_path] [log_dir]; returns 1 and writes nothing but a log on refusal.
c3_require_tici() {
  local model_path="${1:-/sys/firmware/devicetree/base/model}"
  local log_dir="${2:-/data/log}"
  local ws='(00|20|09|0a|0b|0c|0d)'
  # "comma tici" = 63 6f 6d 6d 61 20 74 69 63 69
  local re="^${ws}*636f6d6d612074696369${ws}*\$"
  local hex=""

  # at most 257 bytes are read; more than 256 is not a model file
  if [ -f "$model_path" ] && [ -r "$model_path" ]; then
    hex="$(head -c 257 "$model_path" 2>/dev/null | od -An -v -tx1 2>/dev/null | tr -d ' \n' 2>/dev/null)"
  fi
  if [ -n "$hex" ] && [ "${#hex}" -le 512 ] && [[ "$hex" =~ $re ]]; then
    return 0
  fi

  local shown="unreadable or missing"
  [ -n "$hex" ] && shown="model bytes (hex) $hex"
  local msg="unsupported hardware: $shown; this build runs only on a comma 3 (comma tici)"
  echo "$msg" >&2

  # best-effort log, only for the first refusal so a restarting supervisor cannot fill the disk
  local stamp
  stamp="$(date -u +%Y%m%dT%H%M%SZ 2>/dev/null)" || stamp="unknown"
  if mkdir -p "$log_dir" 2>/dev/null; then
    local existing=0 f
    for f in "$log_dir"/bogpilot_c3_refused_*; do
      [ -e "$f" ] && existing=1
    done
    if [ "$existing" = "0" ]; then
      echo "$msg" > "$log_dir/bogpilot_c3_refused_${stamp}.log" 2>/dev/null
    fi
  fi
  return 1
}

# The one AGNOS swap attempt agnos.py records before switching slots (c3_preflight.py SWAP_ATTEMPT_MARKER, keep in step).
C3_SWAP_MARKER="${C3_SWAP_MARKER:-/data/log/agnos_c3_swap_attempted}"

# comma 3 NVMe. The 18.4 userspace dropped the NVMe line stock 12.8 had in /etc/fstab
# (`/dev/nvme0n1 /data/media auto discard,nosuid,nodev,nofail,x-systemd.device-timeout=5s`), so nothing mounts the
# drive and drive logs would fill internal storage. Stock AGNOS 12.6/12.8 formatted the comma 3 NVMe drive as ext4 on
# the whole disk (/dev/nvme0n1, no partition table); a drive partitioned later has the filesystem on partition 1.
# This mounts partition 1 when it exists, otherwise the whole disk when it holds ext4, on the realdata directory
# (not on /data/media), with the same mount options as stock. Clean-room from that fstab line and from the documented
# behaviour: wait a short while for the device, mount it unless it is already mounted, then make the mount point
# comma:comma 755.
# Fail open, boot always continues: a missing drive, a failed mount, a partition without a recognised filesystem or a
# whole disk that is not ext4 leaves logging on internal storage. The only privileged commands are mount, chown and
# chmod on the mount point; the filesystem check reads the whole disk with blkid and writes nothing. Nothing here
# formats, partitions, discards or writes to the drive or to /persist.
# usage: c3_mount_nvme [device] [mount_point] [wait_seconds]; always returns 0. With no device (or the default
# partition 1) the partition / whole-disk choice above is made; any other device is used as given.
c3_nvme_present() { [ -b "$1" ]; }

# True when the whole disk holds an ext4 filesystem and no partition table (read-only probe).
c3_nvme_whole_disk_ext4() {
  [ "$(blkid -o value -s TYPE "$1" 2>/dev/null)" = "ext4" ] || return 1
  [ -z "$(blkid -o value -s PTTYPE "$1" 2>/dev/null)" ]
}

c3_mount_nvme() {
  local req="${1:-}"
  local mnt="${2:-/data/media/0/realdata}"
  local wait_s="${3:-10}"
  local part="/dev/nvme0n1p1"
  local whole="/dev/nvme0n1"
  case "$wait_s" in ''|*[!0-9]*) wait_s=10 ;; esac

  # auto: choose partition 1, or the whole disk when it is ext4 and there is no partition 1
  local auto=0
  if [ -z "$req" ] || [ "$req" = "$part" ]; then
    auto=1
  fi
  local dev="$req"

  local waited=0
  while :; do
    if [ "$auto" = "1" ]; then
      if c3_nvme_present "$part"; then
        dev="$part"
        break
      fi
      # a whole-disk ext4 filesystem has no partitions, so there is nothing to wait for
      if c3_nvme_present "$whole" && c3_nvme_whole_disk_ext4 "$whole"; then
        dev="$whole"
        break
      fi
    elif c3_nvme_present "$dev"; then
      break
    fi
    if [ "$waited" -ge "$wait_s" ]; then
      if [ "$auto" = "1" ]; then
        echo "launch: NVMe $part not present after ${wait_s}s and $whole is not an ext4 whole disk, drive logs stay on internal storage" >&2
      else
        echo "launch: NVMe $dev not present after ${wait_s}s, drive logs stay on internal storage" >&2
      fi
      return 0
    fi
    sleep 1
    waited=$((waited + 1))
  done

  if ! mountpoint -q "$mnt" 2>/dev/null; then
    mkdir -p "$mnt" 2>/dev/null
    if ! sudo mount -o discard,nosuid,nodev "$dev" "$mnt"; then
      echo "launch: NVMe $dev could not be mounted (no recognised filesystem?); it was not formatted" >&2
      return 0
    fi
  fi

  if mountpoint -q "$mnt" 2>/dev/null; then
    sudo chown comma:comma "$mnt"
    sudo chmod 755 "$mnt"
  else
    echo "launch: NVMe $dev is not mounted on $mnt, drive logs stay on internal storage" >&2
  fi
  return 0
}

# comma 3 panda USB permission rule. The panda's USB node has to be readable and writable by the comma user. Stock
# AGNOS 12.8 and 18.4 already give that (udev's default node mode 664 for group root, and comma is in group root), and
# AGNOS without udev creates the node the same way, so on those this step changes nothing that matters. On an image
# whose node is tighter it is what lets pandad open the panda. It writes one rule file on the run tmpfs (gone at
# the next boot, nothing persistent is touched) that sets mode 0666 for exactly the two comma 3 panda USB ids, vendor
# 3801 with product ddcc (app) and ddee (bootloader), asks udev to reload its rules, and re-applies them to those two
# ids only. Fail open, boot always continues: no udevadm (an image without udev), a rule already in place with the same
# content, or any failing step is logged and skipped.
# The same mode is set for the older panda vendor id bbaa (app ddcc, bootloader ddee) and for the panda in the ST
# bootloader (0483:df11), so a panda on older firmware and a panda being reflashed can be opened as well.
# What runs as root, each bounded to 5 s and each with fixed arguments: mkdir -p of the rules directory, install of the
# rule file into it, udevadm control --reload-rules, and udevadm trigger limited to those five ids. No shell, no chmod.
# usage: c3_panda_usb_rule [rules_dir]; always returns 0.
C3_PANDA_USB_IDS="3801:ddcc 3801:ddee bbaa:ddcc bbaa:ddee 0483:df11"

c3_bounded() {
  if command -v timeout >/dev/null 2>&1; then timeout -k 1 5 "$@"; else "$@"; fi
}

c3_panda_usb_rule() {
  local dir="${1:-/run/udev/rules.d}"
  local rule="$dir/99-panda-usb.rules"
  local want="" id tmp

  if ! command -v udevadm >/dev/null 2>&1; then
    echo "launch: no udevadm, panda USB rule skipped" >&2
    return 0
  fi
  for id in $C3_PANDA_USB_IDS; do
    want="${want:+$want$'\n'}SUBSYSTEM==\"usb\", ATTRS{idVendor}==\"${id%%:*}\", ATTRS{idProduct}==\"${id##*:}\", MODE=\"0666\""
  done
  if [ -f "$rule" ] && [ "$(cat "$rule" 2>/dev/null)" = "$want" ]; then
    echo "launch: panda USB rule already in place" >&2
    return 0
  fi

  tmp="$(mktemp 2>/dev/null)" || { echo "launch: panda USB rule not applied (no temp file); startup continues" >&2; return 0; }
  printf '%s\n' "$want" > "$tmp"
  if ! c3_bounded sudo -n mkdir -p "$dir" || ! c3_bounded sudo -n install -m 0644 "$tmp" "$rule"; then
    echo "launch: panda USB rule not applied (could not write $rule); startup continues" >&2
    rm -f "$tmp"
    return 0
  fi
  rm -f "$tmp"
  if ! c3_bounded sudo -n udevadm control --reload-rules; then
    echo "launch: panda USB rule written but udev did not reload; startup continues" >&2
    return 0
  fi
  for id in $C3_PANDA_USB_IDS; do
    c3_bounded sudo -n udevadm trigger --subsystem-match=usb --attr-match=idVendor="${id%%:*}" --attr-match=idProduct="${id##*:}" ||
      echo "launch: panda USB rule not re-applied for $id; startup continues" >&2
  done
  return 0
}
