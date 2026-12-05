"""AR0231 wiring in the shared camerad: probe order, build list, and that nothing else in the camera path moved."""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CAM = ROOT / "openpilot/system/camerad"
SPECTRA = (CAM / "cameras/spectra.cc").read_text()

# Files that must stay byte-identical: the other sensors, the shared sensor base class (AE constants live there and in
# camera_qcom2.cc) and the ISP / frame pipeline. AR0231 only adds a sensor class and one more probe.
UNCHANGED = {
  "sensors/sensor.h": "12d39dda83696796aeb3a3d0839d284883dc771e04f0fc6895eb6c5e956c1c38",
  "sensors/ox03c10.cc": "205f915afc2422358c1cbc26d69b98da0b4ee0571c3fc79595dc4acee8231877",
  "sensors/ox03c10_registers.h": "4eb5bcca2abc0e30aed96b3db01fe432ac4fd135c49013d58cefac588d7420bc",
  "sensors/os04c10.cc": "8a3463b7c2c38492a0d9fc648c5444b91882cb7294b2523c0eda476d6a4b5ef6",
  "sensors/os04c10_registers.h": "b6bd2f79911881283d8e0888daca2d112be9e5ff5326e645b9b03cd9a7463139",
  "cameras/camera_qcom2.cc": "d7c783c4181b9a58de70ecd61612a4110d11082fdef16d7c18559d3f82f94a70",
  "cameras/camera_common.cc": "bd9a416a6ee21047b4deec6df04276d8717cd92fe14de43f3e9daff86b62bb8f",
  "cameras/camera_common.h": "937ba8d7a8fe0f776d5978b222c03496dcd951140973b1dc7f4f34059665f016",
  "cameras/cdm.cc": "035dd351c6c2171bbdb70bc7c51544e431cd1d65af2983375efc72e1e47087fe",
  "cameras/cdm.h": "a6ad733a86ee525a8b398b0e3ff5257279e75de4f825a291ac23034b21527996",
  "cameras/hw.h": "13419d36bfc8f9d10ab44221003b4edb8b975afb59199e7046a3161cb19bab8e",
  "cameras/ife.h": "26ce0594b465c7c616d14e3ed5ca74839be40d7d35b2e2a8f8422a614fbe6d93",
  "cameras/bps_blobs.h": "d8a2d426c7578d59b30b527b47192583db55aa5a6bef36c0b51ffc979dd53364",
  "cameras/spectra.h": "51a50fa4f3b625e495ded3cf9d398e6caec657c2e90c55360f6503927f8b31ca",
  "cameras/nv12_info.h": "94c053dc4767927de35446ae87235dc4cc1a460286935583578f568b1991f410",
}


def _probe_chain():
  body = SPECTRA[SPECTRA.index("bool SpectraCamera::openSensor()"):]
  body = body[:body.index("LOGD(\"-- Probing sensor %d success\"")]
  return re.findall(r"init_sensor_lambda\(new (\w+)\)", body)


def test_probe_order_keeps_existing_cameras_first():
  # A camera that answers as OS04C10 or OX03C10 is claimed before the AR0231 probe runs (dragonpilot's shipped order,
  # behaviour only; release-tici probes AR0231 first).
  assert _probe_chain() == ["OS04C10", "OX03C10", "AR0231"]


def test_ar0231_is_only_created_by_the_probe():
  assert len(re.findall(r"\bnew AR0231\b", SPECTRA)) == 1
  for p in list(CAM.rglob("*.cc")) + list(CAM.rglob("*.h")):
    if p.name != "spectra.cc":
      assert "new AR0231" not in p.read_text()


def test_probe_failure_still_disables_the_camera():
  tail = SPECTRA[SPECTRA.index("!init_sensor_lambda(new AR0231)"):]
  tail = tail[:tail.index("// create session")]
  assert "enabled = false;" in tail and "return false;" in tail


def test_spectra_includes_the_class_header():
  assert '#include "system/camerad/sensors/ar0231.h"' in SPECTRA


def test_every_sensor_source_is_built():
  scons = (CAM / "SConscript").read_text()
  for cc in sorted((CAM / "sensors").glob("*.cc")):
    assert f"'sensors/{cc.name}'" in scons, cc.name
  assert "'sensors/ar0231.cc'" in scons
  assert 'arch != "Darwin"' in scons  # still not built on the Mac


def test_rest_of_camera_path_is_byte_identical():
  for rel, digest in UNCHANGED.items():
    assert hashlib.sha256((CAM / rel).read_bytes()).hexdigest() == digest, rel


def test_frame_size_has_matching_model_warps():
  models = ROOT / "openpilot/selfdrive/modeld/models"
  for name in ("driving_warp_1928x1208_tinygrad.pkl", "dm_warp_1928x1208_tinygrad.pkl"):
    assert (models / name).is_file(), name
