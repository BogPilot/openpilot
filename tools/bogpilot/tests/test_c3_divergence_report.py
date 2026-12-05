"""Self-test for the comma 3 divergence report: synthetic git repos in a temp dir, plus a run on this tree."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tools.bogpilot import c3_divergence_report as rpt

REPO = Path(__file__).resolve().parents[3]


def _git(repo: Path, *args: str) -> str:
  env_args = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=/dev/null",
              "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"]
  return subprocess.run(["git", *env_args, "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def _doc(base: str, index: list[str]) -> str:
  lines = ["# comma 3 divergences", "", f"Synced with bogpilot-tesla-fix at: `{base}`", "", "## Path index", ""]
  lines += [f"- `{e}`: test entry" for e in index]
  return "\n".join(lines + ["", "## Something else", "- `not/an/index/entry.py`", ""])


@pytest.fixture
def repo(tmp_path: Path):
  r = tmp_path / "repo"
  r.mkdir()
  _git(r, "init", "-q")
  (r / "keep.py").write_text("x = 1\n")
  (r / "gone.txt").write_text("bye\n")
  _git(r, "add", "-A")
  _git(r, "commit", "-q", "-m", "base")
  base = _git(r, "rev-parse", "HEAD").strip()
  return r, base


def _commit(r: Path, msg: str = "c") -> str:
  _git(r, "add", "-A")
  _git(r, "commit", "-q", "--allow-empty", "-m", msg)
  return _git(r, "rev-parse", "HEAD").strip()


def test_empty_diff_gives_zero_entries_and_passes(repo):
  r, base = repo
  rep = rpt.build_report(r, head=base, base=base, doc="DOC.md")
  # no doc in the tree at all is an error, even with an empty diff
  assert rep.changes == [] and not rep.passed
  (r / "DOC.md").write_text(_doc(base, ["DOC.md"]))
  _commit(r)
  head = _git(r, "rev-parse", "HEAD").strip()
  rep = rpt.build_report(r, head=head, base=head, doc="DOC.md")
  assert rep.changes == [] and rep.undocumented == [] and rep.passed


def test_synthetic_undocumented_change_fails(repo):
  r, base = repo
  (r / "DOC.md").write_text(_doc(base, ["DOC.md"]))
  (r / "keep.py").write_text("x = 2\n")
  head = _commit(r)
  rep = rpt.build_report(r, head=head, doc="DOC.md")
  assert rep.base == base
  assert [c.path for c in rep.undocumented] == ["keep.py"]
  assert not rep.passed
  assert "VERDICT: FAIL" in rpt.render(rep)
  assert rpt.main(["--repo", str(r), "--head", head, "--doc", "DOC.md"]) == 1


def test_every_changed_path_is_listed_and_documented(repo):
  r, base = repo
  (r / "keep.py").write_text("x = 2\ny = 3\n")
  (r / "gone.txt").unlink()
  (r / "pkg").mkdir()
  (r / "pkg" / "a.sh").write_text("echo a\n")
  (r / "pkg" / "blob.bin").write_bytes(b"\x00\x01\x02binary\x00")
  (r / "DOC.md").write_text(_doc(base, ["DOC.md", "keep.py", "gone.txt", "pkg/**"]))
  head = _commit(r)
  rep = rpt.build_report(r, head=head, doc="DOC.md")
  paths = {c.path: c for c in rep.changes}
  assert set(paths) == {"DOC.md", "keep.py", "gone.txt", "pkg/a.sh", "pkg/blob.bin"}
  assert paths["gone.txt"].status == "D" and paths["gone.txt"].hunks == 1
  assert paths["keep.py"].added == 2 and paths["keep.py"].removed == 1
  assert paths["pkg/a.sh"].documented_by == "pkg/**"
  assert paths["pkg/blob.bin"].binary and paths["pkg/blob.bin"].category == "binary"
  assert [b[0] for b in rep.binaries] == ["pkg/blob.bin"]
  assert len(rep.binaries[0][1]) == 64
  assert rep.passed, rpt.render(rep)
  assert rpt.main(["--repo", str(r), "--head", head, "--doc", "DOC.md"]) == 0


def test_entries_outside_the_index_section_do_not_count(repo):
  r, base = repo
  (r / "not").mkdir()
  (r / "not" / "an").mkdir()
  (r / "not" / "an" / "index").mkdir()
  (r / "not" / "an" / "index" / "entry.py").write_text("pass\n")
  (r / "DOC.md").write_text(_doc(base, ["DOC.md"]))
  head = _commit(r)
  rep = rpt.build_report(r, head=head, doc="DOC.md")
  assert [c.path for c in rep.undocumented] == ["not/an/index/entry.py"]


def test_missing_sync_line_or_bad_ref_fails_closed(repo):
  r, base = repo
  (r / "DOC.md").write_text("# no sync line\n\n## Path index\n\n- `DOC.md`\n")
  head = _commit(r)
  rep = rpt.build_report(r, head=head, doc="DOC.md")
  assert not rep.passed and rep.errors
  assert rpt.main(["--repo", str(r), "--head", head, "--doc", "DOC.md"]) == 1
  assert rpt.main(["--repo", str(r), "--head", head, "--base", "no-such-ref", "--doc", "DOC.md"]) == 2


def test_categories():
  assert rpt.categorize("docs/tesla/DIVERGENCES_C3.md") == "docs"
  assert rpt.categorize("tools/bogpilot/tests/test_x.py") == "test"
  assert rpt.categorize("tools/bogpilot/c3_divergence_report.py") == "tool"
  assert rpt.categorize("launch_chffrplus.sh") == "launch"
  assert rpt.categorize("opendbc_repo/opendbc/safety/safety.h") == "safety"
  assert rpt.categorize("openpilot/system/manager/process.py") == "code-python"


def test_this_tree_is_fully_documented():
  """Acceptance: on this branch every path changed since the synced bogpilot-tesla-fix commit is documented."""
  try:
    rep = rpt.build_report(REPO)
  except rpt.GitError as e:
    pytest.skip(f"not a full git checkout: {e}")
  assert rep.passed, rpt.render(rep)
