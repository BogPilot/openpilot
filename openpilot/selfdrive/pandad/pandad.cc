#include "selfdrive/pandad/pandad.h"

#include <array>
#include <bitset>
#include <cassert>
#include <cerrno>
#include <memory>
#include <thread>
#include <utility>

#include "openpilot/cereal/gen/cpp/car.capnp.h"
#include "openpilot/cereal/messaging/messaging.h"
#include "openpilot/cereal/services.h"
#include "common/ratekeeper.h"
#include "common/swaglog.h"
#include "common/timing.h"
#include "common/util.h"
#include "common/hardware/hw.h"

#define MAX_IR_PANDA_VAL 50
#define CUTOFF_IL 400
#define SATURATE_IL 1000

ExitHandler do_exit;

bool check_connected(Panda *panda) {
  if (!panda->connected()) {
    do_exit = true;
    return false;
  }
  return true;
}

bool check_connected(const std::vector<Panda *> &pandas) {
  bool all_connected = true;
  for (Panda *panda : pandas) {
    all_connected = check_connected(panda) && all_connected;
  }
  return all_connected;
}

// A second panda is an external H7 panda or, for the AP2 and AP2.5 powertrain bus, a black panda (STM32F4: USB full
// speed, classic CAN only). Like any second panda it is used only when it runs the firmware this tree ships.
static bool is_supported_extra_panda(cereal::PandaState::PandaType hw_type) {
  return hw_type == cereal::PandaState::PandaType::RED_PANDA || hw_type == cereal::PandaState::PandaType::RED_PANDA_V2 ||
         hw_type == cereal::PandaState::PandaType::TRES || hw_type == cereal::PandaState::PandaType::CUATRO ||
         hw_type == cereal::PandaState::PandaType::BLACK_PANDA;
}

Panda *connect(std::string serial, uint32_t bus_offset = 0) {
  std::unique_ptr<Panda> panda;
  try {
    panda = std::make_unique<Panda>(serial, bus_offset);
  } catch (std::exception &e) {
    return nullptr;
  }

  // A second panda must be a supported external panda; anything else is not touched further
  if (bus_offset > 0 && (panda->is_internal() || !is_supported_extra_panda(panda->hw_type))) {
    LOGE("panda %s is not a supported external panda, not using it", serial.c_str());
    return nullptr;
  }

  // A black panda is never the main panda: the internal comma 3 panda owns buses 0-3, ignition, fan and IR
  if (bus_offset == 0 && panda->hw_type == cereal::PandaState::PandaType::BLACK_PANDA) {
    LOGE("panda %s is a black panda, which is only used as the second panda, not using it", serial.c_str());
    return nullptr;
  }
  if (bus_offset == 0 && !panda->is_internal()) {
    LOGE("panda %s is not the internal panda, not using it as main panda", serial.c_str());
    return nullptr;
  }

  // common panda config
  if (getenv("BOARDD_LOOPBACK")) {
    panda->set_loopback(true);
  }
  //panda->enable_deepsleep();

  // Classic CAN only on the internal F4 (dos) and black panda (F4); enable CAN FD auto only on external H7 pandas
  if (!panda->is_internal() && panda->hw_type != cereal::PandaState::PandaType::BLACK_PANDA) {
    for (int i = 0; i < PANDA_CAN_CNT; i++) {
      panda->set_can_fd_auto(i, true);
    }
  }

  if (!panda->up_to_date() && !getenv("BOARDD_SKIP_FW_CHECK")) {
    throw std::runtime_error("Panda firmware out of date. Run pandad.py to update.");
  }

  return panda.release();
}

