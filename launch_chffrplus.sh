#!/usr/bin/bash

if [ -z "$BASEDIR" ]; then
  BASEDIR="/data/openpilot"
fi

source "$BASEDIR/launch_env.sh"

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null && pwd )"

# BogPilot AGNOS change screen (system/ui/bogpilot_status.py): a pure-pyray screen (BogPilot logo, stage, progress
# bar, elapsed time) shown while a newer AGNOS (for example 18.4, 19.9 from the 0.11.2 branches, or 20.x from openpilot 1.0)
# is moved to the AGNOS this branch pins (10.1). It uses only plain pyray drawing calls, never raygui, so the same
# screen works on AGNOS 19.9 (pyray with raygui) and AGNOS 20.x (pyray without raygui, and no Weston shim for the
# stock 0.9.7 Qt updater). The screen only reads $BP_STATUS_FILE; turn it off with
# /data/params_bogpilot/DisableStatusScreen.
# The flash itself is always the stock "agnos.py --swap" with the stock manifest (run through
# system/hardware/tici/bogpilot_agnos_progress.py, which only reads its output).
BP_STATUS_FILE="/tmp/bogpilot_status.json"
BP_STATUS_PID=""
BP_STATUS_STARTED=""
BP_FAST_CRASH_S=10
BP_MAX_STRIKES=3

function bp_status {
  local now
  now="$(date +%s)"
  [ -z "$BP_STATUS_STARTED" ] && BP_STATUS_STARTED="$now"
  printf '{"stage": "%s", "detail": "%s", "percent": %s, "started": %s, "updated": %s}\n' \
    "$1" "$2" "${3:-null}" "$BP_STATUS_STARTED" "$now" > "${BP_STATUS_FILE}.tmp" 2> /dev/null && \
    mv -f "${BP_STATUS_FILE}.tmp" "$BP_STATUS_FILE" 2> /dev/null
  return 0
}

function bp_status_start {
  BP_STATUS_PID=""
  [ -f /AGNOS ] || return 0
  [ -f /data/params_bogpilot/DisableStatusScreen ] && return 0
  [ -f "$DIR/system/ui/bogpilot_status.py" ] || return 0
  python3 -c "import pyray" > /dev/null 2>&1 || return 0  # AGNOS 10.x has no pyray: no screen
  rm -f "${BP_STATUS_FILE}.ready" 2> /dev/null
  bp_status "$1" "$2"
  ( cd "$DIR/system/ui" && BOGPILOT_STATUS_MAX_S=14400 exec nice -n 5 timeout 14460 python3 ./bogpilot_status.py ) < /dev/null > /dev/null 2>&1 &
  BP_STATUS_PID=$!
  return 0
}

function bp_status_ready {
  # true only if the screen is alive and has drawn a frame; waits at most 3 s in total
  [ -n "$BP_STATUS_PID" ] || return 1
  local i
  for i in $(seq 1 30); do
    kill -0 "$BP_STATUS_PID" 2> /dev/null || return 1
    [ -f "${BP_STATUS_FILE}.ready" ] && return 0
    sleep 0.1
  done
  return 1
}

function bp_status_stop {
  [ -n "$BP_STATUS_PID" ] || return 0
  bp_status "done" ""
  local i
  for i in $(seq 1 10); do
    kill -0 "$BP_STATUS_PID" 2> /dev/null || break
    sleep 0.1
  done
  pkill -TERM -P "$BP_STATUS_PID" 2> /dev/null
  kill -TERM "$BP_STATUS_PID" 2> /dev/null
  for i in $(seq 1 10); do
    kill -0 "$BP_STATUS_PID" 2> /dev/null || break
    sleep 0.1
  done
  pkill -KILL -P "$BP_STATUS_PID" 2> /dev/null
  kill -KILL "$BP_STATUS_PID" 2> /dev/null
  wait "$BP_STATUS_PID" 2> /dev/null
  BP_STATUS_PID=""
  rm -f "$BP_STATUS_FILE" "${BP_STATUS_FILE}.tmp" "${BP_STATUS_FILE}.ready" 2> /dev/null
  return 0
}

