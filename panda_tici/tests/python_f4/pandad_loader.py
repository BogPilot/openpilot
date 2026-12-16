"""Load openpilot/selfdrive/pandad/pandad.py on a host with every device-facing import stubbed."""
import __future__
import importlib.util
import sys
import types
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
PANDAD_DIR = REPO / 'openpilot' / 'selfdrive' / 'pandad'
PANDAD_PY = PANDAD_DIR / 'pandad.py'
USB_ACCESS_PY = PANDAD_DIR / 'usb_access.py'


def _module(name, **attrs):
  m = types.ModuleType(name)
  for k, v in attrs.items():
    setattr(m, k, v)
  return m


def _package(name, path):
  # Parent packages need __path__ so 'from openpilot.selfdrive.pandad import usb_access' resolves.
  m = _module(name)
  m.__path__ = [str(path)]
  m.__package__ = name
  return m


def _real_usb_access():
  # usb_access.py imports only the standard library, so the real file is loaded by path.
  name = 'openpilot.selfdrive.pandad.usb_access'
  spec = importlib.util.spec_from_file_location(name, USB_ACCESS_PY)
  return spec, importlib.util.module_from_spec(spec)


def load_pandad(panda_lib=None, extra_modules=None):
  """Returns (module, stubs). panda_lib: module exposing Panda/PandaDFU for the `from ... import` line."""
  stubs = types.SimpleNamespace(
    Panda=mock.MagicMock(name='Panda'),
    PandaDFU=mock.MagicMock(name='PandaDFU'),
    HARDWARE=mock.MagicMock(name='HARDWARE'),
    cloudlog=mock.MagicMock(name='cloudlog'),
    Params=mock.MagicMock(name='Params'),
  )
  if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
  from panda_tici.python import PandaFirmwareMismatch, PandaRefused  # real exception classes; device classes are mocks
  stubs.PandaRefused, stubs.PandaFirmwareMismatch = PandaRefused, PandaFirmwareMismatch
  modules = {
    'panda': None,  # the H7 panda library must not be used on a comma 3
    'panda_tici.python': _module('panda_tici.python', Panda=stubs.Panda, PandaDFU=stubs.PandaDFU,
                                 PandaRefused=PandaRefused, PandaFirmwareMismatch=PandaFirmwareMismatch,
                                 flasher_problems=lambda: []),
    'openpilot': _package('openpilot', REPO / 'openpilot'),
    'openpilot.common': _package('openpilot.common', REPO / 'openpilot' / 'common'),
    'openpilot.selfdrive': _package('openpilot.selfdrive', REPO / 'openpilot' / 'selfdrive'),
    'openpilot.selfdrive.pandad': _package('openpilot.selfdrive.pandad', PANDAD_DIR),
    'openpilot.common.basedir': _module('openpilot.common.basedir', BASEDIR=str(REPO)),
    'openpilot.common.params': _module('openpilot.common.params', Params=stubs.Params),
    'openpilot.common.hardware': _module('openpilot.common.hardware', HARDWARE=stubs.HARDWARE),
    'openpilot.common.swaglog': _module('openpilot.common.swaglog', cloudlog=stubs.cloudlog),
  }
  usb_spec, usb_access = _real_usb_access()
  modules['openpilot.selfdrive.pandad.usb_access'] = usb_access
  modules['openpilot.selfdrive.pandad'].usb_access = usb_access
  if panda_lib is not None:
    modules.update(panda_lib)
  if extra_modules:
    modules.update(extra_modules)
  src = PANDAD_PY.read_text()
  code = compile(src, str(PANDAD_PY), 'exec', flags=__future__.annotations.compiler_flag, dont_inherit=True)
  mod = types.ModuleType('pandad_under_test')
  mod.__file__ = str(PANDAD_PY)
  with mock.patch.dict(sys.modules, modules):
    if sys.modules.get('openpilot.selfdrive.pandad.usb_access') is usb_access:
      usb_spec.loader.exec_module(usb_access)  # runs with itself registered, as dataclasses expects
    exec(code, mod.__dict__)
  return mod, stubs, modules