void can_send_thread(std::vector<Panda *> pandas, bool fake_send) {
  util::set_thread_name("pandad_can_send");

  AlignedBuffer aligned_buf;
  std::unique_ptr<Context> context(Context::create());
  std::unique_ptr<SubSocket> subscriber(SubSocket::create(context.get(), "sendcan", "127.0.0.1", false, true, services.at("sendcan").queue_size));
  assert(subscriber != NULL);
  subscriber->setTimeout(100);

  // run as fast as messages come in
  while (!do_exit && check_connected(pandas)) {
    std::unique_ptr<Message> msg(subscriber->receive());
    if (!msg) {
      continue;
    }

    capnp::FlatArrayMessageReader cmsg(aligned_buf.align(msg.get()));
    cereal::Event::Reader event = cmsg.getRoot<cereal::Event>();

    // Don't send if older than 1 second
    if ((nanos_since_boot() - event.getLogMonoTime() < 1e9) && !fake_send) {
      // each panda sends only the frames on its own buses (bus_offset .. bus_offset + 3)
      for (Panda *panda : pandas) {
        LOGT("sending sendcan to panda: %s", (panda->hw_serial()).c_str());
        panda->can_send(event.getSendcan());
        LOGT("sendcan sent to panda: %s", (panda->hw_serial()).c_str());
      }
    } else {
      LOGE("sendcan too old to send: %" PRIu64 ", %" PRIu64, nanos_since_boot(), event.getLogMonoTime());
    }
  }
}

void can_recv(const std::vector<Panda *> &pandas, PubMaster *pm) {
  static std::vector<can_frame> raw_can_data;
  {
    raw_can_data.clear();
    bool comms_healthy = true;
    for (Panda *panda : pandas) {
      comms_healthy = panda->can_receive(raw_can_data) && comms_healthy;
    }

    MessageBuilder msg;
    auto evt = msg.initEvent();
    evt.setValid(comms_healthy);
    auto canData = evt.initCan(raw_can_data.size());
    for (size_t i = 0; i < raw_can_data.size(); ++i) {
      canData[i].setAddress(raw_can_data[i].address);
      canData[i].setDat(kj::arrayPtr((uint8_t*)raw_can_data[i].dat.data(), raw_can_data[i].dat.size()));
      canData[i].setSrc(raw_can_data[i].src);
    }
    pm->send("can", msg);
  }
}

void fill_panda_state(cereal::PandaState::Builder &ps, cereal::PandaState::PandaType hw_type, const health_t &health) {
  ps.setVoltage(health.voltage_pkt);
  ps.setCurrent(health.current_pkt);
  ps.setUptime(health.uptime_pkt);
  ps.setSafetyTxBlocked(health.safety_tx_blocked_pkt);
  ps.setSafetyRxInvalid(health.safety_rx_invalid_pkt);
  ps.setIgnitionLine(health.ignition_line_pkt != 0U);
  ps.setIgnitionCan(health.ignition_can_pkt != 0U);
  ps.setControlsAllowed(health.controls_allowed_pkt != 0U);
  ps.setTxBufferOverflow(health.tx_buffer_overflow_pkt);
  ps.setRxBufferOverflow(health.rx_buffer_overflow_pkt);
  ps.setPandaType(hw_type);
  ps.setSafetyModel(cereal::CarParams::SafetyModel(health.safety_mode_pkt));
  ps.setSafetyParam(health.safety_param_pkt);
  ps.setFaultStatus(cereal::PandaState::FaultStatus(health.fault_status_pkt));
  ps.setPowerSaveEnabled(health.power_save_enabled_pkt != 0U);
  ps.setHeartbeatLost(health.heartbeat_lost_pkt != 0U);
  ps.setAlternativeExperience(health.alternative_experience_pkt);
  ps.setHarnessStatus(cereal::PandaState::HarnessStatus(health.car_harness_status_pkt));
  // v16 (F4) health: interrupt load is already a fraction; no NMI/hardfault/sound fields, and fan_stall_count has
  // only a deprecated slot in this schema (release-tici pandad.cc fill_panda_state)
  ps.setInterruptLoad(health.interrupt_load_pkt);
  ps.setFanPower(health.fan_power);
  ps.setSafetyRxChecksInvalid(health.safety_rx_checks_invalid_pkt != 0U);
  ps.setSpiErrorCount(health.spi_error_count_pkt);
  ps.setSbu1Voltage(health.sbu1_voltage_mV / 1000.0f);
  ps.setSbu2Voltage(health.sbu2_voltage_mV / 1000.0f);
}

