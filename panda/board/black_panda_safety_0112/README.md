# External black panda: frozen 0.11.2-era safety source

This folder is a pinned, byte-for-byte copy of the panda safety code
(opendbc/safety: the core headers and modes/) from BogPilot 0.11.2,
commit e3685bed (git tree b0bcafa4b3b6e1b6e681b44834580bc57ff50f40).

The external black panda stays on this code. The internal panda moved to
openpilot 1.0's two-copy safety design (opendbc_repo/opendbc/safety), so the
two must not share files any more. Nothing in this branch builds or includes
this folder: it is the source to build the black panda firmware from, with
the black panda firmware tree, and to compare against.

Do not edit these files to follow the internal panda. A change here is a
change to the frozen black panda safety and needs its own review.

## Can openpilot 1.0's phone-side panda software talk to the frozen firmware?

- pandad (the C++ process on the device) only talks to the internal panda over
  SPI, in 0.11.2 and in 1.0. It never talks to an external USB panda, so 1.0
  changes nothing there.
- Health packet: the health_t layout is the same in 1.0. 1.0 only adds flag
  bit 9 (HEALTH_FLAG_HEARTBEAT_DISABLED), which the frozen firmware never sets.
- CAN packet: the CANPacket_t layout is the same in 1.0.
- Packet version check: the panda Python library computes
  HEALTH_PACKET_VERSION and CAN_PACKET_VERSION as hashes of board/health.h and
  opendbc/safety/can.h. 1.0 changed both files (a new flag line and include
  guards), so the 1.0 Python library reports a version mismatch on health(),
  can_health(), can_send_many() and can_recv() against the frozen firmware.
  This only affects USB tools that use that library (for example a PC script
  or the panda jungle tools), not the device processes.
- Fault bits: 1.0 dropped two firmware faults (bit 8, SPI DMA interrupt rate,
  and bit 20, clock source interrupt rate) and added new ones at unused bits
  (9-14, 16, 17, 28-30). The log message enum keeps every old position, so
  faults reported by the frozen firmware decode to the same names.
