"""comma 3: pandad's USB interrupts are pinned to the pandad core (3), with the same IRQ names and the same
"tici" gate as comma release-tici system/hardware/tici/hardware.py initialize_hardware() ("pandad core")."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = (ROOT / "openpilot/common/hardware/comma/hardware.py").read_text()


def _method():
  tree = ast.parse(SRC)
  for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name == "initialize_hardware_except_amp":
      return node
  raise AssertionError("initialize_hardware_except_amp not found")


def _usb_block():
  body = _method().body
  for i, node in enumerate(body):
    if ast.unparse(node) == "affine_irq(3, 'spi_geni')":
      nxt = body[i + 1]
      assert isinstance(nxt, ast.If)
      return nxt
  raise AssertionError("spi_geni affinity not found")


def _run(device_type):
  calls = []
  mod = ast.Module(body=[_usb_block()], type_ignores=[])
  ns = {"affine_irq": lambda val, action: calls.append((val, action)),
        "self": type("S", (), {"get_device_type": lambda s: device_type})()}
  exec(compile(mod, "usb_irq_block", "exec"), ns)
  return calls


def test_gate_matches_release_tici():
  assert ast.unparse(_usb_block().test) == "'tici' in self.get_device_type()"


def test_tici_pins_both_usb_controllers_to_core_3():
  assert _run("tici") == [(3, "xhci-hcd:usb3"), (3, "xhci-hcd:usb1")]


def test_other_devices_unchanged():
  assert _run("tizi") == []
  assert _run("mici") == []


def test_spi_affinity_kept():
  assert "affine_irq(3, \"spi_geni\")" in SRC
