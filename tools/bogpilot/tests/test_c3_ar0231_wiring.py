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
  "cameras/camera_qcom2.cc": "e5582c81b6a12b9b9c77d190b95b4362d874a42ad25aa34c418a44aecc28003a",
  "cameras/camera_common.cc": "bd9a416a6ee21047b4deec6df04276d8717cd92fe14de43f3e9daff86b62bb8f",
  "cameras/camera_common.h": "546f55ffa640e31f02fdafd3e77ea315da2b26261340f2f962c1fbb501735c5d",
  "cameras/cdm.cc": "035dd351c6c2171bbdb70bc7c51544e431cd1d65af2983375efc72e1e47087fe",
  "cameras/cdm.h": "a6ad733a86ee525a8b398b0e3ff5257279e75de4f825a291ac23034b21527996",
  "cameras/hw.h": "13419d36bfc8f9d10ab44221003b4edb8b975afb59199e7046a3161cb19bab8e",
  "cameras/ife.h": "26ce0594b465c7c616d14e3ed5ca74839be40d7d35b2e2a8f8422a614fbe6d93",
  "cameras/spectra.h": "78e5e3c8cb79982382bb069e5ead6df9441c8af30bf8bc29a28bcb70bd7c8a46",
  "cameras/nv12_info.h": "94c053dc4767927de35446ae87235dc4cc1a460286935583578f568b1991f410",
}


def _probe_chain():
  body = SPECTRA[SPECTRA.index("bool SpectraCamera::openSensor()"):]
  body = body[:body.index("LOGD(\"-- Probing sensor %d success\"")]
  return re.findall(r"init_sensor_lambda\(new (\w+)\)", body)


def test_probe_order_matches_release_tici():
  # comma release-tici 551d0884 cameras/spectra.cc: AR0231, then OX03C10, then OS04C10. On a comma 3 the first probe
  # finds the camera, with no failed probes before it.
  assert _probe_chain() == ["AR0231", "OX03C10", "OS04C10"]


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
  assert 'arch != "Darwin"' in scons  # still not built on macOS


def test_rest_of_camera_path_is_byte_identical():
  for rel, digest in UNCHANGED.items():
    assert hashlib.sha256((CAM / rel).read_bytes()).hexdigest() == digest, rel


def test_frame_size_has_matching_model_warps():
  models = ROOT / "openpilot/selfdrive/modeld/models"
  for name in ("driving_warp_1928x1208_tinygrad.pkl", "dm_warp_1928x1208_tinygrad.pkl"):
    assert (models / name).is_file(), name


def _parse_bps_blobs():
  src = (CAM / "cameras/bps_blobs.h").read_text()
  out = {}
  for name in ("bps_cfg", "bps_striping_output", "bps_settings"):
    m = re.search(rf"unsigned char {name}\[(\d+)\]\[(0x[0-9a-fA-F]+|\d+)\]\s*=\s*\{{", src)
    assert m, name
    pos = m.end()
    subs, depth, start = [], 0, None
    for i in range(pos, len(src)):
      c = src[i]
      if c == "{":
        if depth == 0:
          start = i
        depth += 1
      elif c == "}":
        depth -= 1
        if depth == 0 and start is not None:
          raw = re.sub(r"/\*.*?\*/", "", src[start + 1:i], flags=re.S)
          subs.append([int(x.strip(), 0) for x in raw.split(",") if x.strip()])
          start = None
        elif depth < 0:
          break
    out[name] = (int(m.group(1)), int(m.group(2), 0), subs)
  return out


def test_bps_blobs_populated_for_all_supported_sensors():
  blobs = _parse_bps_blobs()
  for name, expected_min in (("bps_cfg", 768), ("bps_striping_output", 2464), ("bps_settings", 684)):
    count, size, subs = blobs[name]
    assert count == 4 and len(subs) == 4
    assert subs[0] == []  # ImageSensor::UNKNOWN placeholder
    for idx in (1, 2, 3):  # AR0231, OX03C10, OS04C10
      assert len(subs[idx]) >= expected_min, f"{name}[{idx}] too short: {len(subs[idx])}"
      assert len(subs[idx]) <= size, f"{name}[{idx}] exceeds declared size {size}"
      assert any(b != 0 for b in subs[idx]), f"{name}[{idx}] is all zero"
    # AR0231 (1) and OX03C10 (2) share 1928x1208 12-bit MIPI RAW out_scale=1 BPS geometry
    assert subs[1] == subs[2], f"{name}[1] (AR0231) should match {name}[2] (1928x1208)"

  # Verify bps_cfg[1] encodes 1928x1208 (0x0788 x 0x04b8) and bps_settings[1] enables linearization + gamma
  cfg1 = blobs["bps_cfg"][2][1]
  assert int.from_bytes(bytes(cfg1[4:8]), "little") == 1928
  assert int.from_bytes(bytes(cfg1[8:12]), "little") == 1208
  set1 = blobs["bps_settings"][2][1]
  assert int.from_bytes(bytes(set1[0x2c:0x30]), "little") == 1  # linearization enable
  assert int.from_bytes(bytes(set1[0x1a8:0x1ac]), "little") == 1  # gamma enable
