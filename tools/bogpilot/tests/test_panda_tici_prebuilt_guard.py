"""comma 3 pre-push guard: the prebuilt F4 panda firmware must be built from the pushed tree's panda_tici source and pass
the F4 size gate. Synthetic prebuilts on a copy of this tree's F4 sources; no ARM build, key or device."""
import importlib.util
import io
import re
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile

import pytest

from tools.bogpilot import panda_tici_prebuilt_guard as g

ROOT = Path(__file__).resolve().parents[3]
SYNTH_EMAIL = "@".join(("test", "example.invalid"))
F4_SOURCES = ("panda_tici", "opendbc_repo/opendbc/safety", "common/version.h", "openpilot/common/version.h")
MODE_FILE = "opendbc_repo/opendbc/safety/modes/tesla.h"

_spec = importlib.util.spec_from_file_location("f4_link_gate_tests", ROOT / "panda_tici/tests/safety_f4/test_f4_link_gate.py")
_lg_tests = importlib.util.module_from_spec(_spec)
import sys  # noqa: E402
sys.path.insert(0, str(ROOT / "panda_tici/tests/safety_f4"))
_spec.loader.exec_module(_lg_tests)


def git(root, *args):
  return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL).decode().strip()


def commit(root, msg="change"):
  git(root, "add", "-A")
  git(root, "-c", "user.name=Synthetic", "-c", "user.email=" + SYNTH_EMAIL, "commit", "-qm", msg)
  return git(root, "rev-parse", "HEAD")


def signed_image(version, extra=b""):
  payload = b"\0" * 4 + b"synthetic f4 app " + extra + version.encode() + b"\0" + b"VERS" + struct.pack("<I", 2)
  return struct.pack("<I", len(payload)) + payload[4:] + b"\x5a" * 128


def bootstub_image(sp=0x2001FFFC, reset=0x08000201, size=4096, extra=b""):
  return struct.pack("<II", sp, reset) + extra + b"\0" * (size - 8 - len(extra))


def stamp(root, source, ident, state="c", image=None, elf=None, bootstub=None):
  version = f"DEV-{source}-{state}-{ident}-DEBUG"
  obj = root / g.OBJ
  (obj / "panda").mkdir(parents=True, exist_ok=True)
  (obj / "version").write_text(version)
  (obj / "gitversion.h").write_text(f'const uint8_t gitversion[{len(version) + 1}] = "{version}";\n')
  (obj / "panda.bin.signed").write_bytes(image if image is not None else signed_image(version))
  (obj / "panda/main.elf").write_bytes(elf if elf is not None else _lg_tests.good() + version.encode() + b"\0")
  (obj / "bootstub.panda.bin").write_bytes(bootstub if bootstub is not None else bootstub_image(extra=version.encode()))
  return version


@pytest.fixture(scope="module")
def sources(tmp_path_factory):
  out = tmp_path_factory.mktemp("f4_sources")
  data = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD", "--", *F4_SOURCES], check=True, capture_output=True).stdout
  with tarfile.open(fileobj=io.BytesIO(data)) as tar:
    tar.extractall(out)
  shutil.rmtree(out / g.OBJ, ignore_errors=True)
  return out


@pytest.fixture
def repo(tmp_path, sources):
  root = tmp_path / "repo"
  shutil.copytree(sources, root, symlinks=True)
  git(tmp_path, "init", "-q", str(root))
  source = commit(root, "source")
  bi = g.load_file_module(root, g.BUILD_IDENTITY_FILE, "build_identity_f4")
  ident = bi.digest(bi.inventory(root))[:8]
  stamp(root, source, ident)
  out = commit(root, "prebuilt")
  return root, source, out, ident


def git_check(root, rev="HEAD"):
  return g.check_git(root / ".git", rev)


def test_pass_root_and_git(repo):
  root, source, _out, ident = repo
  assert ident in g.check_root(root)
  assert source[:12] in git_check(root)
  assert g.main(["--root", str(root)]) == 0
  assert g.main(["--git-dir", str(root / ".git")]) == 0


def test_git_inventory_equals_filesystem_inventory(repo):
  root, *_ = repo
  bi = g.load_file_module(root, g.BUILD_IDENTITY_FILE, "build_identity_f4")
  assert g.git_inventory(root / ".git", "HEAD", bi) == bi.inventory(root)


@pytest.mark.parametrize("rel", ["panda_tici/board/main.c", MODE_FILE, "openpilot/common/version.h"])
def test_f4_source_change_without_rebuild_refused(repo, rel):
  root, *_ = repo
  p = root / rel
  p.write_text(p.read_text() + "\n// changed\n")
  commit(root)
  with pytest.raises(ValueError, match="rebuild the F4 firmware"):
    git_check(root)
  with pytest.raises(ValueError, match="rebuild the F4 firmware"):
    g.check_root(root)
  assert g.main(["--git-dir", str(root / ".git")]) == 1


