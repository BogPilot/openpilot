#include "selfdrive/pandad/panda.h"

#include <unistd.h>

#include <cassert>
#include <stdexcept>
#include <vector>

#include "openpilot/cereal/messaging/messaging.h"
#include "common/swaglog.h"
#include "common/util.h"

const bool PANDAD_MAXOUT = getenv("PANDAD_MAXOUT") != nullptr;

Panda::Panda(std::string serial, uint32_t bus_offset_) : bus_offset(bus_offset_) {
  handle = std::make_unique<PandaUsbHandle>(serial);
  LOGW("connected to %s over USB", serial.c_str());
  init_checked();
}

Panda::Panda(std::unique_ptr<PandaCommsHandle> comms, uint32_t bus_offset_) : handle(std::move(comms)), bus_offset(bus_offset_) {
  init_checked();
}

// comma 3: only the internal F4 panda (application firmware, board type dos, versions [16, 4, 5]) is used. The
// check runs before anything else is sent: on refusal no safety mode is set, so the panda stays in its power-on
// SILENT mode, the constructor throws and pandad keeps retrying without ever publishing a panda state, so
// openpilot cannot engage. Values: selfdrive/pandad/panda_f4.h.
void Panda::init_checked() {
  uint8_t hw[2] = {0};
  int hw_len = handle->control_read(0xc1, 0, 0, hw, sizeof(hw));

  if (bus_offset == 0) {
    uint8_t versions[8] = {0};  // larger than the 3-byte reply, so a longer reply is seen and refused
    int versions_len = handle->control_read(0xdd, 0, 0, versions, sizeof(versions));

    refusal = f4_identity_check(handle->usb_pid, hw_len, hw[0], versions_len, versions);
    if (refusal != F4Refusal::NONE) {
      LOGE_100("panda refused: %s (pid 0x%04x, hw type %u, %d hw bytes, %d version bytes: %u %u %u)",
               f4_refusal_name(refusal), handle->usb_pid, hw[0], hw_len, versions_len, versions[0], versions[1], versions[2]);
      throw std::runtime_error(std::string("panda refused: ") + f4_refusal_name(refusal));
    }
  } else {
    refusal = external_identity_check(handle->usb_pid, hw_len, hw[0]);
    if (refusal != F4Refusal::NONE) {
      LOGE_100("external panda refused: %s (pid 0x%04x, hw type %u, %d hw bytes)",
               f4_refusal_name(refusal), handle->usb_pid, hw[0], hw_len);
      throw std::runtime_error(std::string("external panda refused: ") + f4_refusal_name(refusal));
    }
  }

  hw_type = (cereal::PandaState::PandaType)(hw[0]);
  can_reset_communications();
}

bool Panda::connected() {
  return handle->connected;
}

bool Panda::comms_healthy() {
  return handle->comms_healthy;
}

bool Panda::is_internal() {
  return hw_type == cereal::PandaState::PandaType::DOS;
}

std::string Panda::hw_serial() {
  return handle->hw_serial;
}

std::vector<std::string> Panda::list() {
  return PandaUsbHandle::list();
}

void Panda::set_safety_model(cereal::CarParams::SafetyModel safety_model, uint16_t safety_param) {
  handle->control_write(0xdc, (uint16_t)safety_model, safety_param);
}

void Panda::set_alternative_experience(uint16_t alternative_experience) {
  handle->control_write(0xdf, alternative_experience, 0);
}

std::string Panda::serial_read(int port_number) {
  std::string ret;
  char buffer[USBPACKET_MAX_SIZE] = {};

  while (true) {
    // F4 firmware: 0xe0 reads the debug serial ring (release-tici panda.cc and panda/board/main_comms.h)
    int bytes_read = handle->control_read(0xe0, port_number, 0, (unsigned char *)buffer, USBPACKET_MAX_SIZE);
    if (bytes_read <= 0) {
      break;
    }
    ret.append(buffer, bytes_read);
  }

  return ret;
}

void Panda::set_uart_baud(int uart, int rate) {
  handle->control_write(0xe4, uart, int(rate / 300));
}

cereal::PandaState::PandaType Panda::get_hw_type() {
  unsigned char hw_query[2] = {0};
  int len = handle->control_read(0xc1, 0, 0, hw_query, sizeof(hw_query));
  return len == 1 ? (cereal::PandaState::PandaType)(hw_query[0]) : cereal::PandaState::PandaType::UNKNOWN;
}

void Panda::set_fan_speed(uint16_t fan_speed) {
  handle->control_write(0xb1, fan_speed, 0);
}

uint16_t Panda::get_fan_speed() {
  uint16_t fan_speed_rpm = 0;
  handle->control_read(0xb2, 0, 0, (unsigned char*)&fan_speed_rpm, sizeof(fan_speed_rpm));
  return fan_speed_rpm;
}

void Panda::set_ir_pwr(uint16_t ir_pwr) {
  handle->control_write(0xb0, ir_pwr, 0);
}

