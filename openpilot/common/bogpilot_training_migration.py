"""Training guide after the openpilot 1.0 upgrade: 1.0 renamed the training version ("0.2.0" -> "2"), which on its own
would show the training guide again (and hold back the onroad start check in hardwared) on every device that already
finished it. A device that finished BogPilot's pre-1.0 training ("0.2.0") is carried over to the current version, once;
any other value (never trained, an older or unknown version) is left alone, so those devices still see the guide."""
from openpilot.common.version import training_version

KEY = "CompletedTrainingVersion"
PRE_1_0_TRAINING_VERSIONS = ("0.2.0",)


def carry_training_over(params) -> str:
  """Returns "carried" (pre-1.0 training rewritten to the current version) or "unchanged". Raises on write errors."""
  raw = params.get(KEY)
  if isinstance(raw, bytes):
    raw = raw.decode(errors="ignore")
  if raw is None or str(raw) not in PRE_1_0_TRAINING_VERSIONS or str(raw) == training_version:
    return "unchanged"
  params.put(KEY, training_version, block=True)
  return "carried"
