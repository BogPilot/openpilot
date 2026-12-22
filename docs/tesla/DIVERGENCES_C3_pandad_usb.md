# comma 3 (tici): pandad over USB to the internal F4 panda — divergences

References: comma openpilot release-tici `551d0884` (MIT): `selfdrive/pandad/panda_comms.{h,cc}`, `panda.cc`,
`pandad.cc`, `SConscript`, `panda/board/health.h`, `panda/python/__init__.py` (struct formats and `F4_DEVICES`) and
`system/hardware/tici/hardware.py` (`initialize_hardware()`, "pandad core"). Firmware side: our `panda_tici` F4
firmware (commits `46660463` and `2a1e0ab`) and its F4 USB protocol contract (v2), read only. Divergence from
`bogpilot-tesla-fix`, whose pandad talks SPI to an H7 panda (comma 3X) and so finds no panda on a comma 3. Index
entry for `DIVERGENCES_C3.md`.

## Why
- The comma 3 internal panda is an STM32F413 (F4) on USB (VID `0x3801`, PID `0xddcc` application, `0xddee`
  bootstub: release-tici `panda_comms.cc`). Without a USB transport pandad never connects: no CAN, no car, no engage.
- The F4 firmware speaks the older protocol: health v16 (58 bytes), CAN health v5 (64 bytes), a 3-byte `0xdd` reply
  `[16, 4, 5]`, classic CAN only, debug serial on `0xe0`. The H7 code would misread all of these.

## Ours
- `panda_comms_usb.{h,cc}`: release-tici's USB handle (libusb) with a credit header; ids come from `panda_f4.h`, and
  the handle records the USB product id it matched. The SPI transport (`spi.cc`, `panda_comms.h`) stays in the tree
  but is not built. `SConscript` links `usb-1.0`, and `SConstruct` allows it as a system library.
- `panda_f4.h`: release-tici's `health.h` block copied byte for byte (`HEALTH_PACKET_VERSION 16`, `health_t`,
  `CAN_HEALTH_PACKET_VERSION 5`, `can_health_t`; sha256 pinned by test), plus `CAN_PACKET_VERSION 4`, `HW_TYPE_DOS 6`,
  the USB ids and the packet sizes 58/64 with `static_assert`s. Each value is cited to its firmware source: health.h:3
  and :33, `can_declarations.h:4`, `boards/board_declarations.h:53-58`, `stm32f4/board.h:19`, and the `0xdd` reply
  order in `main_comms.h:229-233` (health, CAN packet, CAN health). A host test compares the struct offsets with the
  release-tici python formats and, when the firmware headers are given, with the firmware itself.
- Identity gate (`Panda::init_checked`, contract v2): before anything is written, pandad reads `0xc1` and `0xdd` and
  accepts only when all hold: USB PID `0xddcc`, an F4 board (release-tici `F4_DEVICES`), hw type 6 (dos), a 1-byte hw
  reply, and exactly `[16, 4, 5]` in a 3-byte reply. Hw types 0, 7, 8, 9, 10 and every other value, the bootstub, and
  short, long or failed replies are refused. On refusal pandad logs the reason (rate limited), the constructor throws
  before any write, no safety mode is set (the panda stays in its power-on SILENT mode), and no panda state is
  published, so openpilot cannot engage. pandad retries every 100 ms as before.
- Health and EP0 control-read invariant: `0xd2` requests exact `HEALTH_PACKET_SIZE` (58 bytes) and must return
  exactly 58 bytes; `0xc2` requests exact `CAN_HEALTH_PACKET_SIZE` (64 bytes, `USBPACKET_MAX_SIZE`) and must return
  exactly 64 bytes; any other length is refused (no state that cycle). EP0 control reads must never pad `wLength`
  past the firmware reply size: on Full-Speed USB EP0 (`wMaxPacketSize = 64`), the F4 USB driver
  (`panda_tici/board/drivers/usb.h`) sends `MIN(resp_len, wLength)` with no trailing zero-length packet (ZLP), so
  requesting `wLength > 64` for a 64-byte reply deadlocks `libusb_control_transfer` (`TIMEOUT = 0`). The panda state fields come from the v16 struct as in release-tici `pandad.cc`: the ignition, controls
  allowed, power save, heartbeat lost and rx-checks fields are byte flags, the interrupt load is a float fraction.
  The v16 struct has no NMI, hardfault or sound fields, so those stay at their defaults. The fan stall count is not
  set because this schema only keeps it in a deprecated slot.
- Classic CAN only: `set_can_fd_auto`, `set_data_speed_kbps` and `set_canfd_non_iso` log and send nothing (`0xe8`,
  `0xf9`, `0xfc` are never sent); `connect()` no longer turns CAN FD on. Frames longer than 8 bytes are dropped
  before packing (the firmware drops them too) instead of asserting.
- Debug serial reads use `0xe0` (release-tici `panda.cc`). The firmware-match check looks only at the F4 image
  `panda_tici/board/obj/panda.bin.signed`.
- Safety modes are unchanged: SILENT, ELM327 and the Tesla model with the same parameters, set only after the gate.
- `hardware.py`: on a comma 3 the `xhci-hcd:usb3` and `xhci-hcd:usb1` interrupts go to core 3 next to pandad, with
  release-tici's IRQ names and its `"tici" in get_device_type()` gate. Other devices are unchanged.

## Not done / needs a device or build
- Resolved: `openpilot/selfdrive/pandad/pandad` is the checked-in libusb ARM64 build for AGNOS 18.4 userspace
  (sha256 `b7cfb632b655ddd5a0d43d911f049bca4427b099dcf3e444f5e31291579dbfe7` at that rebuild; the current
  committed `pandad` is sha256 `e829be164cb0b8b57a1a519155e6b0d87d366e884bfded8917bc3a57c275e48a`, rebuilt with second-panda support).
- libusb must be present on the comma 3 OS image; not checked on a device.
- The gate, USB transfers, health decoding and IRQ pinning have only been tested on the host with a fake transport.
- Resolved: `pandad.py` must not flash a comma 3 panda. `flash_panda()` now starts with `require_c3_flasher()`, which
  raises `C3FlashRefused` before any reset, DFU, erase or write unless the `panda_tici` python package and its images
  are present and valid. The `panda_tici` images are committed, so the internal panda is flashed with them when it is out of date.
- Resolved: the firmware image path. `panda_tici/board/obj/panda.bin.signed` is the path used by the `panda_tici`
  build, the C++ `up_to_date()` check and the python side.
- `tests/test_pandad_canprotocol.cc` (built only with extras) still has a RED_PANDA case with CAN FD frames, which
  the comma 3 build now drops; the host test `test_c3_pandad_panda.py` covers packing for the dos panda.
- The SPI device tests in `selfdrive/pandad/tests` do not apply to the comma 3.

## Tests
`tools/bogpilot/tests/test_c3_pandad_f4_protocol.py`, `test_c3_pandad_usb_transport.py`, `test_c3_pandad_panda.py`
(fake transport: accept path, every refusal case with no writes, exact health lengths, no CAN FD, serial request,
safety calls, CAN frame wire format), `test_c3_pandad_state.py` and `test_c3_pandad_usb_irq.py`.
