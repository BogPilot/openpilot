"""comma connect pairing state for the manager.

The UI already keeps PrimeType up to date: its PrimeState asks comma's device API for the pairing state (every 5 s until
paired, every 60 s after) and stores it in the persistent PrimeType param. The manager only reads that param, so there is
no extra polling. PairingDialog makes the pairing QR on the device from the device's own key, so pairing needs neither
athenad nor the uploader.
"""

UNPAIRED = -1  # selfdrive.ui.lib.prime_state.PrimeType.UNPAIRED; UNKNOWN (-2) and an unset param count as not paired


def is_paired(params) -> bool:
  """True once comma's API has reported this device as paired to a comma account (PrimeType > UNPAIRED)."""
  try:
    return int(params.get("PrimeType")) > UNPAIRED
  except (TypeError, ValueError):
    return False
