#pragma once

// comma 3 (tici) internal panda, STM32F4: classic CAN only, 8-byte frames.
// Layout copied from opendbc/safety/can.h (comma.ai, MIT). Only CANPACKET_DATA_SIZE_MAX differs.
// The F4 build puts this directory first on the include path, so every
// #include "opendbc/safety/can.h" (safety.h, ignition.h, board code) resolves here.
// Kept flat, without #ifdef, so host test tools can parse it.

static const unsigned char dlc_to_len[] = {0U, 1U, 2U, 3U, 4U, 5U, 6U, 7U, 8U, 12U, 16U, 20U, 24U, 32U, 48U, 64U};

#define CANPACKET_HEAD_SIZE 6U  // non-data portion of CANPacket_t
#define CANPACKET_DATA_SIZE_MAX 8U

typedef struct {
  unsigned char fd : 1;
  unsigned char bus : 3;
  unsigned char data_len_code : 4;  // lookup length with dlc_to_len
  unsigned char rejected : 1;
  unsigned char returned : 1;
  unsigned char extended : 1;
  unsigned int addr : 29;
  unsigned char checksum;
  unsigned char data[CANPACKET_DATA_SIZE_MAX];
} __attribute__((packed, aligned(4))) CANPacket_t;

#define GET_LEN(msg) (dlc_to_len[(msg)->data_len_code])

// The F4 RAM budget is sized for 16-byte packets (rx/tx rings); a larger struct must fail the build.
_Static_assert(sizeof(CANPacket_t) == 16U, "F4 CANPacket_t must be 16 bytes (8-byte classic CAN)");
