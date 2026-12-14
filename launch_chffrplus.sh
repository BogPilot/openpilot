#!/usr/bin/bash

if [ -z "$BASEDIR" ]; then
  BASEDIR="/data/openpilot"
fi

source "$BASEDIR/launch_env.sh"

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null && pwd )"

# BogPilot status screen while a newer AGNOS (for example 19.9 from the 0.11.2 branches) is moved to the
# AGNOS this branch pins (system/ui/bogpilot_status.py). Cosmetic and fail-open: every helper returns 0,
# and unless the screen has a frame on screen before the AGNOS step starts, the stock updater runs exactly
# as before. The screen only reads $BP_STATUS_FILE. Turn it off with /data/params_bogpilot/DisableStatusScreen.
BP_STATUS_FILE="/tmp/bogpilot_status.json"
BP_STATUS_PID=""
BP_STATUS_STARTED=""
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
  [ -f /AGNOS ] || return 0
  [ -f /data/params_bogpilot/DisableStatusScreen ] && return 0
  [ -f "$DIR/system/ui/bogpilot_status.py" ] || return 0
  python3 -c "import pyray" > /dev/null 2>&1 || return 0  # AGNOS 10.x has no pyray: stock path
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
    bp_status_start "Checking system software..." "BogPilot 0.9.7 needs AGNOS $AGNOS_VERSION - this device has AGNOS $(< /VERSION)"
    if $AGNOS_PY --verify $MANIFEST; then
      bp_status "Restarting into AGNOS $AGNOS_VERSION..." "AGNOS $AGNOS_VERSION is already on the other system slot" 100
      sudo reboot
    elif bp_status_ready; then
      # same "agnos.py --swap" the stock updater runs, with live progress on the BogPilot screen
      if python3 "$DIR/system/hardware/tici/bogpilot_agnos_progress.py" "$AGNOS_PY" "$MANIFEST" "$AGNOS_VERSION"; then
        sudo reboot
        sleep 60  # reboot in progress; if it never happens, the stock updater below verifies and reboots
      fi
    fi
    bp_status_stop
    $DIR/system/hardware/tici/updater $AGNOS_PY $MANIFEST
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
