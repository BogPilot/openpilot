"""ION VisionBuf guard: the committed comma prebuilts must use ION buffers, never the PC shm fallback."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("rc_ion_gate", Path(__file__).parents[1] / "rc_ion_gate.py")
G = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(G)


def fake_elf(dev_ion=True, symbol=True, shm=False):
  return (b"\x7fELF\x02\x01" + b"\0" * 58 + (b"/dev/ion\0" if dev_ion else b"") + (b"_Z6ion_fdv\0" if symbol else b"")
          + (b"msgq_visionbuf\0" if shm else b""))


class IonGateTests(unittest.TestCase):
  def test_sconscript_always_builds_ion_on_comma_hardware(self):
    s = (ROOT / "msgq_repo/SConscript").read_text()
    self.assertIn("if arch == \"comma_arm64\" or File('/dev/ion').exists():\n  vipc_files += ['visionbuf_ion.cc']", s)

  def test_committed_camera_prebuilts_use_ion(self):
    files = G.check(ROOT)
    for r in files:
      self.assertTrue(r["ok"], r)
    paths = [r["path"] for r in files]
    self.assertIn("openpilot/system/camerad/camerad", paths)
    self.assertIn("openpilot/system/loggerd/encoderd", paths)

  def test_shm_build_or_missing_markers_fail(self):
    with tempfile.TemporaryDirectory() as d:
      for rel in G.REQUIRED[:2] + ["msgq_repo/msgq/visionipc/_visionipc.cpython-312-aarch64-linux-gnu.so"]:
        p = Path(d) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(fake_elf())
      self.assertTrue(all(r["ok"] for r in G.check(d)))
      cam = Path(d) / G.REQUIRED[0]
      for kw in ({"shm": True}, {"dev_ion": False}, {"symbol": False}):
        cam.write_bytes(fake_elf(**kw))
        self.assertFalse(G.check(d)[0]["ok"])
      cam.unlink()
      self.assertFalse(G.check(d)[0]["ok"])


if __name__ == "__main__":
  unittest.main()
