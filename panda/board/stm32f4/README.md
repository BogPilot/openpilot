# STM32F4 (black panda) support

The files in this folder, board/drivers/bxcan.h, board/drivers/bxcan_declarations.h and
board/boards/black.h come from comma.ai's panda (https://github.com/commaai/panda, MIT license,
Copyright (c) 2016, Comma.ai, Inc., see panda/LICENSE):

- board/stm32f4/ (including the CMSIS and ST headers in inc/, which keep their own notices),
  bxcan.h and bxcan_declarations.h: commit 3dc21386239e3073a623156b75901aa302340d6c, the last
  commit before comma removed F4 support in 1ce986f7 ("bye bye f4", 2025-08-26).
- black.h and the black panda detection in board.h: commit f849893bdcfc6cd05d4547d64d2802b5a83f409c,
  the last commit before comma removed the white and black pandas in 3d272335 (2025-07-19).

BogPilot changes: adapted to the current board structure, header layout and CAN packet (64-byte
CANPacket_t from opendbc, so the F4 CAN queues are smaller), a classic-CAN-only transmit guard in bxCAN,
stand-ins for H7-only drivers (SPI, sound, temperature sensor, clock source output, stop mode), a reset cookie location and a
RAM fit check in the linker script. Only the black panda is detected; dos, white, grey and uno stay unknown.
The safety code is shared with the H7 build and unchanged.
