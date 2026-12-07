# Jetlink (large driving model on an attached computer)

Jetlink is an experimental, off-by-default option. It lets the comma run openpilot's large driving model on a computer plugged
into the comma's USB-C port, instead of only the small model on the comma itself. The comma side comes from the Jetlink
project (https://github.com/zoompilot/jetlink, MIT, see `jetlink/LICENSE`); the package is vendored unmodified in `jetlink/`, with its
license in `jetlink/LICENSE`. The computer side (a Jetson, an Apple silicon Mac, a Linux PC with an NVIDIA GPU, or an iPhone or
Android phone running the Jetlink app) and its setup guides are in the Jetlink project.

## For the driver

- Developer settings has a Jetlink switch, on the comma 3X and the comma 4. It only changes with the car off. Off is the default.
- With it on, the comma presents itself to the computer over USB, and the computer runs the big model on each camera frame.
- The big model joins only while openpilot is not engaged. The comma says when it is ready, and a short no-engage moment follows the
  switch. If the link drops or lags while engaged, the comma says TAKE CONTROL and keeps driving on the small model, still engaged.
- The comma must be powered by the car (the harness or its own power port), never by the computer. While the switch is on, Jetlink
  holds the USB port, so ADB over USB is not available.
- Jetlink has only been tested by its authors on the comma 4. The comma 3X shares the kernel and is expected to work but is untested.

## What BogPilot changed

- `openpilot/jetlink_adapter.py`: the adapter module, written to Jetlink's API 3. It imports only the standard library at top level.
- `JetlinkLink`, `JetlinkProgress`, `JetlinkSpec`, `JetlinkChargePhone` and `Offroad_JetlinkUnavailable` params (the prebuilt params
  library was rebuilt for them).
- manager runs the gadget daemon `jetlinkd` only while `JetlinkLink` is on, and starts it again if it dies. selfdrived never
  counts it as a missing process, so a dead daemon cannot block engaging.
- modeld: a computer on the USB-C port does not count as a chestnut while the link is on; Jetlink prepares and attaches the joining
  model; the frame drop ratio is handed to the model; a handback restarts the filter warmup.
- selfdrived: the swap events (`bigModelLoading` for the no-engage moment, `jetlinkOffer`, `jetlinkLost`, `jetlinkReady`).
- hardwared: asks Jetlink to power off an always-on computer with the comma (on a power-off only, capped at 30 s) and shows
  `Offroad_JetlinkUnavailable` when a link that was turned on cannot run.
- `launch_chffrplus.sh`: with the setting on, one `jetlink-root.sh boot` call cuts the comma's draw from the USB-C port before the daemon starts.
- Driving-model selector: with Jetlink on, an alternate small driving model is not used (stock small model), as for a chestnut.
- Not wired: the optional early warp (extra camera clients) and sharing the driving-model pick with Jetlink (`JetlinkBigModel`).
  Jetlink runs the model picked on the attached computer, else its default.

## With the switch off (the default)

No Jetlink process runs, the adapter is never bound, and the hooks answer as if the link were off. The only cost is one small file
read a second in manager, selfdrived and hardwared, and a few attribute reads per modeld frame.

## What Jetlink does as root (only with the switch on)

`jetlink/comma/jetlink-root.sh`, run with `sudo -n`, sets up the USB gadget, the port's power role and draw, receive-side CPU
steering for the cable, and a few dirty-memory sysctls. It never touches panda or the safety code. See its header.

## Network use (only with the switch on)

The comma fetches the model index (raw.githubusercontent.com) and the large model's ONNX (comma's Hugging Face and GitLab LFS
storage) when the link is provisioned. The computer side downloads models too. Nothing is sent about the car, the driver or drives.