void fill_panda_can_state(cereal::PandaState::PandaCanState::Builder &cs, const can_health_t &can_health) {
  cs.setBusOff((bool)can_health.bus_off);
  cs.setBusOffCnt(can_health.bus_off_cnt);
  cs.setErrorWarning((bool)can_health.error_warning);
  cs.setErrorPassive((bool)can_health.error_passive);
  cs.setLastError(cereal::PandaState::PandaCanState::LecErrorCode(can_health.last_error));
  cs.setLastStoredError(cereal::PandaState::PandaCanState::LecErrorCode(can_health.last_stored_error));
  cs.setLastDataError(cereal::PandaState::PandaCanState::LecErrorCode(can_health.last_data_error));
  cs.setLastDataStoredError(cereal::PandaState::PandaCanState::LecErrorCode(can_health.last_data_stored_error));
  cs.setReceiveErrorCnt(can_health.receive_error_cnt);
  cs.setTransmitErrorCnt(can_health.transmit_error_cnt);
  cs.setTotalErrorCnt(can_health.total_error_cnt);
  cs.setTotalTxLostCnt(can_health.total_tx_lost_cnt);
  cs.setTotalRxLostCnt(can_health.total_rx_lost_cnt);
  cs.setTotalTxCnt(can_health.total_tx_cnt);
  cs.setTotalRxCnt(can_health.total_rx_cnt);
  cs.setTotalFwdCnt(can_health.total_fwd_cnt);
  cs.setCanSpeed(can_health.can_speed);
  cs.setCanDataSpeed(can_health.can_data_speed);
  cs.setCanfdEnabled(can_health.canfd_enabled);
  cs.setBrsEnabled(can_health.brs_enabled);
  cs.setCanfdNonIso(can_health.canfd_non_iso);
  cs.setIrq0CallRate(can_health.irq0_call_rate);
  cs.setIrq1CallRate(can_health.irq1_call_rate);
  cs.setIrq2CallRate(can_health.irq2_call_rate);
  cs.setCanCoreResetCnt(can_health.can_core_reset_cnt);
}

