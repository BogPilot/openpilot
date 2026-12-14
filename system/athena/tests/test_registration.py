from openpilot.common.params import Params
from openpilot.system.athena import registration
from openpilot.system.athena.registration import register, is_registered_device, UNREGISTERED_DONGLE_ID


class TestRegistration:
  """BogPilot: registration is offline only. It must never touch the network."""

  def setup_method(self):
    self.params = Params()
    self.params.clear_all()

  def test_no_network_module(self):
    # the module must not import the comma API client or the spinner at all
    assert not hasattr(registration, "api_get")
    assert not hasattr(registration, "Spinner")

  def test_always_unregistered(self):
    assert register() == UNREGISTERED_DONGLE_ID
    assert self.params.get("DongleId", encoding='utf-8') == UNREGISTERED_DONGLE_ID
    assert not is_registered_device()

  def test_existing_dongle_id_is_replaced(self):
    # a dongle id left by another branch is replaced, so athenad and the uploader can never start
    self.params.put("DongleId", "DONGLE_ID_123")
    assert register(show_spinner=True, register_konik=True) == UNREGISTERED_DONGLE_ID
    assert self.params.get("DongleId", encoding='utf-8') == UNREGISTERED_DONGLE_ID

  def test_no_spinner_or_modem_wait(self, mocker):
    imei = mocker.patch("openpilot.system.athena.registration.HARDWARE.get_imei", autospec=True)
    register(show_spinner=True)
    assert imei.call_count == 0
