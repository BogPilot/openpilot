"""BogPilot: the driver's on-device OK before anything goes to a comma connect account.

A used comma can still be paired to its previous user's comma connect account. Stock openpilot then starts the uploader
(qlogs, qcamera, boot logs) and the athena link for that account on its own, with no prompt. BogPilot holds both until
the driver answers a prompt on the device that names the paired account ("Allow uploads to this account" or "Don't
upload"). The answer is kept with an identity of that account, so a pairing to a different account asks again.

Where the values come from (no new polling):
- PrimeType: the param the UI's PrimeState already keeps from comma's device API (pairing.is_paired).
- The paired account: PrimeState's existing account lookup (same request, same cadence). The UI writes a one-way hash of
  the account (never the email) to a small file in /dev/shm, so it is only trusted after this boot's lookup: a device
  that was re-paired while it was off is held until the UI has seen the new account.
- The answer: a small file in the BogPilot settings folder (/data/params_bogpilot), written only by the UI when the
  driver taps one of the two buttons. The prebuilt params library cannot store new keys (same pattern as
  BogPilotLogUpload).
The manager reads the two small files only while the device is paired, in the loop it already runs.

Registration (getting a dongle ID) stays stock: it sends the device's public key and hardware ids, no drive data, and
pairing needs it.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from openpilot.common.bogpilot_store import read_text, remove_file, write_text
from openpilot.system.manager.pairing import is_paired

CONSENT_KEY = "BogPilotCommaUploadConsent"   # file-backed: "allow <account>" or "deny <account>"
ALLOW = "allow"
DENY = "deny"

# states, for the manager gate and the UI
UNPAIRED = "unpaired"            # not paired: nothing to ask, nothing is sent
WAITING = "waiting"              # paired, but this boot's account lookup has not named the account yet: held
ASK = "ask"                      # paired to an account the driver has not answered for: held, the UI shows the prompt
ALLOWED = "allowed"              # the driver allowed uploads to this account
DECLINED = "declined"            # the driver chose Don't upload for this account: held

_ACCOUNT_SALT = b"bogpilot-comma-account-v1\0"


def account_path() -> Path:
  return Path(os.environ.get("BOGPILOT_COMMA_ACCOUNT_PATH", "/dev/shm/bogpilot_comma_account"))


def account_id(user_id: str | None, email: str | None) -> str | None:
  """One-way identity of a comma connect account: the comma user id when the account lookup gives one, else the email.
  None when the lookup named neither."""
  key = (user_id or "").strip()
  if key:
    raw = b"user:" + key.encode()
  elif (email or "").strip():
    raw = b"email:" + email.strip().lower().encode()
  else:
    return None
  return hashlib.sha256(_ACCOUNT_SALT + raw).hexdigest()[:24]


def current_account() -> str | None:
  """The paired account this boot's account lookup named (written by the UI), or None."""
  try:
    text = account_path().read_text().strip()
  except OSError:
    return None
  return text or None


def note_account(account: str | None) -> None:
  """UI side: record the account the lookup just named (None: unpaired / unknown). Writes only on change."""
  path = account_path()
  if account is None:
    try:
      path.unlink()
    except OSError:
      pass
    return
  if current_account() == account:
    return
  try:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(account)
    os.replace(tmp, path)
  except OSError:
    pass


def read_choice() -> tuple[str, str] | None:
  """(ALLOW or DENY, account) as stored, or None when the driver has never answered (or the file is not readable)."""
  text = read_text(CONSENT_KEY)
  if not text:
    return None
  parts = text.split()
  if len(parts) != 2 or parts[0] not in (ALLOW, DENY) or not parts[1]:
    return None
  return parts[0], parts[1]


def save_choice(allow: bool, account: str) -> bool:
  """UI side: the driver's answer for `account`. Returns False when the write failed."""
  if not account:
    return False
  return write_text(CONSENT_KEY, f"{ALLOW if allow else DENY} {account}")


def forget_choice() -> None:
  remove_file(CONSENT_KEY)


def decide(paired: bool, account: str | None, choice: tuple[str, str] | None) -> str:
  """The consent state from the three inputs (pure, for the manager, the UI and tests)."""
  if not paired:
    return UNPAIRED
  if not account:
    return WAITING
  if choice is None or choice[1] != account:
    return ASK
  return ALLOWED if choice[0] == ALLOW else DECLINED


def state(params) -> str:
  """Manager side: the consent state now. Reads the two small files only while paired."""
  if not is_paired(params):
    return UNPAIRED
  account = current_account()
  return decide(True, account, read_choice() if account else None)


def comma_allowed(params) -> bool:
  """True only when the device is paired and the driver allowed uploads to the account it is paired to now."""
  return state(params) == ALLOWED
