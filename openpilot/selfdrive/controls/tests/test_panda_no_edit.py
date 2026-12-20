"""Panda no-edit test (control-layering Phase B, section 12 of the proposal).

The control-layering work never edits panda firmware or safety code. This test pins, by sha256, every tracked file in
opendbc_repo/opendbc/safety/modes, the panda safety tests (opendbc_repo/opendbc/safety/tests) and panda/board at the BogPilot 1.0 base
29cc08ce. A change to any of them, or a new safety mode header, fails here and needs its own panda-safety review.
"""
import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
MANIFEST = json.loads((Path(__file__).with_name("panda_no_edit_manifest.json")).read_text())
FILES = MANIFEST["files"]


def _sha256(path):
  return hashlib.sha256(path.read_bytes()).hexdigest()


def test_manifest_covers_the_three_areas():
  assert MANIFEST["base"] == "29cc08ceebce05e1b3d8f0c627b1f0b0dd7536b5"
  for prefix in ("opendbc_repo/opendbc/safety/modes/", "opendbc_repo/opendbc/safety/tests/", "panda/board/"):
    assert any(f.startswith(prefix) for f in FILES), prefix
  assert "opendbc_repo/opendbc/safety/modes/tesla_ap1.h" in FILES
  assert "opendbc_repo/opendbc/safety/modes/tesla_preap.h" in FILES


@pytest.mark.parametrize("rel", sorted(FILES))
def test_file_unchanged(rel):
  path = ROOT / rel
  if rel.startswith("panda/") and not (ROOT / "panda" / "board").is_dir():
    pytest.skip("panda/board not present in this checkout")
  assert path.is_file(), f"{rel} is missing"
  assert _sha256(path) == FILES[rel], f"{rel} changed: panda firmware and safety code are frozen for this work"


def test_no_new_safety_mode():
  modes = ROOT / "opendbc_repo/opendbc/safety/modes"
  present = {f"opendbc_repo/opendbc/safety/modes/{p.name}" for p in modes.iterdir() if p.is_file()}
  pinned = {f for f in FILES if f.startswith("opendbc_repo/opendbc/safety/modes/")}
  assert present <= pinned, f"new safety mode files: {sorted(present - pinned)}"
