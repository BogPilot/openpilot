"""Local panda_tici images: paths, version, signature and the checks done before any flash."""
import os
import re
from itertools import accumulate

from . import constants
from .constants import APP_LAST_SECTOR_MAX, APP_MAX_BYTES, BOOTSTUB_MAX_BYTES, SECTOR_SIZES, SIGNATURE_LEN, VERSION_MAX

# build_identity_f4.firmware_version(): <builder>-<40 hex source commit>-<c|d>-<8 hex source sha256>-<build type>
VERSION_RE = re.compile(r'[A-Za-z0-9]+-[0-9a-f]{40}-[cd]-[0-9a-f]{8}-(DEBUG|RELEASE)')


class FirmwareError(RuntimeError):
  pass


def valid_version(version: str) -> bool:
  return len(version.encode()) <= VERSION_MAX and VERSION_RE.fullmatch(version) is not None


def read_version(path=None) -> str:
  path = path or constants.VERSION_FILE
  with open(path, encoding='ascii') as f:
    version = f.read()
  if not valid_version(version):
    raise FirmwareError(f'invalid firmware version file {path}')
  return version


def signature_of(code: bytes) -> bytes:
  if len(code) <= SIGNATURE_LEN:
    raise FirmwareError('image too small to carry a signature')
  return bytes(code[-SIGNATURE_LEN:])


def read_signature(path=None) -> bytes:
  path = path or constants.APP_IMAGE
  with open(path, 'rb') as f:
    return signature_of(f.read())


def app_last_sector(size: int) -> int:
  """Last flash sector an app image of this size reaches (comma flash_static), or -1 if it fits nowhere."""
  return next((i + 1 for i, v in enumerate(accumulate(SECTOR_SIZES[1:])) if v > size), -1)


def app_problems(code: bytes) -> list:
  problems = []
  if len(code) <= SIGNATURE_LEN:
    problems.append(f'app image too small ({len(code)} bytes)')
  last = app_last_sector(len(code))
  if len(code) >= APP_MAX_BYTES or not 1 <= last <= APP_LAST_SECTOR_MAX:
    problems.append(f'app image does not fit sectors 1-{APP_LAST_SECTOR_MAX} ({len(code)} bytes)')
  return problems


def bootstub_problems(code: bytes) -> list:
  if not 0 < len(code) <= BOOTSTUB_MAX_BYTES:
    return [f'bootstub image does not fit sector 0 ({len(code)} bytes)']
  return []


def _read(path: str):
  try:
    with open(path, 'rb') as f:
      return f.read()
  except OSError as e:
    return e


def image_problems(app=None, bootstub=None, version=None) -> list:
  """Everything wrong with the local images; empty means they may be flashed."""
  app, bootstub, version = app or constants.APP_IMAGE, bootstub or constants.BOOTSTUB_IMAGE, version or constants.VERSION_FILE
  problems = []
  for path, check in ((app, app_problems), (bootstub, bootstub_problems)):
    data = _read(path)
    if isinstance(data, Exception):
      problems.append(f'{os.path.basename(path)} unreadable: {data}')
    else:
      problems += check(data)
  try:
    read_version(version)
  except (OSError, UnicodeDecodeError, FirmwareError) as e:
    problems.append(f'firmware version unreadable: {e}')
  return problems
