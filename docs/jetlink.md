# Jetlink (large driving model on an attached computer)

Jetlink is an experimental, off-by-default option. It lets the comma run openpilot's large driving model on a computer plugged
into the comma's USB-C port, instead of only the small model on the comma itself. The comma side comes from the Jetlink
project (https://github.com/zoompilot/jetlink, MIT, see `jetlink/LICENSE`); the package is vendored in `jetlink/` with the BogPilot changes listed in `jetlink/UPSTREAM.md`, with its
license in `jetlink/LICENSE`. The vendored version is Jetlink 0.11.0 (`jetlink/UPSTREAM.md` names the exact commit), whose
`jetlink.openpilot` API is 4. Update the Jetlink app or computer to 0.11.0 too: the Behavior Conditioning Model runs only when both
ends are 0.11.0 or later, and until then the small model drives. The computer side (a Jetson, an Apple silicon Mac, a Linux PC with an NVIDIA GPU, or an iPhone or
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
- Jetlink works on both the comma 4 and the comma 3X. BogPilot takes its GPS from the Tesla's own bus, so a computer or phone on the comma 3X's USB-C port does not cost it GPS.
- Konik A1M: plug Jetlink into the USB port below the screen, under the removable 3D-printed cover. Do not use the side USB port: it is tied to the main copper contacts on top of the slide mount (or shares their USB bus) and causes major errors.

## What BogPilot changed

- `openpilot/jetlink_adapter.py`: the adapter module, written to Jetlink's API 4 (Jetlink 0.10.0 and later; 0.11.0 is the last release that still accepts API 3). It imports only the standard library at top level.
- `JetlinkLink`, `JetlinkProgress`, `JetlinkSpec`, `JetlinkChargePhone`, `JetlinkBigModel`, `JetlinkDownload`,
  `JetlinkDownloadCellular`, `JetlinkDownloadPaused`, `JetlinkEarlyWarp` and `Offroad_JetlinkUnavailable` params (the prebuilt
  params library was rebuilt for them). `JetlinkDownloadCellular` is no longer used or shown; it stays declared so the prebuilt library
  still matches the headers.
- manager runs the gadget daemon `jetlinkd` only while `JetlinkLink` is on, and starts it again if it dies. selfdrived never
  counts it as a missing process, so a dead daemon cannot block engaging.
- modeld: a computer on the USB-C port does not count as a chestnut while the link is on; Jetlink prepares and attaches the joining
  model; the frame drop ratio is handed to the model; a handback restarts the filter warmup.
- selfdrived: the swap events (`bigModelLoading` for the no-engage moment, `jetlinkOffer`, `jetlinkLost`, `jetlinkReady`).
- hardwared: asks Jetlink to power off an always-on computer with the comma (on a power-off only, capped at 30 s) and shows
  `Offroad_JetlinkUnavailable` when a link that was turned on cannot run.
- `launch_chffrplus.sh`: with the setting on, one `jetlink-root.sh boot` call cuts the comma's draw from the USB-C port before the daemon starts.
- Driving-model selector: with Jetlink on, an alternate small driving model is not used (stock small model), as for a chestnut.
- Driving screen status icon (comma 3X and comma 4): a jet in a round black button that shows how far Jetlink has got, in four steps, hidden while the Jetlink setting is off. (1) Jetlink is on but there is no link yet: a slate grey jet (100, 114, 128), no ring. A lost or lagging link, a wait for the phone, or a failed run shows this step. (2) The link to the Jetlink software on the other side is established and it is getting the big model ready (finding the model through engine ready): a white jet, no ring. (3) The big model is ready, waiting for the re-engage that switches to it, or already producing the frame (`modelV2.big`) with openpilot not engaged: a light blue jet (90, 205, 255, the same blue as the driver-steering arc), no ring. (4) The big model is driving with openpilot engaged (`ui_state.engaged`: `selfdriveState.enabled`, already read by the UI): a green jet (80, 235, 30) inside a ring of the same green, 5 px on the comma 3X and 2 px on the comma 4. In Experimental Mode (`selfdriveState.experimentalMode`) steps 3 and 4 change so Chill and Experimental read apart: step 3 is an orange-yellow jet (255, 160, 0, `#FFA000`), no ring, and step 4 is a purple jet inside a purple ring (150, 100, 255: the steering arc purple, which was the Experimental Mode screen border's colour before the border was dimmed to (112, 92, 153) for night driving; on the small dark button it reads at about 5.0:1, the dimmed border purple only 3.3:1). Steps 1 and 2 are the same in both modes. Every step tints one white jet picture. On the comma 3X it is right of the driver monitor icon (mirrored for a right-hand drive car); on the comma 4 it is a 40 px button above the no-GPS spot. It reads the setting and Jetlink's own progress record (`JetlinkProgress`, which Jetlink publishes for the UI) in the UI's existing params thread, and `modelV2` from its own SubMaster: no new thread or timer. Display only (`selfdrive/ui/onroad/bogpilot/jetlink_icon.py`).
- Read-only "Big model: <name>, <state>" line under the Jetlink row on both the comma 3X and the comma 4, shown only while the
  mode is not Off. It reuses the status text's once-a-second Jetlink status read (one read a second shared by both).
- BogPilot > Driving Controls > JETLINK MODEL (shown only while `JetlinkLink` is not 0; the comma 4 mirrors it): the big model pick
  with - and + over the comma's copy of Jetlink's model index, Default first. A pick is confirmed and written (with the car on too: it is used after the car restarts, with the reboot prompt once per visit),
  and shared with Jetlink through `JetlinkBigModel` (`Keys.big_model`); Default removes it so the computer's pick, else Jetlink's
  default, runs. "Refresh model list" fetches the index only when tapped. Nothing on the page polls.
- Comma-side download (Jetlink's fallback when the computer has no copy and cannot fetch it): Jetlink's own download, unchanged, in
  its provisioning run and in the fetch run Jetlink 0.11.0 added. It runs parked or driving, over Wi-Fi or cellular, in pieces over
  several connections that resume after a drop, and Jetlink refuses it when the comma does not have the room. BogPilot adds only
  Cancel / Resume (`JetlinkDownloadPaused`: stops the download and holds it, the partial download stays, and a held fetch run waits
  for Resume by itself) and the state in `JetlinkDownload`, which shows in the status text, the Big model line and the page.
  `openpilot/jetlink_download.py` wraps Jetlink's download for that.
- Early warp (`camera_clients`, about 20 lines in the adapter): on by default, off with Developer > Jetlink
  early warp (`JetlinkEarlyWarp`). Jetlink asks for the cameras only when it joins (link on) and warps ahead only while the big
  model drives, so with the link off it costs nothing. While the big model drives it costs a thread in modeld that waits on the
  camera buffer, two extra camera clients, cache invalidation of the camera memory and a short GPU table relearn (about
  4 frames of about 5 ms) after a calibration change. `JETLINK_AHEAD=0` in modeld's environment turns it off too.
- Behavior Conditioning Model (Jetlink 0.11.0): comma's behavior-conditioned models take one more input, `behavior_cond`, which
  comma's modeld sets to 1.0. BogPilot's modeld does not run such a model itself and has no value for it, so Jetlink sends the value
  comma's modeld gives it at the model's commit, from Jetlink's model index (1.0), and the computer stages it after the usual three
  values (`jetlink/spec.py`, `jetlink/openpilot/link.py`, `jetlink/openpilot/model_state.py`). No openpilot-side change is needed. A model
  that takes an input Jetlink cannot fill (the index has no value for it, it is more than a few values, or the computer's Jetlink is
  older and does not stage it) is refused before it joins (progress code `model_unsupported`, icon step 1) and the small model drives.
- Jetlink 0.11.0's fetch run (`jetlink/openpilot/fetch.py`), the comma's own download of the pick while a Jetson or Mac is linked, runs as
  upstream built it, parked or driving and over any network (see the comma-side download below). Jetlink's own fetch record
  (`JetlinkFetch`) is not kept (`KEYS.fetch` is None): `JetlinkDownload` shows the download, and no params key was added for it.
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
