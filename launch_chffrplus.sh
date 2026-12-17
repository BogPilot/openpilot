#!/usr/bin/env bash

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null && pwd )"

source "$DIR/launch_env.sh"

# comma 3 (tici) only: refuse anything else before agnos_init, abctl, an AGNOS flash or any other step
c3_require_tici || exit 1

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

  # Check if AGNOS update is required
  if [ "$(< /VERSION)" != "$AGNOS_VERSION" ]; then
    AGNOS_PY="$DIR/openpilot/common/hardware/comma/agnos.py"
    MANIFEST="$DIR/openpilot/system/hardware/comma/agnos.json"
    if "$AGNOS_PY" --verify "$MANIFEST"; then
      sudo reboot
    fi
    # tries again until the update succeeds (it reboots from inside); waits between tries, hold screen and logs
    "$DIR/openpilot/common/hardware/comma/c3_agnos_update.sh" "$AGNOS_PY" "$MANIFEST" \
      "$DIR/openpilot/common/hardware/comma/updater"
    # never start openpilot on a mismatched AGNOS, even if the helper above is missing
    while true; do sleep 60; done
  elif [ -e "$C3_SWAP_MARKER" ] || [ -L "$C3_SWAP_MARKER" ]; then
    # the target AGNOS booted, so the recorded swap attempt is finished. Keep it as a log under another name, so a
    # later install from another AGNOS starts clean. After a fallback /VERSION differs and the record stays.
    mv -f "$C3_SWAP_MARKER" "${C3_SWAP_MARKER}.booted-$(date -u +%Y%m%dT%H%M%SZ)" 2> /dev/null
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
          # Stock ran the previous tree's agnos.py here against an incoming tree whose agnos.json is not the
          # symlink (a release from before the openpilot/ move). That could verify, swap to and flash a manifest this
          # branch did not compose, so it is gone: the only AGNOS step is agnos_init, with this tree's manifest.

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
  ln -sfn tinygrad_repo/tinygrad tinygrad

  # hardware specific init
  if [ -f /AGNOS ]; then
    agnos_init
    # comma 3 NVMe on the realdata directory; never formats and never blocks boot (launch_env.sh)
    c3_mount_nvme
    # narrow USB permission rule for the panda; never blocks boot (launch_env.sh)
    c3_panda_usb_rule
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
