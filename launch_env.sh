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
C3_MODEL_PATH="/sys/firmware/devicetree/base/model"
c3_require_tici() {
  local model_path="${1:-$C3_MODEL_PATH}"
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

# Test branch only (see TEST_BRANCH.md): a comma 3X ("comma tizi") also passes. With C3_TIZI_TEST_BRANCH unset or not 1
# this is exactly c3_require_tici, refusal log included. c3_require_tici itself stays strict.
C3_TIZI_TEST_BRANCH="${C3_TIZI_TEST_BRANCH-1}"
# Test branch only: the one AGNOS swap attempt agnos.py records (c3_preflight.py TIZI_ATTEMPT_MARKER, keep in step)
C3_SWAP_MARKER="${C3_SWAP_MARKER:-/data/log/agnos_c3_test_swap_attempted}"
c3_require_device() {
  local model_path="${1:-$C3_MODEL_PATH}"
  if [ "$C3_TIZI_TEST_BRANCH" = "1" ] && [ -f "$model_path" ] && [ -r "$model_path" ]; then
    local ws='(00|20|09|0a|0b|0c|0d)'
    # "comma tizi" = 63 6f 6d 6d 61 20 74 69 7a 69
    local re="^${ws}*636f6d6d612074697a69${ws}*\$"
    local hex
    hex="$(head -c 257 "$model_path" 2>/dev/null | od -An -v -tx1 2>/dev/null | tr -d ' \n' 2>/dev/null)"
    if [ -n "$hex" ] && [ "${#hex}" -le 512 ] && [[ "$hex" =~ $re ]]; then
      return 0
    fi
  fi
  c3_require_tici "$@"
}

# comma 3 NVMe. The 18.4 userspace dropped the NVMe line stock 12.8 had in /etc/fstab
# (`/dev/nvme0n1 /data/media auto discard,nosuid,nodev,nofail,x-systemd.device-timeout=5s`), so nothing mounts the
# drive and drive logs would fill internal storage. This mounts partition 1 on the realdata directory instead
# (whole-disk mount on /data/media is not used), with the same mount options as stock. Clean-room from that fstab
# line and from the documented behaviour: wait a short while for the device, mount it unless it is already mounted,
# then make the mount point comma:comma 755.
# Fail closed, boot always continues: a missing drive, a failed mount or a partition without a recognised
# filesystem leaves logging on internal storage. The only privileged commands are mount, chown and chmod on the
# mount point; nothing here formats, partitions, discards or writes to the drive or to /persist.
# usage: c3_mount_nvme [device] [mount_point] [wait_seconds]; always returns 0.
c3_nvme_present() { [ -b "$1" ]; }

c3_mount_nvme() {
  local dev="${1:-/dev/nvme0n1p1}"
  local mnt="${2:-/data/media/0/realdata}"
  local wait_s="${3:-10}"
  case "$wait_s" in ''|*[!0-9]*) wait_s=10 ;; esac

  local waited=0
  while ! c3_nvme_present "$dev"; do
    if [ "$waited" -ge "$wait_s" ]; then
      echo "launch: NVMe $dev not present after ${wait_s}s, drive logs stay on internal storage" >&2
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
