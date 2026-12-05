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
  export AGNOS_VERSION="19.9"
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
