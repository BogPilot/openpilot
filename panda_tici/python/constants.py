"""comma 3 internal panda ("dos", STM32F413) constants.

Values are comma's, from release-tici panda (MIT): python/constants.py (F4Config), python/__init__.py (USB IDs,
hardware types), board/config.h, board/health.h. Only the F4 is described: this tree has no H7 path.
"""
import os

PANDA_TICI_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
FW_DIR = os.path.join(PANDA_TICI_DIR, 'board', 'obj')
APP_FN = 'panda.bin.signed'          # written by panda_tici/SConscript: ./board/obj/panda.bin.signed
BOOTSTUB_FN = 'bootstub.panda.bin'   # written by panda_tici/SConscript: ./board/obj/bootstub.panda.bin
VERSION_FN = 'version'               # written by panda_tici/SConscript: ./board/obj/version
APP_IMAGE = os.path.join(FW_DIR, APP_FN)
BOOTSTUB_IMAGE = os.path.join(FW_DIR, BOOTSTUB_FN)
VERSION_FILE = os.path.join(FW_DIR, VERSION_FN)

# USB identity (board/config.h)
USB_VID = 0x3801
USB_VID_LEGACY = 0xBBAA            # older panda firmware enumerates with this vendor id
USB_VIDS = (USB_VID, USB_VID_LEGACY)  # discovery accepts both; a legacy panda is then reflashed
USB_PID_APP = 0xDDCC
USB_PID_BOOTSTUB = 0xDDEE
ST_DFU_VID = 0x0483
ST_DFU_PID = 0xDF11

# hardware types (board/boards/board_declarations.h)
HW_TYPE_UNKNOWN = 0
HW_TYPE_DOS = 6
HW_TYPE_RED_PANDA = 7
HW_TYPE_RED_PANDA_V2 = 8
HW_TYPE_TRES = 9
HW_TYPE_CUATRO = 10
ACCEPTED_HW_TYPE = HW_TYPE_DOS   # the only panda this tree talks to, flashes or recovers

# protocol (board/health.h, board/can_declarations.h; pinned by tests/safety_f4/test_f4_protocol_constants.py)
HEALTH_PACKET_VERSION = 16
CAN_PACKET_VERSION = 4
CAN_HEALTH_PACKET_VERSION = 5
PACKET_VERSIONS = (HEALTH_PACKET_VERSION, CAN_PACKET_VERSION, CAN_HEALTH_PACKET_VERSION)
HEALTH_SIZE = 58
CAN_HEALTH_SIZE = 64
# struct health_t, packed, little endian, field for field
HEALTH_FORMAT = '<IIIIIIIIBBBBBHBBBHfBBHBHHB'
HEALTH_FIELDS = (
  'uptime', 'voltage', 'current', 'safety_tx_blocked', 'safety_rx_invalid', 'tx_buffer_overflow',
  'rx_buffer_overflow', 'faults', 'ignition_line', 'ignition_can', 'controls_allowed', 'car_harness_status',
  'safety_mode', 'safety_param', 'fault_status', 'power_save_enabled', 'heartbeat_lost',
  'alternative_experience', 'interrupt_load', 'fan_power', 'safety_rx_checks_invalid', 'spi_error_count',
  'fan_stall_count', 'sbu1_voltage_mV', 'sbu2_voltage_mV', 'som_reset_triggered',
)

# vendor control requests (board/main_comms.h, board/flasher.h)
REQUEST_IN = 0xC0    # libusb ENDPOINT_IN | TYPE_VENDOR | RECIPIENT_DEVICE
REQUEST_OUT = 0x40   # libusb ENDPOINT_OUT | TYPE_VENDOR | RECIPIENT_DEVICE
REQ_FLASHER_ECHO = 0xB0
REQ_UNLOCK_FLASH = 0xB1
REQ_ERASE_SECTOR = 0xB2
REQ_HW_TYPE = 0xC1
REQ_ENTER_BOOT = 0xD1     # value 1: bootstub, value 0: ST bootloader
REQ_HEALTH = 0xD2
REQ_SIGNATURE_1 = 0xD3
REQ_SIGNATURE_2 = 0xD4
REQ_VERSION = 0xD6
REQ_RESET = 0xD8
REQ_PACKET_VERSIONS = 0xDD
FLASHER_MAGIC = b'\xde\xad\xd0\x0d'
FLASH_ENDPOINT = 2
FLASH_STEP = 0x10
SIGNATURE_LEN = 128
VERSION_MAX = 64

# STM32F413 flash (comma F4Config)
SECTOR_SIZES = tuple([0x4000] * 4 + [0x10000] + [0x20000] * 11)
BOOTSTUB_ADDRESS = 0x08000000
APP_ADDRESS = 0x08004000
BOOTSTUB_MAX_BYTES = SECTOR_SIZES[0]
APP_LAST_SECTOR_MAX = 6                       # comma flash_static: last_sector < 7
APP_MAX_BYTES = sum(SECTOR_SIZES[1:APP_LAST_SECTOR_MAX + 1])   # 0x5C000, same limit as the post-link gate
DFU_BLOCK_SIZE = 0x800
DFU_FLASH_LAYOUT = '04*016Kg,01*064Kg,011*128Kg'   # "@Internal Flash  /0x08000000/<layout>" on an F413
