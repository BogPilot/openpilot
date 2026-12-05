"""Shared helpers for the comma 3 (tici) F4 host-side tests. Standard library only."""
import os
from pathlib import Path
import subprocess
import tempfile

REPO = Path(__file__).resolve().parents[3]
PANDA_TICI = REPO / 'panda_tici'
SHIM_DIR = PANDA_TICI / 'board' / 'f4_shim'
SHIM_CAN_H = SHIM_DIR / 'opendbc' / 'safety' / 'can.h'
OPENDBC_ROOT = REPO / 'opendbc_repo'
LIVE_SAFETY = OPENDBC_ROOT / 'opendbc' / 'safety'
LIVE_CAN_H = LIVE_SAFETY / 'can.h'


def nice_cmd(cmd):
  return ['nice', '-n', '10', *cmd]


def compile_and_run(source: str, include_dirs, extra_flags=()):
  """Compile a small host C program with the system cc and return its stdout."""
  with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    exe = Path(d) / 't'
    src.write_text(source)
    cmd = ['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', *extra_flags]
    for inc in include_dirs:
      cmd += ['-I', str(inc)]
    cmd += [str(src), '-o', str(exe)]
    subprocess.run(nice_cmd(cmd), check=True, capture_output=True, text=True)
    return subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout


def compile_fails(source: str, include_dirs, extra_flags=()):
  with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(source)
    cmd = ['cc', '-std=gnu11', '-fsyntax-only', *extra_flags]
    for inc in include_dirs:
      cmd += ['-I', str(inc)]
    cmd += [str(src)]
    r = subprocess.run(nice_cmd(cmd), capture_output=True, text=True)
    return r.returncode != 0, r.stderr


def env_tmpdir():
  return os.environ.get('TMPDIR', tempfile.gettempdir())
