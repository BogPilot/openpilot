"""Mock USB devices for the panda_tici python package. Nothing here touches real hardware."""
import os
import struct
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
  sys.path.insert(0, str(REPO))

from panda_tici.python import constants, dfu as dfu_mod, panda as panda_mod  # noqa: E402

VERSION = 'DEV-' + 'a' * 40 + '-c-0123abcd-DEBUG'
WRITE_REQUESTS = (constants.REQ_UNLOCK_FLASH, constants.REQ_ERASE_SECTOR)


class FakePanda:
  """App or bootstub: answers vendor reads, records every write."""
  def __init__(self, hw_type=6, bootstub=False, versions=(16, 4, 5), signature=b'S' * 128, version=VERSION,
               health=None, hw_reply=None):
    self.hw_reply = bytes([hw_type]) if hw_reply is None else hw_reply
    self.bootstub = bootstub
    self.versions = bytes(versions)
    self.signature = signature
    self.version = version.encode()
    self.health = health if health is not None else bytes(range(constants.HEALTH_SIZE))
    self.control_writes = []
    self.bulk_writes = []
    self.closed = False

  @property
  def pid(self):
    return constants.USB_PID_BOOTSTUB if self.bootstub else constants.USB_PID_APP

  def control_read(self, request_type, request, value, index, length, timeout=0):
    assert request_type == constants.REQUEST_IN
    if request == constants.REQ_HW_TYPE:
      return self.hw_reply
    if request == constants.REQ_PACKET_VERSIONS:
      return self.versions
    if request == constants.REQ_SIGNATURE_1:
      return self.signature[:64]
    if request == constants.REQ_SIGNATURE_2:
      return self.signature[64:]
    if request == constants.REQ_VERSION:
      return self.version
    if request == constants.REQ_HEALTH:
      return self.health
    if request == constants.REQ_FLASHER_ECHO:
      return b'\xff\x00\xb0\x00' + constants.FLASHER_MAGIC + b'\x00' * 4 if self.bootstub else b''
    raise AssertionError(f'unexpected read {request:#x}')

  def control_write(self, request_type, request, value, index, data=b'', timeout=0, expect_disconnect=False):
    self.control_writes.append((request, value))

  def bulk_write(self, endpoint, data, timeout=0):
    self.bulk_writes.append((endpoint, bytes(data)))
    return len(data)

  def close(self):
    self.closed = True

  def flash_writes(self):
    return [w for w in self.control_writes if w[0] in WRITE_REQUESTS] + self.bulk_writes


@contextmanager
def connected(*fakes):
  """usb_connect returns the given fakes in order (one per connect)."""
  seq = list(fakes)

  def usb_connect(serial, claim=True):
    f = seq.pop(0)
    return f, 'SERIAL0', f.pid
  with mock.patch.object(panda_mod, 'usb_connect', side_effect=usb_connect), mock.patch.object(panda_mod.time, 'sleep'):
    yield


class FakeST:
  """ST ROM DFU handle: records every erase/program/jump."""
  def __init__(self, layout=constants.DFU_FLASH_LAYOUT):
    self.layout = layout
    self.calls = []

  def is_f413(self):
    return self.layout == constants.DFU_FLASH_LAYOUT

  def clear_status(self):
    self.calls.append(('clear_status',))

  def erase_sector(self, i):
    self.calls.append(('erase', i))

  def program(self, address, dat):
    self.calls.append(('program', address, len(dat)))

  def jump(self, address):
    self.calls.append(('jump', address))

  def close(self):
    pass


@contextmanager
def dfu_device(st, devices=('DFU0',)):
  with mock.patch.object(dfu_mod, 'dfu_connect', return_value=(st, 'DFU0')), \
       mock.patch.object(dfu_mod, 'dfu_list', return_value=list(devices)):
    yield dfu_mod.PandaDFU(None)


@contextmanager
def local_images(app_len=40000, bootstub_len=12000, signature=b'S' * 128, version=VERSION):
  with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as d:
    paths = {}
    for name, data in (('panda.bin.signed', b'\x00' * app_len + signature if app_len else None),
                       ('bootstub.panda.bin', b'\x01' * bootstub_len if bootstub_len else None),
                       ('version', version.encode() if version else None)):
      p = os.path.join(d, name)
      if data is not None:
        Path(p).write_bytes(data)
      paths[name] = p
    with mock.patch.object(constants, 'APP_IMAGE', paths['panda.bin.signed']), \
         mock.patch.object(constants, 'BOOTSTUB_IMAGE', paths['bootstub.panda.bin']), \
         mock.patch.object(constants, 'VERSION_FILE', paths['version']):
      yield paths