// Every connected panda gets one entry in pandaStates, internal panda first. The ignition and the
// close-the-relay decision are made once and applied to every panda.
std::optional<bool> send_panda_states(PubMaster *pm, const std::vector<Panda *> &pandas, bool is_onroad, bool spoofing_started) {
  // build msg
  MessageBuilder msg;
  auto evt = msg.initEvent();
  auto pss = evt.initPandaStates(pandas.size());

  std::vector<health_t> healths(pandas.size());
  std::vector<std::array<can_health_t, PANDA_CAN_CNT>> can_healths(pandas.size());
  bool ignition_local = false;

  for (size_t p = 0; p < pandas.size(); p++) {
    auto health_opt = pandas[p]->get_state();
    if (!health_opt) {
      return std::nullopt;
    }

    healths[p] = *health_opt;

    for (uint32_t i = 0; i < PANDA_CAN_CNT; i++) {
      auto can_health_opt = pandas[p]->get_can_state(i);
      if (!can_health_opt) {
        return std::nullopt;
      }
      can_healths[p][i] = *can_health_opt;
    }

    if (spoofing_started) {
      healths[p].ignition_line_pkt = 1;
    }

    ignition_local = ignition_local || (healths[p].ignition_line_pkt != 0U) || (healths[p].ignition_can_pkt != 0U);
  }

  for (size_t p = 0; p < pandas.size(); p++) {
    Panda *panda = pandas[p];
    health_t &health = healths[p];

    // Make sure CAN buses are live: safety_setter_thread does not work if Panda CAN are silent and there is only one other CAN node
    if (health.safety_mode_pkt == (uint8_t)(cereal::CarParams::SafetyModel::SILENT)) {
      panda->set_safety_model(cereal::CarParams::SafetyModel::NO_OUTPUT);
    }

    bool power_save_desired = !ignition_local;
    if ((health.power_save_enabled_pkt != 0U) != power_save_desired) {
      panda->set_power_saving(power_save_desired);
    }

    // set safety mode to NO_OUTPUT when car is off or we're not onroad. ELM327 is an alternative if we want to leverage athenad/connect
    bool should_close_relay = !ignition_local || !is_onroad;
    if (should_close_relay && (health.safety_mode_pkt != (uint8_t)(cereal::CarParams::SafetyModel::NO_OUTPUT))) {
      panda->set_safety_model(cereal::CarParams::SafetyModel::NO_OUTPUT);
    }

    if (!panda->comms_healthy()) {
      evt.setValid(false);
    }

    auto ps = pss[p];
    fill_panda_state(ps, panda->hw_type, health);

    auto cs = std::array{ps.initCanState0(), ps.initCanState1(), ps.initCanState2()};
    for (uint32_t j = 0; j < PANDA_CAN_CNT; j++) {
      fill_panda_can_state(cs[j], can_healths[p][j]);
    }

    // Convert faults bitset to capnp list
    std::bitset<sizeof(health.faults_pkt) * 8> fault_bits(health.faults_pkt);
    auto faults = ps.initFaults(fault_bits.count());

    size_t j = 0;
    for (size_t f = size_t(cereal::PandaState::FaultType::RELAY_MALFUNCTION);
         f <= size_t(cereal::PandaState::FaultType::HEARTBEAT_LOOP_WATCHDOG); f++) {
      if (fault_bits.test(f)) {
        faults.set(j, cereal::PandaState::FaultType(f));
        j++;
      }
    }
  }

  pm->send("pandaStates", msg);
  return ignition_local;
}

void send_peripheral_state(Panda *panda, PubMaster *pm) {
  auto health_opt = panda->get_state();
  if (!health_opt) {
    return;
  }

  // build msg
  MessageBuilder msg;
  auto evt = msg.initEvent();
  evt.setValid(panda->comms_healthy());

  auto ps = evt.initPeripheralState();
  ps.setPandaType(panda->hw_type);

  health_t health = *health_opt;
  ps.setVoltage(health.voltage_pkt);
  ps.setCurrent(health.current_pkt);

  uint16_t fan_speed_rpm = panda->get_fan_speed();
  ps.setFanSpeedRpm(fan_speed_rpm);

  pm->send("peripheralState", msg);
}

void process_panda_state(const std::vector<Panda *> &pandas, PubMaster *pm, bool engaged, bool is_onroad, bool spoofing_started) {
  auto ignition_opt = send_panda_states(pm, pandas, is_onroad, spoofing_started);
  if (!ignition_opt) {
    LOGE("Failed to get ignition_opt");
    return;
  }

  for (Panda *panda : pandas) {
    // check if we should have pandad reconnect
    if (!ignition_opt.value()) {
      if (!panda->comms_healthy()) {
        LOGE("Reconnecting, communication to panda not healthy");
        do_exit = true;
      }
    }

    panda->send_heartbeat(engaged);
  }
}

