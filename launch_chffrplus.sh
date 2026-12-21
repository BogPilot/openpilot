#!/usr/bin/env bash

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null && pwd )"

source "$DIR/launch_env.sh"

# BogPilot first-boot / build status screen (openpilot/system/ui/bogpilot_status.py).
# Cosmetic and fail-open: every call returns 0, nothing here can stop the install, the build or the
# manager. The screen only reads $BP_STATUS_FILE and is stopped before manager.py so the UI gets the display.
BP_STATUS_FILE="/tmp/bogpilot_status.json"
BP_STATUS_PID=""
BP_STATUS_STARTED=""
BP_FIRST_BOOT_MARKER="/data/params_bogpilot/.first_boot_done"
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
  python3 -c "import pyray" > /dev/null 2>&1 || return 0
  [ -f "$DIR/openpilot/system/ui/bogpilot_status.py" ] || return 0
  bp_status "$1" "$2"
  ( cd "$DIR/openpilot/system/ui" && exec nice -n 5 timeout 3600 python3 ./bogpilot_status.py ) < /dev/null > /dev/null 2>&1 &
  BP_STATUS_PID=$!
  export BOGPILOT_STATUS_PID="$BP_STATUS_PID" BOGPILOT_STATUS_FILE="$BP_STATUS_FILE"
  return 0
}
function bp_status_stop {
  [ -n "$BP_STATUS_PID" ] || return 0
  bp_status "done" ""
  local i
  for i in $(seq 1 30); do
    kill -0 "$BP_STATUS_PID" 2> /dev/null || break
    sleep 0.1
  done
  kill -TERM "$BP_STATUS_PID" 2> /dev/null
  sleep 0.3
  kill -KILL "$BP_STATUS_PID" 2> /dev/null
  wait "$BP_STATUS_PID" 2> /dev/null
  BP_STATUS_PID=""
  unset BOGPILOT_STATUS_PID
  rm -f "$BP_STATUS_FILE" "${BP_STATUS_FILE}.tmp" 2> /dev/null
  return 0
}

