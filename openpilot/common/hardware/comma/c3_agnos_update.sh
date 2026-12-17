#!/usr/bin/env bash
# Run the AGNOS updater until the update succeeds.
#
# usage: c3_agnos_update.sh <agnos.py> <manifest> <updater>
#
# A successful update reboots from inside the updater, so every return is a failed or abandoned try. Like the stock
# launcher this never gives up and never returns to start openpilot on the wrong AGNOS: it runs the updater again,
# without a limit. The running slot is left as it is; agnos.py writes only the inactive slot, keeps it unbootable while
# writing and switches slots only after a full read-back.
#
# The first SCREEN_AFTER tries follow each other after RETRY_DELAY_S. After that the wait between tries is LONG_DELAY_S
# (the stock background updater also waits 5 minutes after a failed update), and the hold screen explains the state
# during each wait. It is stopped before the next try so the update screens can draw. One failure log per run of this
# script gets one line per failed try, so a device left waiting does not fill /data with logs.

AGNOS_PY="$1"
MANIFEST="$2"
UPDATER="$3"
RETRY_DELAY_S="${C3_AGNOS_RETRY_DELAY_S:-10}"
LONG_DELAY_S="${C3_AGNOS_LONG_DELAY_S:-300}"
SCREEN_AFTER="${C3_AGNOS_SCREEN_AFTER:-5}"
# test hook only: stop after this many tries. Empty (the default, and always on a device) means never stop.
TEST_MAX_TRIES="${C3_AGNOS_TEST_MAX_TRIES:-}"
LOG_DIR="${C3_AGNOS_LOG_DIR:-/data/log}"
SWAP_MARKER="${C3_SWAP_MARKER:-/data/log/agnos_c3_swap_attempted}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" > /dev/null && pwd)"
HOLD_SCREEN="${C3_AGNOS_HOLD_SCREEN:-$DIR/c3_hold_screen.py}"
SCREEN_PID=""

# Start the hold screen for one wait. raylib comes first, with or without weston: stock AGNOS 12.8 (weston) has no
# PyQt5, and its python3 (/usr/local/venv) has a pyray built as a Wayland client; comma's own /usr/comma/setup and
# /usr/comma/reset on 12.8 are raylib apps drawn under weston. On AGNOS 14 and newer pyray is the updater_magic display
# path. PyQt5 (a Wayland client under weston) is only the fallback when pyray does not import; else the logs only. It
# only draws text (no buttons, no reboot) and leaves when this script is gone. If it cannot start, the wait goes on with
# the logs only. C3_HOLD_SCREEN_WESTON tells the screen whether weston-ready was active.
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
  SCREEN_PID=$!
  echo "hold screen: started $backend ($kind, weston=$weston), pid $SCREEN_PID"
}

# stop only the screen this script started, so the next try's update screen can draw
stop_hold_screen() {
  if [ -n "$SCREEN_PID" ]; then
    kill "$SCREEN_PID" > /dev/null 2>&1
    wait "$SCREEN_PID" 2> /dev/null
    SCREEN_PID=""
  fi
}
trap stop_hold_screen EXIT

LOG=""
i=0
while true; do
  i=$((i + 1))
  # the try number lets the updater wrapper alternate a screen updater with the direct agnos.py path
  C3_AGNOS_TRY="$i" "$UPDATER" "$AGNOS_PY" "$MANIFEST"
  rc=$?
  echo "AGNOS updater try $i exited with $rc"

  # the message is echoed (launch log) and written to the failure log; the hold screen shows the tester version of it
  # (no SSH steps: SSH is turned on from a menu this state never reaches)
  if [ -e "$SWAP_MARKER" ] || [ -L "$SWAP_MARKER" ]; then
    KIND="swap"
    MSG="AGNOS update not finished after $i tries; the device stays on its current slot and BogPilot is not started. A swap to the new AGNOS was already tried and the device fell back, so every new swap is refused while $SWAP_MARKER exists. A reboot or power-cycle does not clear this. The update is tried again every $LONG_DELAY_S s, so the first try after the record is gone runs the update. Ways out: (1) over SSH, read the run logs ($LOG_DIR/agnos_c3_*.log) first, then remove $SWAP_MARKER by hand, which allows one more swap attempt; (2) a factory reset, which wipes /data and the record; (3) flash.comma.ai back to stock."
  else
    KIND="update"
    MSG="AGNOS update not finished after $i tries; the device stays on its current slot and BogPilot is not started. The update is tried again every $LONG_DELAY_S s until it succeeds, and a power-cycle also runs it again. The run logs are in $LOG_DIR. To go back to stock instead, use flash.comma.ai."
  fi

  if [ -z "$LOG" ]; then
    mkdir -p "$LOG_DIR" 2> /dev/null
    LOG="$LOG_DIR/agnos_c3_updater_failed_$(date -u +%Y%m%dT%H%M%SZ)_$$.log"
    if [ ! -e "$LOG" ]; then
      { echo "AGNOS update tries failed; this run keeps trying."; echo "/VERSION: $(cat /VERSION 2> /dev/null)"; } > "$LOG" 2> /dev/null
    fi
  fi
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) try $i exited with $rc ($KIND)" >> "$LOG" 2> /dev/null

  if [ "$i" -lt "$SCREEN_AFTER" ]; then
    sleep "$RETRY_DELAY_S"
  else
    echo "$MSG"
    if [ "$i" -eq "$SCREEN_AFTER" ]; then
      echo "$MSG" >> "$LOG" 2> /dev/null
    fi
    start_hold_screen "$KIND" "${LOG%.log}_screen.log"
    sleep "$LONG_DELAY_S"
    stop_hold_screen
  fi

  if [ -n "$TEST_MAX_TRIES" ] && [ "$i" -ge "$TEST_MAX_TRIES" ]; then
    exit 1
  fi
done
