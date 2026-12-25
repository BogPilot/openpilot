"""pandad.cc on the comma 3: panda state comes from the v16 (F4) health struct fields, no CAN FD setup, and a refused
panda never gets past connect()."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PANDAD = (ROOT / "openpilot/selfdrive/pandad/pandad.cc").read_text()
PANDA_H = (ROOT / "openpilot/selfdrive/pandad/panda.h").read_text()


def _func(name):
  start = PANDAD.index(name)
  depth, i = 0, PANDAD.index("{", start)
  for j in range(i, len(PANDAD)):
    depth += {"{": 1, "}": -1}.get(PANDAD[j], 0)
    if depth == 0:
      return PANDAD[start:j + 1]
  raise AssertionError(name)


def test_uses_the_f4_health_header_only():
  assert '#include "selfdrive/pandad/panda_f4.h"' in PANDA_H
  assert "panda/board/health.h" not in PANDA_H
  for gone in ("flags_pkt", "HEALTH_FLAG_", "sound_output_level_pkt", "temperature_pkt"):
    assert gone not in PANDAD, gone


def test_panda_state_fields_follow_release_tici():
  f = _func("void fill_panda_state(")
  for setter, field in [("setIgnitionLine", "ignition_line_pkt"), ("setIgnitionCan", "ignition_can_pkt"),
                        ("setControlsAllowed", "controls_allowed_pkt"), ("setPowerSaveEnabled", "power_save_enabled_pkt"),
                        ("setHeartbeatLost", "heartbeat_lost_pkt"), ("setSafetyRxChecksInvalid", "safety_rx_checks_invalid_pkt"),
                        ("setSafetyModel", "safety_mode_pkt"), ("setSafetyParam", "safety_param_pkt"),
                        ("setFaultStatus", "fault_status_pkt"), ("setHarnessStatus", "car_harness_status_pkt")]:
    assert re.search(rf"ps\.{setter}\([^;]*health\.{field}", f), setter
  assert "ps.setInterruptLoad(health.interrupt_load_pkt);" in f  # float fraction in v16, not /255
  assert "setNmiReset" not in f and "setHardfaultReset" not in f and "setSoundOutputLevel" not in f


def test_ignition_and_power_save_use_v16_fields():
  f = _func("std::optional<bool> send_panda_states(")
  assert "healths[p].ignition_line_pkt = 1;" in f
  assert "(healths[p].ignition_line_pkt != 0U) || (healths[p].ignition_can_pkt != 0U)" in f
  assert "if ((health.power_save_enabled_pkt != 0U) != power_save_desired) {" in f


def test_connect_no_can_fd_on_f4_and_refusal_returns_null():
  f = _func("Panda *connect(std::string serial, uint32_t bus_offset = 0)")
  assert "set_data_speed_kbps" not in f and "set_canfd_non_iso" not in f
  assert "if (!panda->is_internal() && panda->hw_type != cereal::PandaState::PandaType::BLACK_PANDA)" in f
  assert re.search(r"try \{\s*panda = std::make_unique<Panda>\(serial, bus_offset\);\s*\} catch \(std::exception &e\) \{\s*return nullptr;", f)


def test_safety_modes_unchanged():
  safety = (ROOT / "openpilot/selfdrive/pandad/panda_safety.cc").read_text()
  assert safety.count("set_safety_model(") == 4  # ELM327 init, ELM327 update, safety_configs[i], NO_OUTPUT fallback
  assert "SafetyModel::ELM327, 1U" in safety and "set_safety_model(safety_model, safety_param)" in safety


def _rk_blocks(body):
  out = []
  for m in re.finditer(r'if\s*\(rk\.frame\(\)\s*%\s*(\d+)\s*==\s*0\)\s*\{', body):
    depth, i = 0, m.end() - 1
    for j in range(i, len(body)):
      depth += {"{": 1, "}": -1}.get(body[j], 0)
      if depth == 0:
        out.append((int(m.group(1)), body[i:j + 1]))
        break
  return out


def test_pandad_run_publish_rates_match_services():
  services = (ROOT / "openpilot/cereal/services.py").read_text()
  m_ps = re.search(r'"pandaStates"\s*:\s*\([^,]+,\s*([0-9.]+)', services)
  m_periph = re.search(r'"peripheralState"\s*:\s*\([^,]+,\s*([0-9.]+)', services)
  assert m_ps and m_periph
  panda_states_hz = float(m_ps.group(1))
  peripheral_hz = float(m_periph.group(1))

  f = _func("void pandad_run(")
  m_rk = re.search(r'RateKeeper\s+rk\("pandad",\s*(\d+)\)', f)
  assert m_rk, "RateKeeper loop rate missing"
  loop_hz = int(m_rk.group(1))

  blocks = _rk_blocks(f)
  ps_divs = [div for div, blk in blocks if "process_panda_state(" in blk]
  periph_divs = [div for div, blk in blocks if "send_peripheral_state(" in blk]
  assert len(ps_divs) == 1 and len(periph_divs) == 1, (ps_divs, periph_divs)
  assert loop_hz / ps_divs[0] == panda_states_hz, (loop_hz, ps_divs[0], panda_states_hz)
  assert loop_hz / periph_divs[0] == peripheral_hz, (loop_hz, periph_divs[0], peripheral_hz)
  assert 'engaged = sm.allAliveAndValid({"selfdriveState"}) && sm["selfdriveState"].getSelfdriveState().getEnabled();' in f