std::optional<health_t> Panda::get_state() {
  if (is_internal()) {
    // the whole v16 struct or nothing: request exact HEALTH_PACKET_SIZE (<= 64-byte EP0 packet)
    uint8_t buf[HEALTH_PACKET_SIZE] = {0};
    int len = handle->control_read(0xd2, 0, 0, buf, sizeof(buf));
    if (!f4_health_len_ok(len)) {
      LOGE_100("panda health reply refused: %d bytes", len);
      return std::nullopt;
    }
    health_t health;
    memcpy(&health, buf, sizeof(health));
    return health;
  }
  // External second panda (black panda F4 or external H7): firmware built from panda/board/health.h (44 bytes)
  uint8_t buf[EXTERNAL_HEALTH_PACKET_SIZE] = {0};
  int len = handle->control_read(0xd2, 0, 0, buf, sizeof(buf));
  if (len != (int)EXTERNAL_HEALTH_PACKET_SIZE) {
    LOGE_100("external panda health reply refused: %d bytes", len);
    return std::nullopt;
  }
  external_health_t ext;
  memcpy(&ext, buf, sizeof(ext));
  return external_health_to_v16(ext);
}

std::optional<can_health_t> Panda::get_can_state(uint16_t can_number) {
  // the whole v5 struct or nothing: request exact CAN_HEALTH_PACKET_SIZE (64 bytes, Full-Speed EP0
  // wMaxPacketSize). The F4 USB driver sends no trailing ZLP, so wLength > 64 deadlocks EP0.
  uint8_t buf[CAN_HEALTH_PACKET_SIZE] = {0};
  int len = handle->control_read(0xc2, can_number, 0, buf, sizeof(buf));
  if (!f4_can_health_len_ok(len)) {
    LOGE_100("panda CAN health reply refused: bus %u, %d bytes", can_number, len);
    return std::nullopt;
  }
  can_health_t can_health;
  memcpy(&can_health, buf, sizeof(can_health));
  return can_health;
}

void Panda::set_loopback(bool loopback) {
  handle->control_write(0xe5, loopback, 0);
}

std::optional<std::vector<uint8_t>> Panda::get_firmware_version() {
  std::vector<uint8_t> fw_sig_buf(128);
  int read_1 = handle->control_read(0xd3, 0, 0, &fw_sig_buf[0], 64);
  int read_2 = handle->control_read(0xd4, 0, 0, &fw_sig_buf[64], 64);
  return ((read_1 == 64) && (read_2 == 64)) ? std::make_optional(fw_sig_buf) : std::nullopt;
}

std::optional<std::string> Panda::get_serial() {
  char serial_buf[17] = {'\0'};
  int err = handle->control_read(0xd0, 0, 0, (uint8_t*)serial_buf, 16);
  return err >= 0 ? std::make_optional(serial_buf) : std::nullopt;
}

bool Panda::up_to_date() {
  if (auto fw_sig = get_firmware_version()) {
    if (is_internal()) {
      // comma 3 internal panda: the F4 image built by panda_tici
      auto content = util::read_file("../../../panda_tici/board/obj/panda.bin.signed");
      if (content.size() >= fw_sig->size() &&
          memcmp(content.data() + content.size() - fw_sig->size(), fw_sig->data(), fw_sig->size()) == 0) {
        return true;
      }
    } else {
      // External second panda: black panda (F4) or external H7 image built by panda/
      const char *fn = (hw_type == cereal::PandaState::PandaType::BLACK_PANDA) ? "panda.bin.signed" : "panda_h7.bin.signed";
      auto content = util::read_file(std::string("../../../panda/board/obj/") + fn);
      if (content.size() >= fw_sig->size() &&
          memcmp(content.data() + content.size() - fw_sig->size(), fw_sig->data(), fw_sig->size()) == 0) {
        return true;
      }
    }
  }
  return false;
}

void Panda::set_power_saving(bool power_saving) {
  handle->control_write(0xe7, power_saving, 0);
}

void Panda::enable_deepsleep() {
  handle->control_write(0xfb, 0, 0);
}

void Panda::send_heartbeat(bool engaged) {
  handle->control_write(0xf3, engaged, 0);
}

void Panda::set_can_speed_kbps(uint16_t bus, uint16_t speed) {
  handle->control_write(0xde, bus, (speed * 10));
}

// Classic CAN only on the internal F4 (dos) and black panda (F4); external H7 supports CAN FD auto.
void Panda::set_can_fd_auto(uint16_t bus, bool enabled) {
  if (is_internal() || hw_type == cereal::PandaState::PandaType::BLACK_PANDA) {
    LOGE("CAN FD auto not supported on classic-CAN F4 panda (bus %u)", bus);
    return;
  }
  handle->control_write(0xe8, bus, enabled);
}

void Panda::set_data_speed_kbps(uint16_t bus, uint16_t speed) {
  LOGE("CAN FD data speed not supported on the comma 3 panda (bus %u)", bus);
}

void Panda::set_canfd_non_iso(uint16_t bus, bool non_iso) {
  LOGE("CAN FD non-ISO not supported on the comma 3 panda (bus %u)", bus);
}