# Reboot into the freshly written AGNOS slot and never return: if reboot does not happen, keep asking for it
# instead of falling through into manager (or a second flash) on the wrong AGNOS.
function bp_reboot {
  while true; do
    sudo reboot
    sleep 10
  done
}

function bp_agnos_major {
  local v
  v="$(cat /VERSION 2> /dev/null)"
  v="${v%%.*}"
  case "$v" in
    ''|*[!0-9]*) echo 0 ;;
    *) echo "$v" ;;
  esac
}

# Headless fallback: the stock "agnos.py --swap" with no screen, then reboot. Used on AGNOS 20.x when the BogPilot
# screen cannot draw (the stock 0.9.7 Qt updater cannot open a window there: no Weston shim), and whenever the
# BogPilot screen path keeps failing fast. Pauses between tries, so a failed flash never spins and never falls
# through into manager on the wrong AGNOS. Never returns.
function bp_headless_agnos {
  echo "BogPilot: running the AGNOS update without a screen (agnos.py --swap)"
  while true; do
    if "$AGNOS_PY" --swap "$MANIFEST"; then
      bp_reboot
    fi
    sleep 5
  done
}

# Show the BogPilot screen when it can draw, run the stock swap, reboot on success.
# 3-strikes fast-crash breaker: if an attempt fails within BP_FAST_CRASH_S seconds, BP_MAX_STRIKES times in a row
# (screen crash, helper crash, agnos.py failing to start), go headless.
# Returns only when the stock 0.9.7 Qt updater should run instead (AGNOS older than 20 where the screen is not
# available, or where the update ran for a while and then failed, e.g. no network: the Qt updater has Wi-Fi setup).
function bp_agnos_change {
  local strikes=0 t0 dt rc major screen_possible=1
  major="$(bp_agnos_major)"
  while [ "$strikes" -lt "$BP_MAX_STRIKES" ]; do
    t0="$(date +%s)"
    if [ "$screen_possible" -eq 1 ]; then
      bp_status_start "Installing AGNOS $AGNOS_VERSION..." "BogPilot 0.9.7 needs AGNOS $AGNOS_VERSION - this device has AGNOS $(cat /VERSION 2> /dev/null)"
      if bp_status_ready; then
        BOGPILOT_AGNOS_VERSION="$AGNOS_VERSION" BOGPILOT_AGNOS_PY="$AGNOS_PY" \
          python3 "$DIR/system/hardware/tici/bogpilot_agnos_progress.py" --swap "$MANIFEST"
        rc=$?
        if [ "$rc" -eq 0 ]; then
          bp_status "Restarting into AGNOS $AGNOS_VERSION..." "BogPilot 0.9.7 starts after the restart" 100
          sleep 2
          bp_status_stop
          bp_reboot
        fi
        bp_status_stop
        dt=$(( $(date +%s) - t0 ))
        if [ "$dt" -lt "$BP_FAST_CRASH_S" ]; then
          strikes=$((strikes + 1))
          echo "BogPilot: AGNOS update screen path failed quickly (exit $rc, ${dt}s), strike $strikes/$BP_MAX_STRIKES"
          sleep 2
          continue
        fi
        # ran for a while, then failed (network or flash problem)
        if [ "$major" -ge 20 ]; then
          bp_headless_agnos
        fi
        return 0
      fi
      bp_status_stop
      screen_possible=0
    fi
    # the BogPilot screen is not available on this boot
    if [ "$major" -ge 20 ]; then
      bp_headless_agnos
    fi
    return 0
  done
  bp_headless_agnos
}

