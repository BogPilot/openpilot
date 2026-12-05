"""comma 3 release package checks on real sources: the pinned AGNOS 18.4 + 12.8 abl/boot manifests, and the F4 panda
firmware (prebuilt guard, F4 source provenance, code 4 recovery pairing). Synthetic F4 prebuilts; no ARM build or key."""
import importlib.util
import json
from pathlib import Path
import shutil

import pytest

from tools.bogpilot import rc_package as m
from tools.bogpilot.tests.test_panda_tici_prebuilt_guard import commit, git, sources, stamp  # noqa: F401
from tools.bogpilot import panda_tici_prebuilt_guard as g

ROOT = Path(__file__).resolve().parents[3]
AGNOS_FILES = (m.AGNOS_MANIFEST, m.ALL_PARTITIONS, m.C3_MANIFEST)


def copy_agnos(dst):
  for name in AGNOS_FILES:
    (dst / name).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / name, dst / name)


def test_real_agnos_manifests_pass(tmp_path):
  copy_agnos(tmp_path)
  out = m.check_c3_agnos(tmp_path, set(AGNOS_FILES))
  assert out["agnos_version"] == "18.4" and out["from_12_8"] == ["abl", "boot"]


def test_missing_agnos_file_refused(tmp_path):
  copy_agnos(tmp_path)
  with pytest.raises(ValueError, match="missing"):
    m.check_c3_agnos(tmp_path, set(AGNOS_FILES) - {m.ALL_PARTITIONS})


def edit_json(path, fn):
  data = json.loads(path.read_text())
  fn(data)
  path.write_text(json.dumps(data, indent=2))


def test_19_9_or_18_4_boot_refused(tmp_path):
  copy_agnos(tmp_path)
  def boot_from_18_4(rows):
    boot = next(r for r in rows if r["name"] == "boot")
    boot["hash"] = "0" * 64
  edit_json(tmp_path / m.AGNOS_MANIFEST, boot_from_18_4)
  with pytest.raises(ValueError, match="pinned comma 3 composition"):
    m.check_c3_agnos(tmp_path, set(AGNOS_FILES))


def test_all_partitions_must_match_flash_manifest_and_keep_userdata_30(tmp_path):
  copy_agnos(tmp_path)
  edit_json(tmp_path / m.ALL_PARTITIONS, lambda rows: rows.pop())  # userdata_30 is last
  with pytest.raises(ValueError, match="userdata_30"):
    m.check_c3_agnos(tmp_path, set(AGNOS_FILES))
  copy_agnos(tmp_path)
  def change_abl(rows):
    next(r for r in rows if r["name"] == "abl")["size"] += 1
  edit_json(tmp_path / m.ALL_PARTITIONS, change_abl)
  with pytest.raises(ValueError, match="differs from the flash manifest: abl"):
    m.check_c3_agnos(tmp_path, set(AGNOS_FILES))


def test_agnos_pin_must_be_18_4(tmp_path):
  copy_agnos(tmp_path)
  p = tmp_path / m.C3_MANIFEST
  p.write_text(p.read_text().replace('AGNOS_VERSION = "18.4"', 'AGNOS_VERSION = "19.9"'))
  with pytest.raises(ValueError, match="not 18.4"):
    m.check_c3_agnos(tmp_path, set(AGNOS_FILES))


def load_bi(root):
  spec = importlib.util.spec_from_file_location("bi_f4_test", root / g.BUILD_IDENTITY_FILE)
  bi = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(bi)
  return bi


@pytest.fixture
def candidate(tmp_path, sources):  # noqa: F811
  root = tmp_path / "repo"
  shutil.copytree(sources, root, symlinks=True)
  rec = root / "opendbc_repo/opendbc/car/tesla_ap1/epas_gate.py"
  rec.parent.mkdir(parents=True, exist_ok=True)
  shutil.copy2(ROOT / "opendbc_repo/opendbc/car/tesla_ap1/epas_gate.py", rec)
  git(tmp_path, "init", "-q", str(root))
  source = commit(root, "source")
  bi = load_bi(root)
  stamp(root, source, bi.digest(bi.inventory(root))[:8])
  out = commit(root, "prebuilt")
  (root / m.F4_SOURCE_MANIFEST).write_text(json.dumps(bi.capture(root), indent=2))
  return root, out


def test_f4_firmware_passes_and_pairs_the_code4_recovery(candidate):
  root, out = candidate
  got = m.check_c3_firmware(root, out, set())
  assert got["target"] == "tici-f4" and got["code4_recovery"] == "paired with the F4 firmware"
  assert got["version"].endswith("-DEBUG") and got["guard"]


def test_f4_provenance_for_another_commit_refused(candidate):
  root, out = candidate
  with pytest.raises(ValueError, match="stale/dirty"):
    m.check_c3_firmware(root, "0" * 40, set())


def test_f4_provenance_missing_refused(candidate):
  root, out = candidate
  (root / m.F4_SOURCE_MANIFEST).unlink()
  with pytest.raises(ValueError, match="provenance missing"):
    m.check_c3_firmware(root, out, set())


def test_f4_source_change_refused(candidate):
  root, out = candidate
  p = root / "panda_tici/board/main.c"
  p.write_text(p.read_text() + "\n// changed\n")
  with pytest.raises(ValueError):
    m.check_c3_firmware(root, out, set())


def test_code4_recovery_without_panda_rule_refused(candidate):
  root, out = candidate
  p = root / "opendbc_repo/opendbc/safety/modes/tesla_ap1.h"
  p.write_text(p.read_text().replace("tesla_ap1_epas_tmp_fault_ready", "renamed_ready"))
  with pytest.raises(ValueError):
    m.check_c3_firmware(root, out, set())


def test_verify_runs_both_comma3_checks_after_the_h7_provenance():
  src = Path(m.__file__).read_text()
  start = src.index("provenance = validate_panda(root, candidate, exclusions)\n")
  assert start < src.index("check_c3_agnos(root, names)", start) < src.index("check_c3_firmware(root, candidate, names)", start)
