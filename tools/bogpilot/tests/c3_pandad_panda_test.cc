// Host test for selfdrive/pandad/panda.cc on the comma 3: a scripted fake comms handle stands in for USB.
// Prints what the Panda object did; test_c3_pandad_panda.py checks it.
//   c3_pandad_panda_test gate <pid> <hw_len> <hw> <ver_len> [v0 v1 v2]
//   c3_pandad_panda_test health <n> | can_health <n> | canfd | serial | safety | pack
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include <capnp/message.h>

#include "selfdrive/pandad/panda.h"

struct Call { char kind; uint8_t req; uint16_t p1, p2, len; };

class FakeComms : public PandaCommsHandle {
public:
  std::map<uint8_t, std::vector<uint8_t>> replies;  // control_read request -> reply bytes
  std::map<uint8_t, int> reply_len;                 // optional forced return value (e.g. -1)
  std::vector<Call> *log;
  FakeComms(std::vector<Call> *l) : PandaCommsHandle(""), log(l) {}
  void cleanup() override {}
  int control_write(uint8_t r, uint16_t p1, uint16_t p2, unsigned int) override { log->push_back({'w', r, p1, p2, 0}); return 0; }
  int control_read(uint8_t r, uint16_t p1, uint16_t p2, unsigned char *d, uint16_t len, unsigned int) override {
    log->push_back({'r', r, p1, p2, len});
    if (reply_len.count(r)) return reply_len[r];
    auto it = replies.find(r);
    if (it == replies.end()) return 0;
    size_t resp_len = it->second.size();
    // Model Full-Speed USB EP0 (wMaxPacketSize = 64) on the F4 firmware, which sends MIN(resp_len, wLength)
    // with no trailing ZLP: a non-zero multiple-of-64 reply shorter than wLength deadlocks the host.
    if (resp_len > 0 && (resp_len % 64) == 0 && len > resp_len) {
      std::fprintf(stderr, "EP0 ZLP deadlock: req 0x%02x resp_len=%zu wLength=%u\n", r, resp_len, len);
      std::exit(2);
    }
    int n = std::min<int>(len, resp_len);
    memcpy(d, it->second.data(), n);
    return n;
  }
  int bulk_write(unsigned char ep, unsigned char *, int length, unsigned int) override { log->push_back({'b', ep, (uint16_t)length, 0, 0}); return length; }
  int bulk_read(unsigned char ep, unsigned char *, int, unsigned int) override { log->push_back({'i', ep, 0, 0, 0}); return 0; }
};

struct TestPanda : public Panda {
  explicit TestPanda(std::unique_ptr<PandaCommsHandle> c) : Panda(std::move(c)) {}
  using Panda::pack_can_buffer;
  using Panda::unpack_can_buffer;
  using Panda::calculate_checksum;
};

static void dump_log(const std::vector<Call> &log) {
  std::printf("calls=");
  for (size_t i = 0; i < log.size(); i++) std::printf("%s%c%02x", i ? "," : "", log[i].kind, log[i].req);
  std::printf("\n");
}

static std::unique_ptr<FakeComms> good_comms(std::vector<Call> *log) {
  auto c = std::make_unique<FakeComms>(log);
  c->usb_pid = 0xddcc;
  c->replies[0xc1] = {6};
  c->replies[0xdd] = {16, 4, 5};
  return c;
}

