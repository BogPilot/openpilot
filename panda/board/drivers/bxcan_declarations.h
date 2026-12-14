#pragma once

// IRQ numbers per CAN core, used for the CAN health packet
#define CAN_IRQS_ARRAY_SIZE 3
extern uint8_t can_irq_number[PANDA_CAN_CNT][CAN_IRQS_ARRAY_SIZE];

