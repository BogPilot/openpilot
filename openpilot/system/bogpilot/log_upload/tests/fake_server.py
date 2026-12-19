"""Test-only loopback stand-in for the realdata.bogpilot.app API (same routes and replies as server/api.php).
Never used on a device. Failure injection: fail_chunk_once (drop the connection on that chunk once), status_override."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import socketserver
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class QuickServer(ThreadingHTTPServer):
  """No reverse DNS lookup on bind (HTTPServer.server_bind calls getfqdn, which can stall for seconds)."""
  def server_bind(self):
    socketserver.TCPServer.server_bind(self)
    self.server_name, self.server_port = self.server_address[:2]


class State:
  def __init__(self):
    self.invites = {"ABCD2345": True}
    self.tokens: dict[str, str] = {}          # sha256(token) -> device_id
    self.uploads: dict[str, dict] = {}
    self.done: dict[str, bytes] = {}
    self.requests: list[tuple[str, str]] = []
    self.chunk_posts = 0
    self.fail_chunk_once: int | None = None
    self.status_override: int | None = None
    self.done_meta: dict[str, tuple[str, dict]] = {}   # upload_id -> (device_id, meta) of completed uploads
    self.list_status: int | None = None                 # force GET /v1/uploads to answer this status (e.g. 405: old server)
    self.list_calls = 0
    self.completes = 0                                 # successful complete calls (re-completing the same upload counts)
    self.lock = threading.Lock()


def make_handler(st: State):
  class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
      pass

    def _reply(self, code: int, doc: dict):
      body = json.dumps(doc).encode()
      self.send_response(code)
      self.send_header("Content-Type", "application/json")
      self.send_header("Content-Length", str(len(body)))
      self.end_headers()
      self.wfile.write(body)

    def _device(self):
      a = self.headers.get("Authorization", "")
      if not a.startswith("Bearer "):
        return None
      return st.tokens.get(hashlib.sha256(a[7:].encode()).hexdigest())

    def _body(self) -> bytes:
      n = int(self.headers.get("Content-Length") or 0)
      return self.rfile.read(n) if n else b""

    def do_GET(self):
      st.requests.append(("GET", self.path))
      if self.path == "/v1/quota" and self._device():
        return self._reply(200, {"ok": True, "bytes_left_today": 1, "bytes_left_total": 1})
      if self.path == "/v1/uploads":
        st.list_calls += 1
        if st.list_status:
          return self._reply(st.list_status, {"ok": False, "error": "method not allowed"})
        dev = self._device()
        if dev is None:
          return self._reply(401, {"ok": False, "error": "unauthorized"})
        ups = [{"route_key": m.get("route_key"), "segment": m.get("segment")}
               for d, m in st.done_meta.values() if d == dev and "route_key" in m]
        return self._reply(200, {"ok": True, "uploads": ups})
      return self._reply(404, {"ok": False, "error": "not found"})

    def do_POST(self):
      st.requests.append(("POST", self.path))
      body = self._body()
      if st.status_override:
        return self._reply(st.status_override, {"ok": False, "error": "injected"})
      p = self.path
      if p == "/v1/enroll":
        doc = json.loads(body or b"{}")
        code = doc.get("invite_code")
        with st.lock:
          if not st.invites.get(code):
            return self._reply(403, {"ok": False, "error": "invite not valid"})
          st.invites[code] = False
          tok = secrets.token_urlsafe(32)
          dev = "d" + secrets.token_hex(8)
          st.tokens[hashlib.sha256(tok.encode()).hexdigest()] = dev
        return self._reply(200, {"ok": True, "token": tok, "device_id": dev, "label": "tester-1"})
      dev = self._device()
      if dev is None:
        return self._reply(401, {"ok": False, "error": "unauthorized"})
      if p == "/v1/unenroll":
        st.tokens = {k: v for k, v in st.tokens.items() if v != dev}
        return self._reply(200, {"ok": True})
      if p == "/v1/uploads":
        doc = json.loads(body or b"{}")
        key = (dev, doc["sha256"])
        for uid, u in st.uploads.items():
          if u["key"] == key:
            return self._reply(200, {"ok": True, "upload_id": uid, "chunk_size": u["chunk"], "received": sorted(u["chunks"])})
        uid = secrets.token_hex(12)
        st.uploads[uid] = {"key": key, "size": doc["size"], "chunk": doc["chunk_size"], "chunks": {}, "meta": doc["meta"],
                           "kind": doc["kind"]}
        return self._reply(200, {"ok": True, "upload_id": uid, "chunk_size": doc["chunk_size"], "received": []})
      m = re.fullmatch(r"/v1/uploads/([0-9a-f]+)/chunks/(\d+)", p)
      if m:
        u = st.uploads.get(m.group(1))
        if not u or u["key"][0] != dev:
          return self._reply(404, {"ok": False, "error": "no upload"})
        n = int(m.group(2))
        st.chunk_posts += 1
        if st.fail_chunk_once == n:
          st.fail_chunk_once = None
          self.connection.close()
          return
        if hashlib.sha256(body).hexdigest() != self.headers.get("X-Chunk-SHA256"):
          return self._reply(409, {"ok": False, "error": "chunk hash"})
        u["chunks"][n] = body
        return self._reply(200, {"ok": True})
      m = re.fullmatch(r"/v1/uploads/([0-9a-f]+)/(complete|cancel)", p)
      if m:
        u = st.uploads.get(m.group(1))
        if not u or u["key"][0] != dev:
          return self._reply(404, {"ok": False, "error": "no upload"})
        if m.group(2) == "cancel":
          st.uploads.pop(m.group(1))
          return self._reply(200, {"ok": True})
        data = b"".join(u["chunks"][i] for i in sorted(u["chunks"]))
        if len(data) != u["size"] or hashlib.sha256(data).hexdigest() != u["key"][1]:
          return self._reply(409, {"ok": False, "error": "incomplete"})
        st.done[m.group(1)] = data
        st.completes += 1
        if u["kind"] == "rlog":
          st.done_meta[m.group(1)] = (dev, dict(u["meta"]))
        return self._reply(200, {"ok": True, "status": "received"})
      return self._reply(404, {"ok": False, "error": "not found"})
  return H


def start(port: int = 0):
  st = State()
  srv = QuickServer(("127.0.0.1", port), make_handler(st))
  th = threading.Thread(target=srv.serve_forever, daemon=True)
  th.start()
  return srv, st


if __name__ == "__main__":
  import sys, time
  srv, st = start(int(sys.argv[1]) if len(sys.argv) > 1 else 18080)
  print("FAKE_SERVER", srv.server_address, flush=True)
  out = sys.argv[2] if len(sys.argv) > 2 else None
  while True:
    time.sleep(1)
    if out:
      with open(out + ".tmp", "w") as f:
        json.dump({"done": {k: len(v) for k, v in st.done.items()}, "chunk_posts": st.chunk_posts,
                   "requests": len(st.requests)}, f)
      __import__("os").replace(out + ".tmp", out)