void process_peripheral_state(Panda *panda, PubMaster *pm, bool no_fan_control, bool is_onroad) {
  static Params params;
  static SubMaster sm({"deviceState", "cabinCameraState"});

  static uint64_t last_cabin_camera_t = 0;
  static uint16_t prev_fan_speed = 999;
  static int ir_pwr = 0;
  static int prev_ir_pwr = 999;
  static uint32_t prev_frame_id = UINT32_MAX;
  static bool driver_view = false;
  static bool not_car = false;
  static bool not_car_checked = false;

  // TODO: can we merge these?
  static FirstOrderFilter integ_lines_filter(0, 30.0, 0.05);
  static FirstOrderFilter integ_lines_filter_driver_view(0, 5.0, 0.05);

  {
    sm.update(0);
    if (sm.updated("deviceState") && !no_fan_control) {
      // Fan speed
      uint16_t fan_speed = sm["deviceState"].getDeviceState().getFanSpeedPercentDesired();
      if (fan_speed != prev_fan_speed || sm.frame % 100 == 0) {
        panda->set_fan_speed(fan_speed);
        prev_fan_speed = fan_speed;
      }
    }

    if (sm.updated("cabinCameraState")) {
      auto event = sm["cabinCameraState"];
      int cur_integ_lines = event.getCabinCameraState().getIntegLines();

      // reset the filter when camerad restarts
      if (event.getCabinCameraState().getFrameId() < prev_frame_id) {
        integ_lines_filter.reset(0);
        integ_lines_filter_driver_view.reset(0);
        driver_view = params.getBool("IsDriverViewEnabled");
      }
      prev_frame_id = event.getCabinCameraState().getFrameId();

      cur_integ_lines = (driver_view ? integ_lines_filter_driver_view : integ_lines_filter).update(cur_integ_lines);
      last_cabin_camera_t = event.getLogMonoTime();

      if (cur_integ_lines <= CUTOFF_IL) {
        ir_pwr = 0;
      } else if (cur_integ_lines > SATURATE_IL) {
        ir_pwr = 100;
      } else {
        ir_pwr = 100 * (cur_integ_lines - CUTOFF_IL) / (SATURATE_IL - CUTOFF_IL);
      }
    }

    // Disable IR on input timeout or when requested offroad.
    if (nanos_since_boot() - last_cabin_camera_t > 1e9 || (!is_onroad && params.getBool("DisableDriverCameraIR"))) {
      ir_pwr = 0;
    }

    // turn off IR leds if body
    if (!not_car_checked && is_onroad) {
      std::string cp_bytes = params.get("CarParams");
      if (cp_bytes.size() > 0) {
        AlignedBuffer aligned_buf;
        capnp::FlatArrayMessageReader cmsg(aligned_buf.align(cp_bytes.data(), cp_bytes.size()));
        cereal::CarParams::Reader CP = cmsg.getRoot<cereal::CarParams>();
        not_car = CP.getNotCar();
        not_car_checked = true;
      }
    }
    if (not_car) {
      ir_pwr = 0;
    }

    if (ir_pwr != prev_ir_pwr || sm.frame % 100 == 0) {
      int16_t ir_panda = util::map_val(ir_pwr, 0, 100, 0, MAX_IR_PANDA_VAL);
      panda->set_ir_pwr(ir_panda);
      Hardware::set_ir_power(ir_pwr);
      prev_ir_pwr = ir_pwr;
    }
  }
}

