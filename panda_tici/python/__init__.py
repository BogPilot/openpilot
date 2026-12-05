"""Python host side of the comma 3 internal panda (STM32F413 "dos", hw type 6), built from panda_tici.

Based on comma's release-tici panda python package (MIT, see panda_tici/LICENSE); F4 and hw type 6 only.
"""
from . import constants  # noqa: F401
from .dfu import PandaDFU  # noqa: F401
from .firmware import FirmwareError, image_problems  # noqa: F401
from .panda import Panda, PandaFirmwareMismatch, PandaRefused  # noqa: F401


def flasher_problems() -> list:
  """Self check pandad runs before it may flash or recover: empty means the local images are flashable."""
  return image_problems()