def test_h7_only_change_keeps_the_f4_identity(repo):
  root, *_ = repo
  (root / "panda/board").mkdir(parents=True, exist_ok=True)
  (root / "panda/board/main.c").write_text("H7 only\n")
  (root / "SConstruct").write_text("allowed_system_libs = ['usb-1.0']\n")
  commit(root)
  assert git_check(root)


def test_test_only_change_passes(repo):
  root, *_ = repo
  p = next((root / "panda_tici/tests/safety_f4").glob("test_*.py"))
  p.write_text(p.read_text() + "\n# edited test\n")
  commit(root)
  assert git_check(root)
  assert g.main(["--root", str(root)]) == 0


def test_source_pin_break_refused_in_root_mode(repo):
  root, *_ = repo
  p = root / "panda_tici/board/safety_f4.h"
  p.write_text(p.read_text() + "\n/* hand edit */\n")
  with pytest.raises(ValueError, match="F4 source pins failed"):
    g.check_root(root)


def test_source_commit_not_an_ancestor_refused(repo):
  root, _source, _out, ident = repo
  stamp(root, "f" * 40, ident)
  commit(root)
  with pytest.raises((ValueError, subprocess.CalledProcessError)):
    git_check(root)
  assert g.main(["--git-dir", str(root / ".git")]) == 1


def test_source_commit_with_other_identity_refused(repo):
  root, *_ = repo
  p = root / "panda_tici/board/main.c"
  original = p.read_text()
  p.write_text(original + "\n// older source\n")
  other = commit(root, "other source")
  p.write_text(original)
  bi = g.load_file_module(root, g.BUILD_IDENTITY_FILE, "build_identity_f4")
  stamp(root, other, bi.digest(bi.inventory(root))[:8])
  commit(root)
  with pytest.raises(ValueError, match="has F4 identity"):
    git_check(root)


def test_dirty_build_refused(repo):
  root, source, _out, ident = repo
  stamp(root, source, ident, state="d")
  commit(root)
  with pytest.raises(ValueError, match="dirty"):
    git_check(root)


def test_gitversion_mismatch_refused(repo):
  root, *_ = repo
  (root / g.GITVERSION_FILE).write_text('const uint8_t gitversion[4] = "old";\n')
  commit(root)
  with pytest.raises(ValueError, match="gitversion.h"):
    git_check(root)


def test_image_with_stale_version_refused(repo):
  root, source, _out, ident = repo
  stamp(root, source, ident, image=signed_image(f"DEV-{'e' * 40}-c-{ident}-DEBUG"))
  commit(root)
  with pytest.raises(ValueError, match="does not embed exactly"):
    git_check(root)


def test_image_with_two_versions_refused(repo):
  root, source, _out, ident = repo
  version = f"DEV-{source}-c-{ident}-DEBUG"
  stamp(root, source, ident, image=signed_image(version, extra=b"DEV-old-c-00000000-DEBUG\0"))
  with pytest.raises(ValueError, match="does not embed exactly"):
    g.check_root(root)


@pytest.mark.parametrize("damage,match", [(lambda b: b[:-1], "length header"),
                                          (lambda b: b.replace(b"VERS", b"VERX"), "VERS 2"),
                                          (lambda b: b[:40], "length header|too short")])
def test_malformed_image_refused(repo, damage, match):
  root, source, _out, ident = repo
  version = f"DEV-{source}-c-{ident}-DEBUG"
  stamp(root, source, ident, image=damage(signed_image(version)))
  with pytest.raises(ValueError, match=match):
    g.check_root(root)


def test_elf_failing_the_size_gate_refused(repo):
  root, source, _out, ident = repo
  version = f"DEV-{source}-c-{ident}-DEBUG"
  too_little_stack = _lg_tests.good(ebss=_lg_tests.g.ESTACK - 0x1000) + version.encode() + b"\0"
  stamp(root, source, ident, elf=too_little_stack)
  commit(root)
  with pytest.raises(ValueError, match="F4 size gate failed: stack headroom"):
    git_check(root)


def test_elf_with_non_tesla_hooks_refused(repo):
  root, source, _out, ident = repo
  version = f"DEV-{source}-c-{ident}-DEBUG"
  elf = _lg_tests.good(hooks=("nooutput_hooks", "elm327_hooks", "tesla_hooks", "honda_nidec_hooks")) + version.encode() + b"\0"
  stamp(root, source, ident, elf=elf)
  with pytest.raises(ValueError, match="non-Tesla safety hooks"):
    g.check_root(root)


def test_elf_without_the_version_refused(repo):
  root, source, _out, ident = repo
  stamp(root, source, ident, elf=_lg_tests.good())
  with pytest.raises(ValueError, match="main.elf does not embed"):
    g.check_root(root)


def test_not_an_elf_refused(repo):
  root, source, _out, ident = repo
  version = f"DEV-{source}-c-{ident}-DEBUG"
  stamp(root, source, ident, elf=b"not an elf at all " * 4 + version.encode() + b"\0")
  with pytest.raises(ValueError, match="could not read main.elf"):
    g.check_root(root)