void pandad_run(const std::vector<Panda *> &pandas) {
  // the fan, IR and peripheral state belong to the internal comma 3 panda
  Panda *panda = pandas[0];
  const bool no_fan_control = getenv("NO_FAN_CONTROL") != nullptr;
  const bool spoofing_started = getenv("STARTED") != nullptr;
  const bool fake_send = getenv("FAKESEND") != nullptr;

  // Start helper thread for event-driven sendcan.
  std::thread send_thread(can_send_thread, pandas, fake_send);

  RateKeeper rk("pandad", 100);
  SubMaster sm({"selfdriveState", "deviceState"});
  PubMaster pm({"can", "pandaStates", "peripheralState"});
  PandaSafety panda_safety(pandas);
  bool engaged = false;
  bool is_onroad = false;

  // Main loop: receive CAN first, then process lower priority panda and peripheral state.
  while (!do_exit && check_connected(pandas)) {
    can_recv(pandas, &pm);

    // Process peripheral state at 20 Hz
    if (rk.frame() % 5 == 0) {
      process_peripheral_state(panda, &pm, no_fan_control, is_onroad);
    }

    // Process panda state at 2 Hz
    if (rk.frame() % 50 == 0) {
      sm.update(0);
      if (sm.updated("selfdriveState")) {
        engaged = sm["selfdriveState"].getSelfdriveState().getEnabled();
      }
      if (sm.updated("deviceState")) {
        is_onroad = sm["deviceState"].getDeviceState().getStarted();
      }
      process_panda_state(pandas, &pm, engaged, is_onroad, spoofing_started);
      panda_safety.configureSafetyMode(is_onroad);
    }

    // send out peripheralState at 2Hz
    if (rk.frame() % 50 == 0) {
      send_peripheral_state(panda, &pm);
    }

    // Forward logs from panda to cloudlog if available
    for (Panda *p : pandas) {
      std::string log = p->serial_read();
      if (!log.empty()) {
        if (log.find("Register 0x") != std::string::npos) {
          // Log register divergent faults as errors
          LOGE("%s", log.c_str());
        } else {
          LOGD("%s", log.c_str());
        }
      }
    }

    rk.keepTime();
  }

  // Close relay on exit to prevent a fault
  if (is_onroad && !engaged) {
    for (Panda *p : pandas) {
      if (p->connected()) {
        p->set_safety_model(cereal::CarParams::SafetyModel::NO_OUTPUT);
      }
    }
  }

  send_thread.join();
}

void pandad_main_thread(std::string serial) {
  std::vector<std::string> serials;
  if (!serial.empty()) {
    // an explicit serial is the only panda used
    serials.push_back(serial);
  } else {
    serials = Panda::list();

    if (serials.empty()) {
      LOGW("no pandas found, exiting");
      return;
    }
  }

  // On comma 3 both the internal dos panda and any external second panda are on USB, so enumeration order is arbitrary.
  // Find the internal dos panda first (connect with bus_offset=0 accepts only HW_TYPE_DOS and refuses others read-only).
  std::vector<Panda *> pandas;
  std::string internal_serial;
  Panda *panda = nullptr;
  while (!do_exit) {
    if (serial.empty()) {
      serials = Panda::list();
    }
    for (const auto &s : serials) {
      LOGW("probing internal panda: %s", s.c_str());
      panda = connect(s, 0);
      if (panda) {
        internal_serial = s;
        break;
      }
    }
    if (panda) break;
    util::sleep_for(100);
  }
  if (panda) {
    pandas.push_back(panda);
  }

  // Any further USB pandas are tried once as extra pandas (buses 4-7). One that is not a supported external type
  // (black panda or external H7), or whose firmware is not the shipped image, is left alone.
  for (const auto &s : serials) {
    if (do_exit || s == internal_serial) {
      continue;
    }
    if (pandas.size() >= MAX_PANDAS) {
      LOGE("more than %d pandas found, not using panda: %s", MAX_PANDAS, s.c_str());
      continue;
    }
    LOGW("connecting to extra panda: %s", s.c_str());
    Panda *extra = nullptr;
    try {
      extra = connect(s, PANDA_BUS_OFFSET * pandas.size());
    } catch (std::exception &e) {
      LOGE("extra panda %s not used: %s", s.c_str(), e.what());
      continue;
    }
    if (extra == nullptr) {
      LOGE("could not use extra panda: %s", s.c_str());
    } else {
      LOGW("connected to extra panda %s, buses %u-%u", s.c_str(), extra->bus_offset, extra->bus_offset + PANDA_BUS_OFFSET - 1);
      pandas.push_back(extra);
    }
  }

  if (!do_exit && !pandas.empty()) {
    LOGW("connected to %lu panda(s)", pandas.size());
    pandad_run(pandas);
  }

  for (Panda *p : pandas) {
    delete p;
  }
}