static uint8_t len_to_dlc(uint8_t len) {
  if (len <= 8) {
    return len;
  }
  if (len <= 24) {
    return 8 + ((len - 8) / 4) + ((len % 4) ? 1 : 0);
  } else {
    return 11 + (len / 16) + ((len % 16) ? 1 : 0);
  }
}

void Panda::pack_can_buffer(const capnp::List<cereal::CanData>::Reader &can_data_list,
                            std::function<void(uint8_t *, size_t)> write_func) {
  int32_t pos = 0;
  uint8_t send_buf[2 * USB_TX_SOFT_LIMIT];

  for (const auto &cmsg : can_data_list) {
    // check if the message is intended for this panda: its buses are bus_offset .. bus_offset + 3
    uint32_t src = cmsg.getSrc();
    if (src < bus_offset || src >= bus_offset + PANDA_BUS_OFFSET) {
      continue;
    }
    uint8_t bus = src - bus_offset;
    auto can_data = cmsg.getDat();
    if ((is_internal() || hw_type == cereal::PandaState::PandaType::BLACK_PANDA) && !f4_can_data_len_ok(can_data.size())) {
      // classic CAN only: a frame longer than 8 bytes is dropped here (the firmware would drop it too)
      LOGE_100("CAN frame too long for classic-CAN panda: 0x%x, %zu bytes", cmsg.getAddress(), can_data.size());
      continue;
    }
    uint8_t data_len_code = len_to_dlc(can_data.size());
    assert(can_data.size() == dlc_to_len[data_len_code]);

    can_header header = {};
    header.addr = cmsg.getAddress();
    header.extended = (cmsg.getAddress() >= 0x800) ? 1 : 0;
    header.data_len_code = data_len_code;
    header.bus = bus;
    header.checksum = 0;

    memcpy(&send_buf[pos], (uint8_t *)&header, sizeof(can_header));
    memcpy(&send_buf[pos + sizeof(can_header)], (uint8_t *)can_data.begin(), can_data.size());
    uint32_t msg_size = sizeof(can_header) + can_data.size();

    // set checksum
    ((can_header *) &send_buf[pos])->checksum = calculate_checksum(&send_buf[pos], msg_size);

    pos += msg_size;

    if (pos >= USB_TX_SOFT_LIMIT) {
      write_func(send_buf, pos);
      pos = 0;
    }
  }

  // send remaining packets
  if (pos > 0) write_func(send_buf, pos);
}

void Panda::can_send(const capnp::List<cereal::CanData>::Reader &can_data_list) {
  pack_can_buffer(can_data_list, [=](uint8_t* data, size_t size) {
    handle->bulk_write(3, data, size, 5);
  });
}

bool Panda::can_receive(std::vector<can_frame>& out_vec) {
  // Check if enough space left in buffer to store RECV_SIZE data
  assert(receive_buffer_size + RECV_SIZE <= sizeof(receive_buffer));

  int recv = handle->bulk_read(0x81, &receive_buffer[receive_buffer_size], RECV_SIZE);
  if (!comms_healthy()) {
    return false;
  }

  if (PANDAD_MAXOUT) {
    static uint8_t junk[RECV_SIZE];
    handle->bulk_read(0xab, junk, RECV_SIZE - recv);
  }

  bool ret = true;
  if (recv > 0) {
    receive_buffer_size += recv;
    ret = unpack_can_buffer(receive_buffer, receive_buffer_size, out_vec);
  }
  return ret;
}

void Panda::can_reset_communications() {
  handle->control_write(0xc0, 0, 0);
}

bool Panda::unpack_can_buffer(uint8_t *data, uint32_t &size, std::vector<can_frame> &out_vec) {
  int pos = 0;

  while (pos <= size - sizeof(can_header)) {
    can_header header;
    memcpy(&header, &data[pos], sizeof(can_header));

    const uint8_t data_len = dlc_to_len[header.data_len_code];
    if (pos + sizeof(can_header) + data_len > size) {
      // we don't have all the data for this message yet
      break;
    }

    if (calculate_checksum(&data[pos], sizeof(can_header) + data_len) != 0) {
      LOGE("Panda CAN checksum failed");
      size = 0;
      can_reset_communications();
      return false;
    }

    can_frame &canData = out_vec.emplace_back();
    canData.address = header.addr;
    canData.src = header.bus + bus_offset;
    if (header.rejected) {
      canData.src += CAN_REJECTED_BUS_OFFSET;
    }
    if (header.returned) {
      canData.src += CAN_RETURNED_BUS_OFFSET;
    }

    canData.dat.assign((char *)&data[pos + sizeof(can_header)], data_len);

    pos += sizeof(can_header) + data_len;
  }

  // move the overflowing data to the beginning of the buffer for the next round
  memmove(data, &data[pos], size - pos);
  size -= pos;

  return true;
}

uint8_t Panda::calculate_checksum(uint8_t *data, uint32_t len) {
  uint8_t checksum = 0U;
  for (uint32_t i = 0U; i < len; i++) {
    checksum ^= data[i];
  }
  return checksum;
}