@pytest.mark.parametrize("name", ["version", "panda.bin.signed", "bootstub.panda.bin"])
def test_missing_prebuilt_file_refused(repo, name):
  root, *_ = repo
  (root / g.OBJ / name).unlink()
  assert g.main(["--root", str(root)]) == 1
  commit(root)
  assert g.main(["--git-dir", str(root / ".git")]) == 1


def test_no_hardcoded_identity():
  text = (ROOT / "tools/bogpilot/panda_tici_prebuilt_guard.py").read_text()
  assert "836d6380" not in text and "DEV-8283" not in text


def _real_tree_tracked():
  tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--error-unmatch", g.VERSION_FILE], capture_output=True)
  if tracked.returncode != 0:
    pytest.skip("comma 3: the F4 prebuilt is not committed on this tree")


def test_real_tree():
  _real_tree_tracked()
  assert g.main(["--root", str(ROOT)]) == 0


def test_real_tree_images_and_version():
  """The committed F4 set: bootstub, signed app and version, consistent with each other and with the F4 source."""
  _real_tree_tracked()
  link_gate = g.load_file_module(ROOT, g.LINK_GATE_FILE, "f4_link_gate")
  version = (ROOT / g.VERSION_FILE).read_text().strip()
  assert re.fullmatch(r"DEV-[0-9a-f]{40}-c-[0-9a-f]{8}-DEBUG", version)
  bootstub = (ROOT / g.BOOTSTUB_FILE).read_bytes()
  assert 0 < len(bootstub) <= link_gate.APP_START - link_gate.FLASH_START
  sp, reset = struct.unpack("<II", bootstub[:8])
  assert sp == link_gate.ESTACK and reset & 1 and link_gate.FLASH_START <= reset & ~1 < link_gate.APP_START
  image = (ROOT / g.IMAGE_FILE).read_bytes()
  g.check_image(image, version)
  assert len(image) < link_gate.APP_MAX
  g.check_bootstub(link_gate, bootstub, version)
  bi = g.load_file_module(ROOT, g.BUILD_IDENTITY_FILE, "build_identity_f4")
  assert version.split("-")[3] == bi.digest(bi.inventory(ROOT))[:8]
  assert g.check_git(ROOT / ".git" if (ROOT / ".git").is_dir() else subprocess.check_output(
    ["git", "-C", str(ROOT), "rev-parse", "--git-common-dir"], text=True).strip(), "HEAD")


def test_elf_and_gitversion_are_optional_but_checked_when_present(repo):
  root, *_ = repo
  (root / g.GITVERSION_FILE).unlink()
  (root / g.ELF_FILE).unlink()
  assert "main.elf not committed" in g.check_root(root)
  commit(root, "committed set only")
  assert "main.elf not committed" in git_check(root)
  (root / g.OBJ / "panda").mkdir(exist_ok=True)
  (root / g.ELF_FILE).write_bytes(_lg_tests.good() + b"DEV-" + b"0" * 40 + b"-c-00000000-DEBUG\0")
  with pytest.raises(ValueError, match="does not embed the committed version"):
    g.check_root(root)
  (root / g.ELF_FILE).unlink()
  (root / g.GITVERSION_FILE).write_text('const uint8_t gitversion[3] = "x";\n')
  with pytest.raises(ValueError, match="gitversion.h does not match"):
    g.check_root(root)


def test_image_too_big_refused_without_elf(repo):
  root, source, _out, ident = repo
  (root / g.ELF_FILE).unlink()
  version = (root / g.VERSION_FILE).read_text().strip()
  (root / g.IMAGE_FILE).write_bytes(signed_image(version, extra=b"\0" * 0x5C000))
  with pytest.raises(ValueError, match="does not fit"):
    g.check_root(root)


def test_missing_bootstub_refused_in_both_modes(repo):
  root, *_ = repo
  (root / g.BOOTSTUB_FILE).unlink()
  with pytest.raises(ValueError, match="bootstub image missing"):
    g.check_root(root)
  commit(root, "app image only")
  with pytest.raises(ValueError, match="Both the bootstub and the app image are required"):
    git_check(root)
  assert g.main(["--git-dir", str(root / ".git")]) == 1


@pytest.mark.parametrize("bootstub,match", [
  (b"\x7fELF" + b"\0" * 60, "not a raw bootstub"),
  (bootstub_image(size=0x4001), "bootstub sector"),
  (bootstub_image(sp=0x20020000), "stack top"),
  (bootstub_image(reset=0x08004001), "reset vector"),
  (bootstub_image(reset=0x08000200), "reset vector"),
  (bootstub_image(extra=b"DEV-" + b"0" * 40 + b"-c-00000000-DEBUG"), "another firmware version"),
])
def test_bad_bootstub_refused(repo, bootstub, match):
  root, *_ = repo
  (root / g.BOOTSTUB_FILE).write_bytes(bootstub)
  with pytest.raises(ValueError, match=match):
    g.check_root(root)
  commit(root, "bad bootstub")
  with pytest.raises(ValueError, match=match):
    git_check(root)


def test_bootstub_without_version_string_accepted(repo):
  root, *_ = repo
  (root / g.BOOTSTUB_FILE).write_bytes(bootstub_image())
  assert g.check_root(root)
