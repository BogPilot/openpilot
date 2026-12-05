#!/usr/bin/env python3
"""Divergence report for the comma 3 (tici) branch.

Lists every path that differs between the synced bogpilot-tesla-fix commit and a head commit, with a category and a
hunk summary, lists every committed binary that changed (sha256 and the last commit that touched it), and checks that
each changed path is covered by the path index in docs/tesla/DIVERGENCES_C3.md.

Verdict: PASS only if every changed path is documented. Exit 0 = PASS, 1 = FAIL, 2 = usage or git error.
Read-only: it runs git plumbing commands and never writes inside the repository.

The base defaults to the commit recorded on the `Synced with bogpilot-tesla-fix at:` line of the divergence doc, read
from the head commit, so the report checks exactly what the head commit says about itself.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

DOC_PATH = "docs/tesla/DIVERGENCES_C3.md"
INDEX_HEADING = "## Path index"
SYNC_RE = re.compile(r"^Synced with bogpilot-tesla-fix at: `([0-9a-f]{7,40})`", re.MULTILINE)
INDEX_ENTRY_RE = re.compile(r"^- `([^`]+)`", re.MULTILINE)

CATEGORIES = (
  ("docs", re.compile(r"(^docs/|\.md$|^README|^RELEASES|^LICENSE)")),
  ("test", re.compile(r"(/tests?/|(^|/)test_[^/]*$|_test\.[a-z]+$)")),
  ("tool", re.compile(r"^tools/")),
  ("launch", re.compile(r"^launch_[^/]*\.sh$")),
  ("safety", re.compile(r"(^opendbc_repo/opendbc/safety/|^panda[^/]*/board/)")),
  ("config", re.compile(r"\.(json|toml|ya?ml|cfg|ini)$|(^|/)SCons(cript|truct)$")),
  ("code-python", re.compile(r"\.py$")),
  ("code-c", re.compile(r"\.(c|cc|cpp|h|hpp)$")),
  ("shell", re.compile(r"\.sh$")),
)


class GitError(RuntimeError):
  pass


def git(repo: Path, *args: str, text: bool = True):
  r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=text, check=False)
  if r.returncode != 0:
    err = r.stderr if text else r.stderr.decode(errors="replace")
    raise GitError(f"git {' '.join(args)}: {err.strip()}")
  return r.stdout


@dataclass
class Change:
  status: str
  path: str
  added: int | None  # None for binary files
  removed: int | None
  hunks: int
  category: str
  documented_by: str | None = None

  @property
  def binary(self) -> bool:
    return self.added is None


@dataclass
class Report:
  base: str
  head: str
  changes: list[Change] = field(default_factory=list)
  index: list[str] = field(default_factory=list)
  errors: list[str] = field(default_factory=list)
  binaries: list[tuple[str, str, str]] = field(default_factory=list)  # (path, sha256 or "deleted", last commit)

  @property
  def undocumented(self) -> list[Change]:
    return [c for c in self.changes if c.documented_by is None]

  @property
  def unused_index(self) -> list[str]:
    used = {c.documented_by for c in self.changes}
    return [e for e in self.index if e not in used]

  @property
  def passed(self) -> bool:
    return not self.errors and not self.undocumented


def categorize(path: str) -> str:
  for name, rx in CATEGORIES:
    if rx.search(path):
      return name
  return "other"


def parse_index(doc_text: str) -> list[str]:
  """Backticked path or glob at the start of each list item in the '## Path index' section."""
  start = doc_text.find("\n" + INDEX_HEADING + "\n")
  if start < 0:
    return []
  body = doc_text[start + len(INDEX_HEADING) + 2:]
  nxt = re.search(r"^## ", body, re.MULTILINE)
  if nxt:
    body = body[:nxt.start()]
  return INDEX_ENTRY_RE.findall(body)


def match_index(path: str, index: list[str]) -> str | None:
  """Exact path first, then the first glob that matches. '**' matches across directories."""
  if path in index:
    return path
  for entry in index:
    if any(ch in entry for ch in "*?["):
      if fnmatch.fnmatchcase(path, entry.replace("**", "*")):
        return entry
  return None


def sync_base(doc_text: str) -> str | None:
  m = SYNC_RE.search(doc_text)
  return m.group(1) if m else None


def build_report(repo: Path, head: str = "HEAD", base: str | None = None, doc: str = DOC_PATH) -> Report:
  head_sha = git(repo, "rev-parse", "--verify", head + "^{commit}").strip()
  try:
    doc_text = git(repo, "show", f"{head_sha}:{doc}")
  except GitError:
    doc_text = ""
  if base is None:
    base = sync_base(doc_text)
    if base is None:
      rep = Report(base="?", head=head_sha)
      rep.errors.append(f"{doc}: no 'Synced with bogpilot-tesla-fix at:' line and no --base given")
      return rep
  base_sha = git(repo, "rev-parse", "--verify", base + "^{commit}").strip()
  rep = Report(base=base_sha, head=head_sha, index=parse_index(doc_text))

  numstat = {}
  for line in git(repo, "diff", "--numstat", "--no-renames", base_sha, head_sha).splitlines():
    a, r, p = line.split("\t", 2)
    numstat[p] = (None, None) if a == "-" else (int(a), int(r))
  hunks: dict[str, int] = {}
  cur = None
  for line in git(repo, "diff", "-U0", "--no-renames", "--no-color", base_sha, head_sha).splitlines():
    if line.startswith("+++ b/") or line.startswith("--- a/"):
      cur = line[6:]
    elif line.startswith("diff --git"):
      cur = None
    elif line.startswith("@@") and cur is not None:
      hunks[cur] = hunks.get(cur, 0) + 1

  for line in git(repo, "diff", "--name-status", "--no-renames", base_sha, head_sha).splitlines():
    st, p = line.split("\t", 1)
    a, r = numstat.get(p, (0, 0))
    ch = Change(status=st, path=p, added=a, removed=r, hunks=hunks.get(p, 0), category=categorize(p))
    if ch.binary:
      ch.category = "binary"
    ch.documented_by = match_index(p, rep.index)
    rep.changes.append(ch)
    if ch.binary:
      if st == "D":
        digest = "deleted"
      else:
        blob = git(repo, "cat-file", "blob", f"{head_sha}:{p}", text=False)
        digest = hashlib.sha256(blob).hexdigest()
      last = git(repo, "log", "-1", "--format=%h", head_sha, "--", p).strip()
      rep.binaries.append((p, digest, last))

  if not doc_text:
    rep.errors.append(f"{doc} is missing in {head_sha[:12]}")
  elif not rep.index:
    rep.errors.append(f"{doc} has no '{INDEX_HEADING}' entries")
  return rep


def render(rep: Report) -> str:
  out = ["# comma 3 divergence report", "", f"- base (bogpilot-tesla-fix): `{rep.base}`", f"- head: `{rep.head}`",
         f"- changed paths: {len(rep.changes)}; documented: {len(rep.changes) - len(rep.undocumented)};"
         f" undocumented: {len(rep.undocumented)}", ""]
  out += ["## Changed paths", "", "| status | path | category | + | - | hunks | documented by |", "|---|---|---|---|---|---|---|"]
  for c in rep.changes:
    plus = "bin" if c.binary else str(c.added)
    minus = "bin" if c.binary else str(c.removed)
    out.append(f"| {c.status} | `{c.path}` | {c.category} | {plus} | {minus} | {c.hunks} | "
               f"{'`' + c.documented_by + '`' if c.documented_by else '**MISSING**'} |")
  out += ["", "## Committed binaries changed", ""]
  out += [f"- `{p}` sha256 `{d}`, last changed in `{last}`" for p, d, last in rep.binaries] or ["- none"]
  if rep.unused_index:
    out += ["", "## Index entries matching no changed path (warning only)", ""]
    out += [f"- `{e}`" for e in rep.unused_index]
  if rep.errors:
    out += ["", "## Errors", ""] + [f"- {e}" for e in rep.errors]
  if rep.undocumented:
    out += ["", "## Undocumented changes", ""] + [f"- `{c.path}`" for c in rep.undocumented]
  out += ["", f"VERDICT: {'PASS' if rep.passed else 'FAIL'}", ""]
  return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
  ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
  ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
  ap.add_argument("--base", default=None, help="base commit (default: the sync line in the divergence doc)")
  ap.add_argument("--head", default="HEAD")
  ap.add_argument("--doc", default=DOC_PATH)
  ap.add_argument("--out", type=Path, default=None, help="write the report here instead of stdout")
  args = ap.parse_args(argv)
  try:
    rep = build_report(args.repo, head=args.head, base=args.base, doc=args.doc)
  except GitError as e:
    print(f"ERROR: {e}", file=sys.stderr)
    return 2
  text = render(rep)
  if args.out:
    args.out.write_text(text)
    print(f"{'PASS' if rep.passed else 'FAIL'} {args.out}")
  else:
    print(text)
  return 0 if rep.passed else 1


if __name__ == "__main__":
  sys.exit(main())
