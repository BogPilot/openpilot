"""The pandad tests that do not apply to the comma 3 are kept but skipped with one reason: the SPI device test and the
RED_PANDA CAN FD case of the CAN protocol test. The applicable dos case still runs."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TESTS = ROOT / "openpilot/selfdrive/pandad/tests"
REASON = "not applicable on comma 3, which uses an F4 panda over USB with classic CAN only, and no CAN FD or SPI"


def test_spi_device_test_is_skipped_not_deleted():
  tree = ast.parse((TESTS / "test_pandad_spi.py").read_text())
  cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "TestBoarddSpi")
  marks = [ast.unparse(d) for d in cls.decorator_list]
  assert marks == [f"pytest.mark.skip(reason={REASON!r})"]
  assert any(isinstance(n, ast.FunctionDef) and n.name == "test_spi_corruption" for n in cls.body)


def test_red_panda_can_fd_case_is_skipped_and_dos_still_runs():
  src = (TESTS / "test_pandad_canprotocol.cc").read_text()
  assert "constexpr bool RED_PANDA_CAN_FD_APPLICABLE = false;" in src
  assert f'"{REASON}"' in src
  # both panda types stay in the loop; only RED_PANDA hits the skip, DOS runs every case
  assert "for (auto hw_type : {cereal::PandaState::PandaType::DOS, cereal::PandaState::PandaType::RED_PANDA}) {" in src
  assert "if (hw_type == cereal::PandaState::PandaType::RED_PANDA && !RED_PANDA_CAN_FD_APPLICABLE) {" in src
  assert 'std::cout << "SKIPPED: RED_PANDA CAN FD case: " << RED_PANDA_CAN_FD_SKIP_REASON << std::endl;' in src
  for body in ("send_test.test_can_send();", "receive_test.test_can_recv();", "chunked_receive_test.test_can_recv(0x40);"):
    assert body in src
