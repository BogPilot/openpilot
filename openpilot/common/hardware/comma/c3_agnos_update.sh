#!/usr/bin/env bash
# Run the AGNOS updater a bounded number of times.
#
# usage: c3_agnos_update.sh <agnos.py> <manifest> <updater>
#
# A successful update reboots from inside the updater, so every return is a
# failed or abandoned attempt. After the last try this holds on the error
# instead of relaunching forever, starting openpilot on the wrong AGNOS, or
# rebooting into a loop. The running slot is left as it is.

AGNOS_PY="$1"
MANIFEST="$2"
UPDATER="$3"
MAX_TRIES="${C3_AGNOS_UPDATER_TRIES:-5}"
RETRY_DELAY_S="${C3_AGNOS_RETRY_DELAY_S:-10}"
LOG_DIR="${C3_AGNOS_LOG_DIR:-/data/log}"
HOLD="${C3_AGNOS_HOLD:-1}"

for ((i = 1; i <= MAX_TRIES; i++)); do
  # the try number lets the updater wrapper alternate a screen updater with the direct agnos.py path
  C3_AGNOS_TRY="$i" "$UPDATER" "$AGNOS_PY" "$MANIFEST"
  rc=$?
  echo "AGNOS updater try $i/$MAX_TRIES exited with $rc"
  if [ "$i" -lt "$MAX_TRIES" ]; then
    sleep "$RETRY_DELAY_S"
  fi
done

MSG="AGNOS update did not finish after $MAX_TRIES tries; the device stays on its current slot. Power-cycle to try again, or flash stock AGNOS 12.8 with flash.comma.ai. If /data/log/agnos_c3_swap_attempted exists, a swap was already tried and the device fell back: recover with flash.comma.ai."
echo "$MSG"
mkdir -p "$LOG_DIR" 2> /dev/null
LOG="$LOG_DIR/agnos_c3_updater_failed_$(date -u +%Y%m%dT%H%M%SZ)_$$.log"
if [ ! -e "$LOG" ]; then
  { echo "$MSG"; echo "last exit code: $rc"; echo "/VERSION: $(cat /VERSION 2> /dev/null)"; } > "$LOG" 2> /dev/null
fi

if [ "$HOLD" = "1" ]; then
  while true; do sleep 60; done
fi
exit 1