function agnos_init {
  # TODO: move this to agnos
  sudo rm -f /data/etc/NetworkManager/system-connections/*.nmmeta
  rm -f /data/scons_cache/config.lock

  # set success flag for current boot slot
  sudo abctl --set_success

  # TODO: do this without udev in AGNOS
  # udev does this, but sometimes we startup faster
  sudo chgrp gpu /dev/adsprpc-smd /dev/ion /dev/kgsl-3d0
  sudo chmod 660 /dev/adsprpc-smd /dev/ion /dev/kgsl-3d0
  sudo chgrp audio /dev/snd/*C*
  sudo chmod 660 /dev/snd/*C*

  # Check if AGNOS update is required
  if [ "$(< /VERSION)" != "$AGNOS_VERSION" ]; then
    AGNOS_PY="$DIR/openpilot/common/hardware/comma/agnos.py"
    MANIFEST="$DIR/openpilot/system/hardware/comma/agnos.json"
    if "$AGNOS_PY" --verify "$MANIFEST"; then
      sudo reboot
    fi
    # AGNOS update screen. The stock raylib updater zipapp needs pyray with raygui (AGNOS 19.9). AGNOS 20.x has
    # pyray without raygui, so that zipapp crashes at import there; AGNOS 20.x gets the BogPilot pure-pyray
    # progress screen instead. Without pyray (older AGNOS) the flash runs headless, with the Qt progress screen
    # when PyQt5 is available.
    # 3-strikes fast-crash breaker: if the update screen exits unsuccessfully within 10 s, 3 times in a row,
    # the headless flash is used from then on, so a screen bug can never stall the AGNOS update. Every retry
    # pauses first, so nothing here spins.
    AGNOS_UI_STRIKES=0
    AGNOS_UI_MAX_STRIKES=3
    AGNOS_UI_FAST_S=10
    while true; do
      AGNOS_UI=""
      if [ "$AGNOS_UI_STRIKES" -lt "$AGNOS_UI_MAX_STRIKES" ]; then
        if python3 -c "import pyray; pyray.GuiTextAlignment" > /dev/null 2>&1; then
          AGNOS_UI="zipapp"
        elif python3 -c "import pyray" > /dev/null 2>&1 && [ -f "$DIR/openpilot/common/hardware/comma/agnos_raylib_progress.py" ]; then
          AGNOS_UI="raylib"
        fi
      fi
      if [ -n "$AGNOS_UI" ]; then
        AGNOS_UI_T0="$(date +%s)"
        if [ "$AGNOS_UI" = "zipapp" ]; then
          "$DIR/openpilot/common/hardware/comma/updater" "$AGNOS_PY" "$MANIFEST"
        else
          python3 "$DIR/openpilot/common/hardware/comma/agnos_raylib_progress.py" "$AGNOS_PY" "$MANIFEST"
        fi
        AGNOS_UI_RC=$?
        AGNOS_UI_DT=$(( $(date +%s) - AGNOS_UI_T0 ))
        if [ "$AGNOS_UI_RC" -eq 0 ]; then
          # the update is installed and the other slot is active: reboot into it
          sudo reboot
          sleep 30
        elif [ "$AGNOS_UI_DT" -lt "$AGNOS_UI_FAST_S" ]; then
          AGNOS_UI_STRIKES=$(( AGNOS_UI_STRIKES + 1 ))
          echo "AGNOS update screen ($AGNOS_UI) exited $AGNOS_UI_RC after ${AGNOS_UI_DT}s, strike $AGNOS_UI_STRIKES/$AGNOS_UI_MAX_STRIKES"
        else
          AGNOS_UI_STRIKES=0
        fi
        sleep 2
      else
        # AGNOS too old to run the updater screen (no pyray, e.g. AGNOS 10.1): flash with agnos.py
        # directly, then reboot into the new AGNOS. A progress screen is shown when PyQt5 is available.
        # The screen only reads agnos.py's log, so the flash runs the same if it fails to start or exits.
        AGNOS_LOG="/tmp/agnos_update.log"
        : > "$AGNOS_LOG"
        PROGRESS_PID=""
        if python3 -c "import PyQt5.QtWidgets" > /dev/null 2>&1; then
          python3 "$DIR/openpilot/common/hardware/comma/agnos_progress.py" "$MANIFEST" "$AGNOS_LOG" > /dev/null 2>&1 &
          PROGRESS_PID=$!
        fi
        if PYTHONUNBUFFERED=1 "$AGNOS_PY" --swap "$MANIFEST" > "$AGNOS_LOG" 2>&1; then
          sudo reboot
          sleep 30
        fi
        [ -n "$PROGRESS_PID" ] && kill "$PROGRESS_PID" > /dev/null 2>&1
        sleep 10
      fi
    done
  fi
}

function launch {
  # Remove orphaned git lock if it exists on boot
  [ -f "$DIR/.git/index.lock" ] && rm -f "$DIR/.git/index.lock"

  # Check to see if there's a valid overlay-based update available. Conditions
  # are as follows:
  #
  # 1. The DIR init file has to exist, with a newer modtime than anything in
  #    the DIR Git repo. This checks for local development work or the user
  #    switching branches/forks, which should not be overwritten.
  # 2. The FINALIZED consistent file has to exist, indicating there's an update
  #    that completed successfully and synced to disk.

  if [ -f "${DIR}/.overlay_init" ]; then
    find "${DIR}/.git" -newer "${DIR}/.overlay_init" | grep -q '.' 2> /dev/null
    if [ $? -eq 0 ]; then
      echo "${DIR} has been modified, skipping overlay update installation"
    else
      if [ -f "${STAGING_ROOT}/finalized/.overlay_consistent" ]; then
        if [ ! -d /data/safe_staging/old_openpilot ]; then
          echo "Valid overlay update found, installing"
          LAUNCHER_LOCATION="${BASH_SOURCE[0]}"

          mv "$DIR" /data/safe_staging/old_openpilot
          mv "${STAGING_ROOT}/finalized" "$DIR"
          cd "$DIR"
          # releases before the openpilot/ move can't swap AGNOS on newer AGNOS, use ours
          [ ! -L system/hardware/tici/agnos.json ] && /data/safe_staging/old_openpilot/openpilot/common/hardware/comma/agnos.py --verify system/hardware/tici/agnos.json && sudo reboot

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
  ln -sfn "$(pwd)" /data/pythonpath
  export PYTHONPATH="$PWD"

  # submodule package symlinks for PYTHONPATH imports on device.
  # on PC these come from editable installs via pyproject.toml / uv.
  ln -sfn msgq_repo/msgq msgq
  ln -sfn opendbc_repo/opendbc opendbc
  ln -sfn rednose_repo/rednose rednose
  ln -sfn teleoprtc_repo/teleoprtc teleoprtc
  ln -sfn tinygrad_repo/tinygrad tinygrad

  # hardware specific init
  if [ -f /AGNOS ]; then
    agnos_init
  fi

  # Jetlink, only with its setting on (an install that never turned it on runs nothing here): cut the comma's draw from the
  # USB-C port so it never runs off the attached computer's port from boot (the daemon only starts about 20 s later)
  if [ -f /AGNOS ] && [ -f /data/params/d/JetlinkLink ] && [ "$(< /data/params/d/JetlinkLink)" != "0" ]; then
    sudo -n bash "$DIR/jetlink/comma/jetlink-root.sh" boot /data/params/d/JetlinkLink &
  fi

  # write tmux scrollback to a file
  tmux capture-pane -pq -S-1000 > /tmp/launch_log

  # status screen from here to manager start: always while building from source, and on the first boot after an install
  if [ ! -f "$DIR/prebuilt" ]; then
    bp_status_start "Preparing build environment..." "First-time build of BogPilot from source"
  elif [ ! -f "$BP_FIRST_BOOT_MARKER" ]; then
    bp_status_start "Starting BogPilot..." "Finishing first-time setup"
  fi

  # start manager
  cd openpilot/system/manager
  if [ ! -f "$DIR/prebuilt" ]; then
    ./build.py
  fi
  bp_status "Starting BogPilot..." "Almost done" 100
  bp_status_stop
  mkdir -p "$(dirname "$BP_FIRST_BOOT_MARKER")" 2> /dev/null && touch "$BP_FIRST_BOOT_MARKER" 2> /dev/null
  ./manager.py

  # if broken, keep on screen error
  while true; do sleep 1; done
}

launch