int main(int argc, char **argv) {
  std::string mode = argc > 1 ? argv[1] : "";
  std::vector<Call> log;

  if (mode == "gate") {
    auto c = std::make_unique<FakeComms>(&log);
    c->usb_pid = (uint16_t)std::strtol(argv[2], nullptr, 0);
    int hw_len = std::atoi(argv[3]);
    if (hw_len < 0) c->reply_len[0xc1] = hw_len;
    else c->replies[0xc1] = std::vector<uint8_t>(hw_len, (uint8_t)std::strtol(argv[4], nullptr, 0));
    int ver_len = std::atoi(argv[5]);
    if (ver_len < 0) {
      c->reply_len[0xdd] = ver_len;
    } else {
      std::vector<uint8_t> v(ver_len, 0);
      for (int i = 0; i < ver_len && 6 + i < argc; i++) v[i] = (uint8_t)std::strtol(argv[6 + i], nullptr, 0);
      c->replies[0xdd] = v;
    }
    try {
      TestPanda p(std::move(c));
      std::printf("result=ok\nhw_type=%d\n", (int)p.hw_type);
    } catch (std::exception &e) {
      std::printf("result=refused\nwhat=%s\n", e.what());
    }
    dump_log(log);
    return 0;
  }

  auto comms = good_comms(&log);
  FakeComms *fc = comms.get();
  TestPanda p(std::move(comms));
  log.clear();

  if (mode == "health" || mode == "can_health") {
    int n = std::atoi(argv[2]);
    uint8_t req = mode == "health" ? 0xd2 : 0xc2;
    if (n < 0) fc->reply_len[req] = n;
    else {
      std::vector<uint8_t> b(n);
      for (int i = 0; i < n; i++) b[i] = (uint8_t)(i + 1);
      fc->replies[req] = b;
    }
    if (mode == "health") {
      auto h = p.get_state();
      std::printf("has=%d\nwlen=%u\n", h ? 1 : 0, log.empty() ? 0 : log[0].len);
      if (h) std::printf("uptime=%u\nsafety_mode=%u\nsafety_param=%u\nsom_reset=%u\n", h->uptime_pkt, h->safety_mode_pkt, h->safety_param_pkt, h->som_reset_triggered);
    } else {
      auto h = p.get_can_state(1);
      std::printf("has=%d\nwlen=%u\n", h ? 1 : 0, log.empty() ? 0 : log[0].len);
      if (h) std::printf("bus_off=%u\ncan_core_reset_cnt=%u\n", h->bus_off, h->can_core_reset_cnt);
    }
  } else if (mode == "ep0_audit") {
    fc->replies[0xb2] = std::vector<uint8_t>(2, 0);
    fc->replies[0xd2] = std::vector<uint8_t>(HEALTH_PACKET_SIZE, 1);
    fc->replies[0xc2] = std::vector<uint8_t>(CAN_HEALTH_PACKET_SIZE, 2);
    fc->replies[0xd3] = std::vector<uint8_t>(64, 3);
    fc->replies[0xd4] = std::vector<uint8_t>(64, 4);
    fc->replies[0xd0] = std::vector<uint8_t>(16, 'A');
    fc->replies[0xe0] = {};
    (void)p.get_hw_type();
    (void)p.get_fan_speed();
    auto st = p.get_state();
    auto cst = p.get_can_state(0);
    auto fw = p.get_firmware_version();
    auto ser = p.get_serial();
    (void)p.serial_read(0);
    std::printf("ok=%d\n", (st && cst && fw && ser) ? 1 : 0);
    for (auto &c : log) {
      if (c.kind == 'r') std::printf("read=%02x:%u\n", c.req, c.len);
    }
  } else if (mode == "ep0_zlp_selftest") {
    fc->replies[0xc2] = std::vector<uint8_t>(64, 0);
    unsigned char buf[72] = {0};
    fc->control_read(0xc2, 0, 0, buf, sizeof(buf), 0);
    std::printf("unexpected_return=1\n");
  } else if (mode == "canfd") {
    for (uint16_t b = 0; b < 3; b++) { p.set_can_fd_auto(b, true); p.set_data_speed_kbps(b, 2000); p.set_canfd_non_iso(b, false); }
    p.set_can_speed_kbps(0, 500);
  } else if (mode == "serial") {
    p.serial_read(0);
  } else if (mode == "safety") {
    p.set_safety_model(cereal::CarParams::SafetyModel::TESLA, 0x20);
    p.set_safety_model(cereal::CarParams::SafetyModel::NO_OUTPUT);
    p.send_heartbeat(true);
    for (auto &c : log) std::printf("call=%c%02x:%u:%u\n", c.kind, c.req, c.p1, c.p2);
  } else if (mode == "pack") {
    capnp::MallocMessageBuilder msg;
    const int lens[] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 64, 8};
    const int n = sizeof(lens) / sizeof(lens[0]);
    auto list = msg.initRoot<cereal::Event>().initSendcan(n);
    std::vector<std::string> dats(n);
    for (int i = 0; i < n; i++) {
      dats[i] = std::string(lens[i], '\0');
      for (int j = 0; j < lens[i]; j++) dats[i][j] = (char)(i * 17 + j);
      list[i].setAddress(i == n - 1 ? 0x1FFFFFFF : 0x100 + i);
      list[i].setSrc(i % 3);
      list[i].setDat(kj::ArrayPtr<const uint8_t>((const uint8_t *)dats[i].data(), dats[i].size()));
    }
    std::vector<uint8_t> out;
    p.pack_can_buffer(list.asReader(), [&](uint8_t *d, size_t s) { out.insert(out.end(), d, d + s); });
    std::printf("bytes=");
    for (size_t i = 0; i < out.size(); i++) std::printf("%02x", out[i]);
    std::printf("\n");
    std::vector<can_frame> frames;
    std::vector<uint8_t> buf(out);
    buf.resize(out.size() + 64);
    uint32_t size = out.size();
    bool ok = p.unpack_can_buffer(buf.data(), size, frames);
    std::printf("unpack_ok=%d\nleft=%u\n", ok ? 1 : 0, size);
    for (auto &f : frames) {
      std::printf("frame=%lx:%ld:", f.address, f.src);
      for (unsigned char ch : f.dat) std::printf("%02x", ch);
      std::printf("\n");
    }
  }
  dump_log(log);
  return 0;
}
