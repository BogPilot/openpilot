"""Test branch only (bp-dual-test): the launcher retires the one recorded AGNOS swap attempt once the target AGNOS
has booted, and leaves it in place after a fallback. Whole launcher in the host sandbox, nothing touches a device."""
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("c3_launch_sandbox", HERE / "c3_launch_sandbox.py")
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)

MARKER = "/data/log/agnos_c3_test_swap_attempted"


def _box(tmp_path, version, model=b"comma tici\x00", marker=True):
  box, calls, model_path = sb.make_box(tmp_path, model)
  (tmp_path / "AGNOS").write_text("")
  (tmp_path / "VERSION").write_text(version)
  log = tmp_path / "log"
  log.mkdir()
  m = log / "agnos_c3_test_swap_attempted"
  if marker:
    m.write_text("2026-12-16T00:00:00+00:00\n")
  subs = [("/AGNOS", str(tmp_path / "AGNOS")), ("/VERSION", str(tmp_path / "VERSION")), (MARKER, str(m))]
  sb.make_launch_files(box, model_path, log, tmp_path / "staging", extra_subs=subs)
  return box, calls, m


def _lines(calls):
  return calls.read_text().splitlines() if calls.exists() else []


def test_target_agnos_booted_retires_the_marker(tmp_path):
  for model in (b"comma tici\x00", b"comma tizi\x00"):
    d = tmp_path / model.decode().strip("\x00").replace(" ", "_")
    d.mkdir()
    box, calls, m = _box(d, "18.4", model)
    rc, out, err = sb.run_launcher(box, timeout=20)
    assert "manager_started" in _lines(calls), (model, err)
    assert not m.exists()
    kept = list(m.parent.glob("agnos_c3_test_swap_attempted.booted-*"))
    assert len(kept) == 1 and kept[0].read_text().startswith("2026-12-16"), kept


def test_after_a_fallback_the_marker_stays_and_the_manager_never_starts(tmp_path):
  box, calls, m = _box(tmp_path, "12.6")
  rc, out, err = sb.run_launcher(box, timeout=4)
  assert rc is None  # holds instead of starting openpilot on the wrong AGNOS
  assert m.exists() and not list(m.parent.glob("*.booted-*"))
  assert "manager_started" not in _lines(calls)


def test_no_marker_boots_normally(tmp_path):
  box, calls, m = _box(tmp_path, "18.4", marker=False)
  rc, out, err = sb.run_launcher(box, timeout=20)
  assert "manager_started" in _lines(calls)
  assert not list(m.parent.glob("*.booted-*"))


def test_unsupported_model_never_touches_the_marker(tmp_path):
  box, calls, m = _box(tmp_path, "18.4", model=b"comma mici\x00")
  rc, out, err = sb.run_launcher(box, timeout=10)
  assert rc == 1 and m.exists()
