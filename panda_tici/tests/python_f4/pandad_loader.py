"""Load openpilot/selfdrive/pandad/pandad.py on a host with every device-facing import stubbed."""
import __future__
import sys
import types
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
PANDAD_PY = REPO / 'openpilot' / 'selfdrive' / 'pandad' / 'pandad.py'


def _module(name, **attrs):
  m = types.ModuleType(name)
  for k, v in attrs.items():
    setattr(m, k, v)
  return m


def load_pandad(panda_lib=None, extra_modules=None):
  """Returns (module, stubs). panda_lib: module exposing Panda/PandaDFU for the `from ... import` line."""
  stubs = types.SimpleNamespace(
    Panda=mock.MagicMock(name='Panda'),
    PandaDFU=mock.MagicMock(name='PandaDFU'),
    HARDWARE=mock.MagicMock(name='HARDWARE'),
    cloudlog=mock.MagicMock(name='cloudlog'),
    Params=mock.MagicMock(name='Params'),
  )
  modules = {
    'panda': _module('panda', Panda=stubs.Panda, PandaDFU=stubs.PandaDFU),
    'openpilot': _module('openpilot'),
    'openpilot.common': _module('openpilot.common'),
    'openpilot.common.basedir': _module('openpilot.common.basedir', BASEDIR=str(REPO)),
    'openpilot.common.params': _module('openpilot.common.params', Params=stubs.Params),
    'openpilot.common.hardware': _module('openpilot.common.hardware', HARDWARE=stubs.HARDWARE),
    'openpilot.common.swaglog': _module('openpilot.common.swaglog', cloudlog=stubs.cloudlog),
  }
  if panda_lib is not None:
    modules.update(panda_lib)
  if extra_modules:
    modules.update(extra_modules)
  src = PANDAD_PY.read_text()
  code = compile(src, str(PANDAD_PY), 'exec', flags=__future__.annotations.compiler_flag, dont_inherit=True)
  mod = types.ModuleType('pandad_under_test')
  mod.__file__ = str(PANDAD_PY)
  with mock.patch.dict(sys.modules, modules):
    exec(code, mod.__dict__)
  return mod, stubs, modules
