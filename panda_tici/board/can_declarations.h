#pragma once

// bump this when changing the CAN packet
#define CAN_PACKET_VERSION 4

// CANPacket_t, CANPACKET_HEAD_SIZE, CANPACKET_DATA_SIZE_MAX, dlc_to_len and GET_LEN come from the
// 8-byte F4 shim of the live opendbc header (board/f4_shim/opendbc/safety/can.h, first on the include path).
// This tree builds classic CAN only: there is no CANFD define.
#include "opendbc/safety/can.h"
// Fail the build if the live 64-byte header was picked up instead of the shim (include path order).
_Static_assert(CANPACKET_DATA_SIZE_MAX == 8U, "panda_tici needs the 8-byte can.h shim first on the include path");
_Static_assert(sizeof(CANPacket_t) == 16U, "panda_tici CAN packet must be 16 bytes");

#define GET_BUS(msg) ((msg)->bus)
#define GET_ADDR(msg) ((msg)->addr)
