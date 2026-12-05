"""comma 3 F4 firmware evidence gate. Synthetic fixtures only: no ARM build, real panda private key or device."""
import base64
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

from tools.bogpilot import rc_firmware_gate_f4 as gate
from tools.bogpilot.tests.test_rc_firmware_gate import synthetic_rsa

ROOT = Path(__file__).resolve().parents[3]
SYNTH_EMAIL = "@".join(("test", "example.invalid"))
SYNTH_FLAGS = ('-DALLOW_DEBUG', '-DSTM32F4', '-DSTM32F413xx')
SYNTH_SCONSCRIPT = '\n'.join((
  'CRYPTO = ROOT / "panda" / "board" / "crypto"',
  'cert_fn = str(CRYPTO / "certs" / "debug")',
  'common_flags += ["-DALLOW_DEBUG"]',
  'flags = ["-DSTM32F4", "-DSTM32F413xx"]',
  'certs = [get_key_header(n) for n in ["debug", "release"]]',
  '',
))

sys.path.insert(0, str(ROOT / "panda_tici/tests/safety_f4"))
_spec = importlib.util.spec_from_file_location("f4_link_gate_tests_rc", ROOT / "panda_tici/tests/safety_f4/test_f4_link_gate.py")
_lg_tests = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_lg_tests)

KEY = synthetic_rsa()


def _git(root, *args):
  return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL).decode().strip()


