"""BogPilot log upload: the ONLY module of this feature that talks to the network.

One allowed host: https://realdata.bogpilot.app (verified TLS, no redirects). Tests may point it at a loopback
server only (127.0.0.1 / localhost / ::1); any other override is refused. The device token is sent only in the
Authorization header and is never logged, printed or put in an exception message.
"""
from __future__ import annotations

import hashlib
import os
from urllib.parse import urlsplit

import requests

ALLOWED_HOST = "realdata.bogpilot.app"
BASE_URL = f"https://{ALLOWED_HOST}/v1"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
TIMEOUT = (10, 60)
USER_AGENT = "bogpilot-log-upload/1"


class UploadError(Exception):
  """status: HTTP status (0 = network). retry: worth retrying later."""
  def __init__(self, msg: str, status: int = 0, retry: bool = True):
    super().__init__(msg)
    self.status = status
    self.retry = retry


def base_url() -> str:
  test = os.environ.get("BOGPILOT_UPLOAD_TEST_URL")
  if not test:
    return BASE_URL
  u = urlsplit(test)
  if u.scheme not in ("http", "https") or u.hostname not in LOOPBACK:
    raise UploadError("test URL must be loopback", retry=False)
  return test.rstrip("/")


def _check_url(url: str) -> None:
  u = urlsplit(url)
  if u.hostname == ALLOWED_HOST and u.scheme == "https":
    return
  if u.hostname in LOOPBACK and os.environ.get("BOGPILOT_UPLOAD_TEST_URL"):
    return
  raise UploadError("host not allowed", retry=False)


class Client:
  def __init__(self, token: str | None = None, session=None):
    self._token = token
    self._s = session or requests.Session()
    self._s.trust_env = False   # ignore proxy env vars: the only peer is the allowed host

  def _call(self, method: str, path: str, *, json_body=None, data=None, headers=None, auth=True) -> dict:
    url = base_url() + path
    _check_url(url)
    h = {"User-Agent": USER_AGENT}
    if headers:
      h.update(headers)
    if auth:
      if not self._token:
        raise UploadError("not linked", 401, retry=False)
      h["Authorization"] = "Bearer " + self._token
    try:
      r = self._s.request(method, url, json=json_body, data=data, headers=h, timeout=TIMEOUT, allow_redirects=False,
                          verify=True)
    except requests.RequestException as e:
      raise UploadError(f"network: {type(e).__name__}") from None
    try:
      doc = r.json()
    except ValueError:
      doc = {}
    if r.status_code >= 300 or not isinstance(doc, dict) or not doc.get("ok", False):
      msg = doc.get("error") if isinstance(doc, dict) and isinstance(doc.get("error"), str) else f"HTTP {r.status_code}"
      retry = r.status_code in (0, 408, 425, 429) or r.status_code >= 500
      raise UploadError(msg[:200], r.status_code, retry=retry)
    return doc

  # ---- enrollment
  def enroll(self, invite_code: str, build: str, car_profile: str) -> dict:
    return self._call("POST", "/enroll", json_body={"invite_code": invite_code, "build": build[:40],
                                                     "car_profile": car_profile[:16]}, auth=False)

  def unenroll(self) -> dict:
    return self._call("POST", "/unenroll", json_body={})

  def quota(self) -> dict:
    return self._call("GET", "/quota")

  def list_uploads(self) -> dict:
    """This device's completed rlog uploads as {ok, uploads: [{route_key, segment}]}. Older servers answer 404/405."""
    return self._call("GET", "/uploads")

  # ---- uploads
  def init_upload(self, kind: str, size: int, sha256: str, chunk_size: int, meta: dict) -> dict:
    return self._call("POST", "/uploads", json_body={"kind": kind, "size": size, "sha256": sha256,
                                                      "chunk_size": chunk_size, "meta": meta})

  def put_chunk(self, upload_id: str, n: int, data: bytes) -> dict:
    return self._call("POST", f"/uploads/{upload_id}/chunks/{n}", data=data,
                      headers={"Content-Type": "application/octet-stream",
                               "X-Chunk-SHA256": hashlib.sha256(data).hexdigest()})

  def complete(self, upload_id: str) -> dict:
    return self._call("POST", f"/uploads/{upload_id}/complete", json_body={})

  def cancel(self, upload_id: str) -> dict:
    return self._call("POST", f"/uploads/{upload_id}/cancel", json_body={})
