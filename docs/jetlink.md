# Jetlink (large driving model on an attached computer)

Jetlink is an experimental, off-by-default option. It lets the comma run openpilot's large driving model on a computer plugged
into the comma's USB-C port, instead of only the small model on the comma itself. The comma side comes from the Jetlink
project (https://github.com/zoompilot/jetlink, MIT, see `jetlink/LICENSE`); the package is vendored unmodified in `jetlink/`, with its
license in `jetlink/LICENSE`. The computer side (a Jetson, an Apple silicon Mac, a Linux PC with an NVIDIA GPU, or an iPhone or
Android phone running the Jetlink app) and its setup guides are in the Jetlink project.

## For the driver

- Developer settings has a Jetlink mode picker, on the comma 3X and the comma 4: Off, USB computer or Android, or iPhone. On the
  comma 3X it steps with - and +; on the comma 4 a tap goes to the next mode. With the car on a change is saved at once and takes effect after the car restarts: modeld asks Jetlink once, when it starts, whether the
  big model joins, and Jetlink holds a switch between the USB and iPhone cable until the car is off. Turning the link on or off is refused
  while openpilot is engaged. A note under the row says so. Off is the default.
- Pick the mode that matches what is plugged in. USB computer or Android is Jetlink's USB setting, for a Jetson, an Apple silicon
  Mac, a Linux PC with an NVIDIA GPU or an Android phone. iPhone is Jetlink's iOS setting, for an iPhone or iPad: an iPhone app
  cannot use a raw USB link, so the comma builds its gadget with a small network link (and DHCP) on the cable, which the phone
  reaches. With USB picked, an iPhone never links.
- Jetlink's Wi-Fi mode (an iPhone over its Personal Hotspot) is for testing and is set over SSH. The row shows it as Wi-Fi and
  stepping off it is fine, but the picker never sets it. Every mode except Off counts as on for the status text, the Big model row
  and the JETLINK MODEL page.
- With it on, the comma presents itself to the computer over USB, and the computer runs the big model on each camera frame.
- The big model joins only while openpilot is not engaged. The comma says when it is ready, and a short no-engage moment follows the
  mode is chosen. If the link drops or lags while engaged, the comma says TAKE CONTROL and keeps driving on the small model, still engaged.
- The comma must be powered by the car (the harness or its own power port), never by the computer. While the mode is USB computer or Android or iPhone, Jetlink
  holds the USB port, so ADB over USB is not available.
- Jetlink has only been tested by its authors on the comma 4. The comma 3X shares the kernel and is expected to work but is untested.

## What BogPilot changed

- `openpilot/jetlink_adapter.py`: the adapter module, written to Jetlink's API 3. It imports only the standard library at top level.
- `JetlinkLink`, `JetlinkProgress`, `JetlinkSpec`, `JetlinkChargePhone`, `JetlinkBigModel`, `JetlinkDownload`,
  `JetlinkDownloadCellular`, `JetlinkDownloadPaused`, `JetlinkEarlyWarp` and `Offroad_JetlinkUnavailable` params (the prebuilt
  params library was rebuilt for them).
- manager runs the gadget daemon `jetlinkd` only while `JetlinkLink` is on, and starts it again if it dies. selfdrived never
  counts it as a missing process, so a dead daemon cannot block engaging.
- modeld: a computer on the USB-C port does not count as a chestnut while the link is on; Jetlink prepares and attaches the joining
  model; the frame drop ratio is handed to the model; a handback restarts the filter warmup.
- selfdrived: the swap events (`bigModelLoading` for the no-engage moment, `jetlinkOffer`, `jetlinkLost`, `jetlinkReady`).
- hardwared: asks Jetlink to power off an always-on computer with the comma (on a power-off only, capped at 30 s) and shows
  `Offroad_JetlinkUnavailable` when a link that was turned on cannot run.
- `launch_chffrplus.sh`: with the setting on, one `jetlink-root.sh boot` call cuts the comma's draw from the USB-C port before the daemon starts.
- Driving-model selector: with Jetlink on, an alternate small driving model is not used (stock small model), as for a chestnut.
- Driving screen status icon (comma 3X and comma 4): a jet in a round button, hidden while the Jetlink setting is off, dark with a white outline while it is on, mint green (`ACTUAL_GREEN`) while `modelV2.big` is true, which modeld sets only while the large model produces the frame. While openpilot is also engaged (`ui_state.engaged`: `selfdriveState.enabled`, already read by the UI) the button gets a solid white border. On the comma 3X it is right of the driver monitor icon (mirrored for a right-hand drive car); on the comma 4 it is a 40 px button above the no-GPS spot. It reads the setting in the UI's existing params thread and `modelV2` from its own SubMaster: no new polling. Display only (`selfdrive/ui/onroad/bogpilot/jetlink_icon.py`).
- Read-only "Big model: <name>, <state>" line under the Jetlink row on both the comma 3X and the comma 4, shown only while the
  mode is not Off. It reuses the status text's once-a-second Jetlink status read (one read a second shared by both).
- BogPilot > Driving Controls > JETLINK MODEL (shown only while `JetlinkLink` is not 0; the comma 4 mirrors it): the big model pick
  with - and + over the comma's copy of Jetlink's model index, Default first. A pick is confirmed and written (with the car on too: it is used after the car restarts, with the reboot prompt once per visit),
  and shared with Jetlink through `JetlinkBigModel` (`Keys.big_model`); Default removes it so the computer's pick, else Jetlink's
  default, runs. "Refresh model list" fetches the index only when tapped. Nothing on the page polls.
- Comma-side download (Jetlink's fallback when the computer has no copy and cannot fetch it): `openpilot/jetlink_download.py`
  wraps Jetlink's download in the provisioning run only. Car off only (refused while on, stopped at once when the car turns on);
  Wi-Fi preferred (held on a metered connection unless `JetlinkDownloadCellular`); refused or stopped unless 6 GB stays free after
  the rest of the download; resumable from the `.part`; `JetlinkDownloadPaused` (Cancel / Resume on the page) stops it and holds
  it. The state is in `JetlinkDownload` and shows in the status text, the Big model line and the page.
- Early warp (`camera_clients`, about 20 lines in the adapter): on by default on this test branch, off with Developer > Jetlink
  early warp (`JetlinkEarlyWarp`). Jetlink asks for the cameras only when it joins (link on) and warps ahead only while the big
  model drives, so with the link off it costs nothing. While the big model drives it costs a thread in modeld that waits on the
  camera buffer, two extra camera clients, cache invalidation of the camera memory and a short GPU table relearn (about
  4 frames of about 5 ms) after a calibration change. `JETLINK_AHEAD=0` in modeld's environment turns it off too.
- A test runs a big-model plan that asks for far more than the set speed through the real longitudinal planner: the car never
  passes the set speed.

## With Jetlink off (the default)

No Jetlink process runs, the adapter is never bound, and the hooks answer as if the link were off. The only cost is one small file
read a second in manager, selfdrived and hardwared, and a few attribute reads per modeld frame.

## What Jetlink does as root (only with Jetlink on)

`jetlink/comma/jetlink-root.sh`, run with `sudo -n`, sets up the USB gadget, the port's power role and draw, receive-side CPU
steering for the cable, and a few dirty-memory sysctls. It never touches panda or the safety code. See its header.

## Network use (only with Jetlink on)

The comma fetches the model index (raw.githubusercontent.com) and the large model's ONNX (comma's Hugging Face and GitLab LFS
storage) when the link is provisioned. The computer side downloads models too. Nothing is sent about the car, the driver or drives.