class Fixture:
  def __init__(self, base):
    self.e, self.n, self.d = KEY
    self.base = base
    self.source = base / "source"
    for name in ("common/version.h", "panda_tici/board/main.c", "panda_tici/board/stm32f4/inc/stm32f4xx.h",
                 "opendbc_repo/opendbc/safety/safety.h", "opendbc_repo/opendbc/safety/tests/test_mode.py",
                 "panda_tici/tests/safety_f4/test_x.py"):
      p = self.source / name
      p.parent.mkdir(parents=True, exist_ok=True)
      p.write_text("synthetic fixture\n")
    (self.source / gate.SCONSCRIPT).write_text(SYNTH_SCONSCRIPT)
    shutil.copyfile(ROOT / gate.LINK_GATE, self.source / gate.LINK_GATE)
    fields = [b"ssh-rsa"] + [x.to_bytes((x.bit_length() + 7) // 8, "big") for x in (self.e, self.n)]
    wire = b"".join(struct.pack(">I", len(x)) + x for x in fields)
    key = self.source / "panda/board/crypto/certs/debug.pub"
    key.parent.mkdir(parents=True)
    key.write_bytes(b"ssh-rsa " + base64.b64encode(wire))
    (key.parent / "release.pub").write_bytes(b"ssh-rsa synthetic-release")
    self.pins = {name: gate.sha((self.source / name).read_bytes()) for name in gate.PINNED_CERTS}
    _git(self.source, "init", "-q")
    self.commit("synthetic source")
    self.candidate = _git(self.source, "rev-parse", "HEAD")
    files = gate.inventory(self.source)
    self.manifest = dict(schema=1, target="tici-f4", source_commit=self.candidate, dirty=False, files=files,
                         source_sha256=gate.sha(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()),
                         version="synthetic fixture")
    (self.source / gate.SOURCE_MANIFEST).write_text(json.dumps(self.manifest))
    self.version = gate.source_identity(self.source, self.manifest, self.candidate)
    self.archive = base / "archive"
    shutil.copytree(self.source, self.archive, ignore=shutil.ignore_patterns(".git"))
    self.first, self.second = base / "first", base / "second"
    for build in (self.first, self.second):
      self.make_build(build)

  def commit(self, msg):
    _git(self.source, "add", "-A")
    _git(self.source, "-c", "user.name=Synthetic", "-c", "user.email=" + SYNTH_EMAIL, "commit", "-qm", msg)

  def signed(self, version=None):
    version = version or self.version
    payload = b"\0" * 4 + b"synthetic f4 " + version.encode() + b"\0" + b"VERS" + struct.pack("<I", 2)
    digest = hashlib.sha1(payload[4:]).digest()
    padded = b"\x00\x01" + b"\xff" * 105 + b"\x00" + digest
    sig = pow(int.from_bytes(padded, "big"), self.d, self.n).to_bytes(128, "big")
    return struct.pack("<I", len(payload)) + payload[4:] + sig

  def elf(self, **kw):
    return _lg_tests.good(**kw) + self.version.encode() + b"\0" + gate.TOOLCHAIN_COMMENT + b"\0"

  def make_build(self, build, elf=None, flags=("-DALLOW_DEBUG", "-DSTM32F4", "-DSTM32F413xx")):
    (build / "panda_tici/board/obj/panda").mkdir(parents=True, exist_ok=True)
    (build / gate.SIGNED).write_bytes(self.signed())
    (build / gate.ELF).write_bytes(elf if elf is not None else self.elf())
    (build / gate.BOOTSTUB).write_bytes(struct.pack("<II", 0x2001FFFC, 0x08000201) + self.version.encode() + b"\0" * 64)
    (build / gate.VERSION_FILE).write_text(self.version)
    commands = [dict(file="/build/panda_tici/board/main.c", arguments=["arm-none-eabi-gcc", *flags])]
    (build / gate.COMPILE_DB).write_text(json.dumps(commands))
    self.record(build)

  def record(self, build, **override):
    record = dict(target="tici-f4", source_commit=self.candidate, source_sha256=self.manifest["source_sha256"],
                  version=self.version, toolchain=gate.PINNED_TOOLCHAIN,
                  sha256={name: gate.sha((build / name).read_bytes()) for name in gate.OUTPUTS})
    record.update(override)
    (build / gate.ARTIFACT_MANIFEST).write_text(json.dumps(record))

  def verify(self, repeat=None):
    return gate.verify(self.source, self.archive, self.first, repeat or self.second, self.candidate)


@pytest.fixture
def fx(tmp_path, monkeypatch):
  f = Fixture(tmp_path)
  monkeypatch.setattr(gate, "PINNED_CERTS", f.pins)
  monkeypatch.setattr(gate, "PINNED_BUILD_FLAGS", SYNTH_FLAGS)
  return f


def test_complete_synthetic_evidence(fx):
  result = fx.verify()
  assert result["status"] == "pass" and result["target"] == "tici-f4" and result["version"] == fx.version
  assert set(result["sha256"]) == {gate.SIGNED, gate.ELF, gate.BOOTSTUB}


def test_cli_pass_and_missing_evidence(fx):
  args = ["--source", str(fx.source), "--archive", str(fx.archive), "--artifacts", str(fx.first), "--candidate", fx.candidate]
  with contextlib.redirect_stdout(io.StringIO()):
    assert gate.main(args + ["--repeat", str(fx.second)]) == 0
  err = io.StringIO()
  with contextlib.redirect_stderr(err):
    assert gate.main(args + ["--repeat", str(fx.second / "missing")]) == 1
  assert json.loads(err.getvalue())["status"] == "fail"


def test_wrong_and_abbreviated_candidate(fx):
  with pytest.raises(ValueError):
    gate.verify(fx.source, fx.archive, fx.first, fx.second, "0" * 40)
  with pytest.raises(ValueError):
    gate.verify(fx.source, fx.archive, fx.first, fx.second, fx.candidate[:12])


def test_dirty_checkout(fx):
  (fx.source / "panda_tici/board/main.c").write_text("edited\n")
  with pytest.raises(ValueError, match="dirty"):
    fx.verify()


def test_generated_outputs_do_not_make_the_checkout_dirty(fx):
  (fx.source / "panda_tici/board/obj").mkdir(parents=True)
  (fx.source / "panda_tici/board/obj/version").write_text(fx.version)
  (fx.source / gate.COMPILE_DB).write_text("[]")
  assert fx.verify()["status"] == "pass"


def test_h7_manifest_is_not_accepted(fx):
  for root in (fx.source, fx.archive):
    data = json.loads((root / gate.SOURCE_MANIFEST).read_text())
    data.pop("target")
    (root / gate.SOURCE_MANIFEST).write_text(json.dumps(data))
  with pytest.raises(ValueError, match="target"):
    fx.verify()


def test_archive_changed_or_added_source(fx):
  (fx.archive / "panda_tici/board/main.c").write_text("changed\n")
  with pytest.raises(ValueError, match="inventory"):
    fx.verify()


def test_archive_added_source(fx):
  (fx.archive / "panda_tici/board/extra.h").write_text("added\n")
  with pytest.raises(ValueError, match="inventory"):
    fx.verify()


def test_archive_generated_and_test_files_excluded(fx):
  for rel in ("panda_tici/board/obj/x.o", "panda_tici/.sconsign.dblite", "panda_tici/compile_commands.json",
              "panda_tici/tests/safety_f4/test_y.py", "opendbc_repo/opendbc/safety/tests/test_z.py"):
    p = fx.archive / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("generated\n")
  assert fx.verify()["status"] == "pass"


def test_bad_signature(fx):
  for build in (fx.first, fx.second):
    data = bytearray((build / gate.SIGNED).read_bytes())
    data[-1] ^= 1
    (build / gate.SIGNED).write_bytes(bytes(data))
    fx.record(build)
  with pytest.raises(ValueError, match="signature"):
    fx.verify()


def test_stale_embedded_identity(fx):
  for build in (fx.first, fx.second):
    (build / gate.SIGNED).write_bytes(fx.signed(f"DEV-{'a' * 40}-c-00000000-DEBUG"))
    fx.record(build)
  with pytest.raises(ValueError, match="embedded firmware source identity"):
    fx.verify()


def test_artifact_bytes_do_not_match_record(fx):
  (fx.first / gate.ELF).write_bytes(fx.elf() + b"tamper")
  with pytest.raises(ValueError, match="SHA256 manifest"):
    fx.verify()


@pytest.mark.parametrize("field,value,match", [("target", "h7", "target"), ("toolchain", "arm-none-eabi-gcc 12.2.0", "toolchain"),
                                               ("version", "DEV-x", "version"), ("source_sha256", "0" * 64, "fingerprint")])
def test_artifact_record_fields(fx, field, value, match):
  fx.record(fx.first, **{field: value})
  with pytest.raises(ValueError, match=match):
    fx.verify()


def test_elf_with_other_toolchain(fx):
  for build in (fx.first, fx.second):
    (build / gate.ELF).write_bytes(fx.elf().replace(gate.TOOLCHAIN_COMMENT, b"GCC: (other) 12.2.0"))
    fx.record(build)
  with pytest.raises(ValueError, match="ELF toolchain"):
    fx.verify()


def test_elf_failing_the_size_gate(fx):
  for build in (fx.first, fx.second):
    fx.make_build(build, elf=fx.elf(ebss=_lg_tests.g.ESTACK - 0x1000))
  with pytest.raises(ValueError, match="F4 size gate failed: stack headroom"):
    fx.verify()


def test_elf_with_all_safety_modes(fx):
  for build in (fx.first, fx.second):
    fx.make_build(build, elf=fx.elf(hooks=("nooutput_hooks", "elm327_hooks", "tesla_hooks", "toyota_hooks")))
  with pytest.raises(ValueError, match="non-Tesla safety hooks"):
    fx.verify()


@pytest.mark.parametrize("flags,match", [(("-DSTM32F4", "-DSTM32F413xx"), "DEBUG/ALLOW_DEBUG or F4"),
                                         (("-DALLOW_DEBUG", "-DSTM32H7", "-DSTM32H725xx"), "DEBUG/ALLOW_DEBUG or F4"),
                                         (("-DALLOW_DEBUG", "-DSTM32F4", "-DSTM32F413xx", "-DPANDA_BODY"), "H7 or body"),
                                         (("-DALLOW_DEBUG", "-DSTM32F4", "-DSTM32F413xx", "-UALLOW_DEBUG"), "conflicting")])
def test_compile_flags(fx, flags, match):
  for build in (fx.first, fx.second):
    fx.make_build(build, flags=flags)
  with pytest.raises(ValueError, match=match):
    fx.verify()


def test_repeat_changed_or_same_directory(fx):
  (fx.second / gate.ELF).write_bytes(fx.elf() + b"other build path")
  fx.record(fx.second)
  with pytest.raises(ValueError, match="repeat builds differ"):
    fx.verify()
  with pytest.raises(ValueError, match="separate"):
    fx.verify(repeat=fx.first)


def _commit_change(fx, rel, data):
  p = fx.source / rel
  p.write_bytes(data) if isinstance(data, bytes) else p.write_text(data)
  fx.commit("change")
  return _git(fx.source, "rev-parse", "HEAD")


def test_build_flag_changed(fx):
  head = _commit_change(fx, gate.SCONSCRIPT, SYNTH_SCONSCRIPT.replace("-DSTM32F413xx", "-DSTM32F405xx"))
  with pytest.raises(ValueError, match="build flags changed"):
    gate.checkout_policy(fx.source, head)


def test_release_flag_added(fx):
  head = _commit_change(fx, gate.SCONSCRIPT, SYNTH_SCONSCRIPT + 'common_flags += ["-DRELEASE"]\n')
  with pytest.raises(ValueError, match="build flags changed"):
    gate.checkout_policy(fx.source, head)


def test_signing_selection_changed(fx):
  head = _commit_change(fx, gate.SCONSCRIPT, SYNTH_SCONSCRIPT.replace('"certs" / "debug"', '"certs" / "other"'))
  with pytest.raises(ValueError, match="signing selection"):
    gate.checkout_policy(fx.source, head)


def test_certificate_changed(fx):
  head = _commit_change(fx, "panda/board/crypto/certs/release.pub", b"ssh-rsa replaced")
  with pytest.raises(ValueError, match="signing certificate changed"):
    gate.checkout_policy(fx.source, head)


def test_archive_policy_checked_too(fx):
  (fx.archive / "panda/board/crypto/certs/release.pub").write_bytes(b"ssh-rsa other")
  with pytest.raises(ValueError):
    fx.verify()


def test_test_file_edit_keeps_identity(fx):
  before = gate.inventory(fx.source)
  (fx.source / "panda_tici/tests/safety_f4/test_x.py").write_text("edited")
  (fx.source / "opendbc_repo/opendbc/safety/tests/test_mode.py").write_text("edited")
  assert before == gate.inventory(fx.source)


def test_real_tree_policy():
  gate.build_policy(ROOT)


def test_real_tree_inventory_matches_build_identity_f4():
  spec = importlib.util.spec_from_file_location("build_identity_f4", ROOT / "panda_tici/build_identity_f4.py")
  bi = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(bi)
  assert gate.inventory(ROOT) == bi.inventory(ROOT)
  assert not any("tests" in Path(n).parts for n in gate.inventory(ROOT))


def test_real_tree_link_gate_limits_unchanged():
  lg = gate.load_link_gate(ROOT)
  assert (lg.ESTACK, lg.APP_START, lg.APP_MAX, lg.STACK_HEADROOM) == (0x2001FFFC, 0x08004000, 0x5C000, 0x2000)
  assert lg.ALLOWED_HOOKS == {"nooutput_hooks", "elm327_hooks", "tesla_hooks"}


def test_missing_bootstub_blocks_with_a_clear_reason(fx):
  (fx.first / gate.BOOTSTUB).unlink()
  with pytest.raises(ValueError, match="bootstub image missing"):
    fx.verify()


def test_bad_bootstub_blocks(fx):
  (fx.first / gate.BOOTSTUB).write_bytes(struct.pack("<II", 0x2001FFFC, 0x08004001) + b"\0" * 64)
  fx.record(fx.first)
  with pytest.raises(ValueError, match="reset vector"):
    fx.verify()