function agnos_init {
  # TODO: move this to agnos
  sudo rm -f /data/etc/NetworkManager/system-connections/*.nmmeta

  # set success flag for current boot slot
  sudo abctl --set_success

  # TODO: do this without udev in AGNOS
  # udev does this, but sometimes we startup faster
  sudo chgrp gpu /dev/adsprpc-smd /dev/ion /dev/kgsl-3d0
  sudo chmod 660 /dev/adsprpc-smd /dev/ion /dev/kgsl-3d0
  sudo chmod 0777 /cache

  # Check if AGNOS update is required
  if [ $(< /VERSION) != "$AGNOS_VERSION" ]; then
    AGNOS_PY="$DIR/system/hardware/tici/agnos.py"
    MANIFEST="$DIR/system/hardware/tici/agnos.json"
    bp_status_start "Checking system software..." "BogPilot 0.9.7 needs AGNOS $AGNOS_VERSION - this device has AGNOS $(cat /VERSION 2> /dev/null)"
    if $AGNOS_PY --verify $MANIFEST; then
      bp_status "Restarting into AGNOS $AGNOS_VERSION..." "AGNOS $AGNOS_VERSION is already on the other system slot" 100
      sleep 2
      bp_status_stop
      bp_reboot
    fi
    bp_status_stop
    bp_agnos_change
    # stock 0.9.7 Qt updater (only reached on AGNOS older than 20 when the BogPilot screen
    # could not draw or failed after running for a while). If the stock 0.9.7 Ubuntu 20.04 Qt
    # binary cannot run on a newer AGNOS (e.g. AGNOS 18.4: missing 20.04 libs or no Weston)
    # or exits without rebooting, never fall through into manager on the wrong AGNOS.
    $DIR/system/hardware/tici/updater $AGNOS_PY $MANIFEST
    updater_rc=$?
    echo "BogPilot: stock updater exited ($updater_rc) on AGNOS $(cat /VERSION 2> /dev/null)"
    if [ "$updater_rc" -eq 0 ]; then
      sleep 5
      bp_reboot
    fi
    bp_headless_agnos
  fi
}

function launch {
  # Remove orphaned git lock if it exists on boot
  [ -f "$DIR/.git/index.lock" ] && rm -f $DIR/.git/index.lock

  # Check to see if there's a valid overlay-based update available. Conditions
  # are as follows:
  #
  # 1. The BASEDIR init file has to exist, with a newer modtime than anything in
  #    the BASEDIR Git repo. This checks for local development work or the user
  #    switching branches/forks, which should not be overwritten.
  # 2. The FINALIZED consistent file has to exist, indicating there's an update
  #    that completed successfully and synced to disk.

  if [ -f "${BASEDIR}/.overlay_init" ]; then
    find ${BASEDIR}/.git -newer ${BASEDIR}/.overlay_init | grep -q '.' 2> /dev/null
    if [ $? -eq 0 ]; then
      echo "${BASEDIR} has been modified, skipping overlay update installation"
    else
      if [ -f "${STAGING_ROOT}/finalized/.overlay_consistent" ]; then
        if [ ! -d /data/safe_staging/old_openpilot ]; then
          echo "Valid overlay update found, installing"
          LAUNCHER_LOCATION="${BASH_SOURCE[0]}"

          mv $BASEDIR /data/safe_staging/old_openpilot
          mv "${STAGING_ROOT}/finalized" $BASEDIR
          cd $BASEDIR

          echo "Restarting launch script ${LAUNCHER_LOCATION}"
          unset AGNOS_VERSION
          exec "${LAUNCHER_LOCATION}"
        else
          echo "openpilot backup found, not updating"
          # TODO: restore backup? This means the updater didn't start after swapping
        fi
      fi
    fi
  fi

  # handle pythonpath
  ln -sfn $(pwd) /data/pythonpath
  export PYTHONPATH="$DIR/frogpilot/third_party:$PWD"

  # hardware specific init
  if [ -f /AGNOS ]; then
    agnos_init
  fi

  # write tmux scrollback to a file
  tmux capture-pane -pq -S-1000 > /tmp/launch_log

  # start manager
  cd system/manager
  if [ ! -f $DIR/prebuilt ]; then
    ./build.py
  fi
  ./manager.py

  # if broken, keep on screen error
  while true; do sleep 1; done
}

launch
