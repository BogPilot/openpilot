"""Shared fixtures and host-compatibility helpers for BogPilot invariant tests."""
from __future__ import annotations

import sys
import types


def _ensure_host_stubs() -> None:
  """Allow pure-Python invariant tests to run on macOS host Python (for pre-push
  gates) where aarch64 AGNOS msgq/params native binaries cannot be imported."""
  if "msgq.ipc_pyx" not in sys.modules:
    try:
      import msgq.ipc_pyx  # noqa: F401
    except Exception:
      fake = types.ModuleType("msgq.ipc_pyx")

      class _Dummy:
        def __init__(self, *a, **k):
          pass

        def __getattr__(self, _name):
          return _Dummy()

        def __call__(self, *a, **k):
          return _Dummy()

      for name in ("Context", "Poller", "SubSocket", "PubSocket", "SocketEventHandle",
                   "MultiplePublishersError", "IpcError"):
        setattr(fake, name, _Dummy)
      fake.toggle_fake_events = lambda *a, **k: None
      fake.__getattr__ = lambda _n: _Dummy
      sys.modules["msgq.ipc_pyx"] = fake

  try:
    import openpilot.common.params  # noqa: F401
  except Exception:
    p = types.ModuleType("openpilot.common.params")

    class Params:
      def __init__(self, *a, **k):
        self._d: dict[str, str] = {}

      def get(self, k: str, return_default: bool = False):
        return self._d.get(k)

      def get_bool(self, k: str) -> bool:
        return self._d.get(k) in ("1", "true", "True", True, 1)

      def put(self, k: str, v) -> None:
        self._d[k] = str(v)

      def put_bool(self, k: str, v: bool) -> None:
        self._d[k] = "1" if v else "0"

      def put_nonblocking(self, k: str, v) -> None:
        self._d[k] = str(v)

      def remove(self, k: str) -> None:
        self._d.pop(k, None)

    p.Params = Params
    p.UnknownKeyName = KeyError
    sys.modules["openpilot.common.params"] = p

  try:
    import openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.c_generated_code.acados_ocp_solver_pyx  # noqa: F401
  except Exception:
    ac = types.ModuleType("openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.c_generated_code.acados_ocp_solver_pyx")

    class AcadosOcpSolverCython:
      def __init__(self, *a, **k):
        pass

    ac.AcadosOcpSolverCython = AcadosOcpSolverCython
    sys.modules["openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.c_generated_code.acados_ocp_solver_pyx"] = ac


_ensure_host_stubs()


class FakeParamsStore:
  """Minimal in-memory Param store compatible with BogPilot phase3 / UI helpers."""

  def __init__(self, initial: dict[str, str] | None = None):
    self._d: dict[str, str] = dict(initial or {})

  def get(self, key: str, return_default: bool = False):
    return self._d.get(key)

  def get_bool(self, key: str, default: bool = False) -> bool:
    v = self._d.get(key)
    if v is None:
      return default
    return v in ("1", "true", "True", True, 1)

  def tuning_level(self) -> int:
    return 3

  def honoured(self, _key: str, _level: int) -> bool:
    return True

  def raw(self, key: str):
    return self._d.get(key)

  def get_float(self, key: str) -> float:
    v = self._d.get(key)
    if v is None or v == "":
      return 0.0
    try:
      return float(v)
    except (TypeError, ValueError):
      return 0.0

  def put(self, key: str, value) -> None:
    self._d[key] = str(value)

  def put_bool(self, key: str, value: bool) -> None:
    self._d[key] = "1" if value else "0"

  def remove(self, key: str) -> None:
    self._d.pop(key, None)

  def invalidate(self, _key: str | None = None) -> None:
    """LaneChangeSettingsReader drops its store cache before each refresh."""
    return None

  def toggle_int(self, key: str, default: int = 0) -> int:
    v = self._d.get(key)
    if v is None or v == "":
      return default
    try:
      return int(float(v))
    except (TypeError, ValueError):
      return default
