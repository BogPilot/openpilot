"""Packaging rules for the comma 3 updater: `updater` is the wrapper script, updater_magic and updater_weston are
gated prebuilts. Uses the synthetic sandbox git trees from test_rc_package; nothing is built or installed."""
import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("rc_package_fixture", Path(__file__).with_name("test_rc_package.py"))
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
m = base.m

SCRIPT = b'#!/usr/bin/env bash\nexec "$(dirname "$0")/updater_magic" "$@"\n'
ELF = bytearray(64)
ELF[:6] = b"\x7fELF\x02\x01"
ELF[18:20] = (183).to_bytes(2, "little")


@pytest.fixture
def fx():
  f = base.PackageTests("setUp")
  f.setUp()
  yield f
  f.doCleanups()


ZIPAPP = b"#!/usr/bin/env python3\nPK\x03\x04" + b"\0" * 64
CONTENT = {"elf-aarch64": bytes(ELF), "data": ZIPAPP}
GATED = tuple(m.GATED_PREBUILTS)


def add_updater(f, script=SCRIPT, script_mode=0o755, prebuilts=GATED, manifest=GATED, fmt=None):
  f.write(m.UPDATER_SCRIPT, script, script_mode)
  for name in prebuilts:
    f.write(name, CONTENT[m.GATED_PREBUILTS[name]], 0o755)
    if name in manifest:
      f.add_artifact(name, fmt or m.GATED_PREBUILTS[name])
  f.commit()


def test_paths_match_this_tree():
  root = Path(__file__).parents[3]
  assert (root / m.UPDATER_SCRIPT).read_bytes().startswith(b"#!")
  assert m.GATED_PREBUILTS == {"openpilot/common/hardware/comma/updater_magic": "data",
                               "openpilot/common/hardware/comma/updater_weston": "elf-aarch64"}
  for name, fmt in m.GATED_PREBUILTS.items():
    with open(root / name, "rb") as fh:
      head = fh.read(4)
    assert (head == b"\x7fELF") == (fmt == "elf-aarch64"), name


def test_script_plus_manifested_prebuilts_pass_and_stay_gated(fx):
  add_updater(fx)
  report = fx.verify()
  assert m.UPDATER_SCRIPT in report["entries"] and report["entries"][m.UPDATER_SCRIPT]["mode"] == "0755"
  assert report["gated_prebuilts"] == sorted(GATED)
  assert any(p.startswith("release-artifact gate still required") for p in report["prerequisites"])
  assert report["provenance_gate_pass"] is False and report["installable"] is False


def test_no_updater_keeps_report_unchanged(fx):
  report = fx.verify()
  assert report["gated_prebuilts"] == []
  assert report["prerequisites"] == ["assembled native/runtime gate still required", "AGNOS 18.4 with the 12.8 abl and boot, comma 3 only",
                                     "DEBUG policy unchanged; no automatic flash",
                                     "known-good rollback source+artifacts required"]


def test_updater_listed_as_artifact_is_refused(fx):
  add_updater(fx)
  fx.add_artifact(m.UPDATER_SCRIPT, "data")
  fx.save_manifest()
  with pytest.raises(ValueError, match="updater is a script"):
    fx.verify()


@pytest.mark.parametrize("script,mode", [(bytes(ELF), 0o755), (b"not a script\n", 0o755), (SCRIPT, 0o644),
                                         (ZIPAPP, 0o755), (SCRIPT + b"#" * m.UPDATER_SCRIPT_MAX_BYTES, 0o755)])
def test_updater_must_be_executable_script(fx, script, mode):
  add_updater(fx, script=script, script_mode=mode)
  with pytest.raises(ValueError, match="updater must be the executable wrapper script|unmanifested"):
    fx.verify()


@pytest.mark.parametrize("missing", GATED)
def test_unmanifested_prebuilt_is_refused(fx, missing):
  add_updater(fx, manifest=tuple(n for n in GATED if n != missing))
  with pytest.raises(ValueError, match="unmanifested native/firmware artifact|without its gated prebuilt"):
    fx.verify()


@pytest.mark.parametrize("missing", GATED)
def test_script_without_a_prebuilt_is_refused(fx, missing):
  add_updater(fx, prebuilts=tuple(n for n in GATED if n != missing), manifest=tuple(n for n in GATED if n != missing))
  with pytest.raises(ValueError, match="without its gated prebuilt"):
    fx.verify()


@pytest.mark.parametrize("field,value", [("format", "elf-arm"), ("mode", "0644")])
@pytest.mark.parametrize("name", GATED)
def test_prebuilt_must_be_manifested_with_its_format_and_0755(fx, name, field, value):
  add_updater(fx)
  for row in fx.data["artifacts"]:
    if row["path"] == name:
      row[field] = value
  fx.save_manifest()
  with pytest.raises(ValueError, match="gated prebuilt must be a 0755"):
    fx.verify()


def test_prebuilt_checksum_mismatch_is_refused(fx):
  add_updater(fx)
  for row in fx.data["artifacts"]:
    if row["path"] == GATED[0]:
      row["sha256"] = "0" * 64
  fx.save_manifest()
  with pytest.raises(ValueError, match="checksum mismatch"):
    fx.verify()


def test_dirty_script_is_source_not_override(fx):
  add_updater(fx)
  fx.write(m.UPDATER_SCRIPT, SCRIPT + b"# edited\n", 0o755)
  with pytest.raises(ValueError, match="source differs from candidate"):
    fx.verify()
