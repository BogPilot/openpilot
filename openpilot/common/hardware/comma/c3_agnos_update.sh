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
SWAP_MARKER="${C3_SWAP_MARKER:-/data/log/agnos_c3_swap_attempted}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" > /dev/null && pwd)"
HOLD_SCREEN="${C3_AGNOS_HOLD_SCREEN:-$DIR/c3_hold_screen.py}"

# Start the hold screen once. raylib comes first, with or without weston: stock AGNOS 12.8 (weston) has no PyQt5, and its
# python3 (/usr/local/venv) has a pyray built as a Wayland client; comma's own /usr/comma/setup and /usr/comma/reset on
# 12.8 are raylib apps drawn under weston. On AGNOS 14 and newer pyray is the updater_magic display path. PyQt5 (a
# Wayland client under weston) is only the fallback when pyray does not import; else the logs only. It only draws text
# (no buttons, no reboot, no retry) and leaves when this script is gone. If it cannot start, the hold goes on with the
# logs only. C3_HOLD_SCREEN_WESTON tells the screen whether weston-ready was active.
start_hold_screen() {
  local kind="$1" screen_log="$2" backend="" weston=0
  if [ ! -f "$HOLD_SCREEN" ]; then
    echo "hold screen: $HOLD_SCREEN not found, the hold message is in the logs only"
    return 0
  fi
  if command -v systemctl > /dev/null 2>&1 && systemctl is-active --quiet weston-ready; then
    weston=1
  fi
  if python3 -c "import pyray" > /dev/null 2>&1; then
    backend="raylib"
  elif python3 -c "import PyQt5.QtWidgets" > /dev/null 2>&1; then
    backend="qt"
  fi
  if [ -z "$backend" ]; then
    echo "hold screen: neither pyray nor PyQt5 imports, the hold message is in the logs only"
    return 0
  fi
  if ! { : >> "$screen_log"; } 2> /dev/null; then
    screen_log=/dev/null
  fi
  C3_HOLD_SCREEN_WESTON="$weston" python3 "$HOLD_SCREEN" "$backend" "$kind" >> "$screen_log" 2>&1 < /dev/null &
  echo "hold screen: started $backend ($kind, weston=$weston), pid $!"
}

for ((i = 1; i <= MAX_TRIES; i++)); do
  # the try number lets the updater wrapper alternate a screen updater with the direct agnos.py path
  C3_AGNOS_TRY="$i" "$UPDATER" "$AGNOS_PY" "$MANIFEST"
  rc=$?
  echo "AGNOS updater try $i/$MAX_TRIES exited with $rc"
  if [ "$i" -lt "$MAX_TRIES" ]; then
    sleep "$RETRY_DELAY_S"
  fi
done

# the hold message is echoed (launch log) and written to the failure log below; the hold screen shows the tester
# version of it (no SSH steps: SSH is turned on from a menu this hold never reaches)
if [ -e "$SWAP_MARKER" ] || [ -L "$SWAP_MARKER" ]; then
  KIND="swap"
  MSG="AGNOS update stopped after $MAX_TRIES tries; the device stays on its current slot and BogPilot is not started. A swap to the new AGNOS was already tried and the device fell back, so every new swap is refused while $SWAP_MARKER exists. A reboot or power-cycle does not clear this. Ways out: (1) over SSH, read the run logs ($LOG_DIR/agnos_c3_*.log) first, then remove $SWAP_MARKER by hand and reboot, which allows one more attempt; (2) a factory reset, which wipes /data and the record; (3) flash.comma.ai back to stock."
else
  KIND="update"
  MSG="AGNOS update did not finish after $MAX_TRIES tries; the device stays on its current slot and BogPilot is not started. No swap attempt was recorded, so a power-cycle runs the update again. The run logs are in $LOG_DIR. To go back to stock instead, use flash.comma.ai."
fi
echo "$MSG"
mkdir -p "$LOG_DIR" 2> /dev/null
LOG="$LOG_DIR/agnos_c3_updater_failed_$(date -u +%Y%m%dT%H%M%SZ)_$$.log"
if [ ! -e "$LOG" ]; then
  { echo "$MSG"; echo "last exit code: $rc"; echo "/VERSION: $(cat /VERSION 2> /dev/null)"; } > "$LOG" 2> /dev/null
fi

start_hold_screen "$KIND" "${LOG%.log}_screen.log"

if [ "$HOLD" = "1" ]; then
  while true; do sleep 60; done
fi
exit 1
