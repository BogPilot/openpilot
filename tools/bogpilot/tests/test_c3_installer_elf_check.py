"""Tests for the comma 3 installer ELF check: synthetic ELF files built here, plus one real committed aarch64 ELF."""
import struct
from pathlib import Path

import pytest

from tools.bogpilot import c3_installer_elf_check as chk

REPO = Path(__file__).resolve().parents[3]
PAD = b" " * 64


def make_elf(needed, glibc, machine=chk.EM_AARCH64, url=chk.GIT_URL, branch=chk.BRANCH):
  """Minimal ELF64 LE with .dynstr, .dynamic, .gnu.version_r and .shstrtab sections."""
  dynstr = b"\0"
  offs = {}
  for s in list(needed) + ["libc.so.6"] + [f"GLIBC_{v}" for v in glibc]:
    offs[s] = len(dynstr)
    dynstr += s.encode() + b"\0"
  dynamic = b"".join(struct.pack("<qQ", chk.DT_NEEDED, offs[n]) for n in needed) + struct.pack("<qQ", 0, 0)
  aux = b""
  for i, v in enumerate(glibc):
    nxt = 16 if i < len(glibc) - 1 else 0
    aux += struct.pack("<IHHII", 0, 0, 2 + i, offs[f"GLIBC_{v}"], nxt)
  verneed = struct.pack("<HHIII", 1, len(glibc), offs["libc.so.6"], 16, 0) + aux
  shstr = b"\0.dynstr\0.dynamic\0.gnu.version_r\0.shstrtab\0"
  payload = (url + "?").encode() + PAD + b"\0" + (branch + "?").encode() + PAD + b"\0"
  body = bytearray(b"\0" * 64)
  def add(blob):
    off = len(body)
    body.extend(blob)
    return off
  o_str, o_dyn, o_ver, o_sh = add(dynstr), add(dynamic), add(verneed), add(shstr)
  add(payload)
  shoff = len(body)
  shdrs = [struct.pack("<IIQQQQIIQQ", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)]
  shdrs.append(struct.pack("<IIQQQQIIQQ", 1, 3, 0, 0, o_str, len(dynstr), 0, 0, 1, 0))
  shdrs.append(struct.pack("<IIQQQQIIQQ", 9, chk.SHT_DYNAMIC, 0, 0, o_dyn, len(dynamic), 1, 0, 8, 16))
  shdrs.append(struct.pack("<IIQQQQIIQQ", 18, chk.SHT_GNU_VERNEED, 0, 0, o_ver, len(verneed), 1, 1 if glibc else 0, 4, 0))
  shdrs.append(struct.pack("<IIQQQQIIQQ", 33, 3, 0, 0, o_sh, len(shstr), 0, 0, 1, 0))
  for h in shdrs:
    body.extend(h)
  hdr = bytearray(b"\x7fELF" + bytes([2, 1, 1]) + b"\0" * 9)
  hdr += struct.pack("<HHIQQQIHHHHHH", 3, machine, 1, 0, 0, shoff, 0, 64, 56, 0, 64, len(shdrs), 4)
  body[:64] = hdr
  return bytes(body)


WESTON_LIBS = ["libzmq.so.5", "libGLESv2_adreno.so", "libwayland-client.so.0", "libwayland-egl.so.1", "libEGL_adreno.so"]
DRM_LIBS = ["libGLESv2_adreno.so", "libEGL_adreno.so", "libgbm.so", "libdrm.so.2"]


def test_parser_reads_needed_and_glibc():
  info = chk.parse_elf(make_elf(WESTON_LIBS, ["2.17", "2.29"]))
  assert info["needed"] == WESTON_LIBS and info["glibc"] == ["2.17", "2.29"] and info["machine"] == chk.EM_AARCH64


def test_good_weston_and_drm_builds_pass():
  assert chk.check(make_elf(WESTON_LIBS, ["2.17", "2.29"]), "weston") == []
  assert chk.check(make_elf(DRM_LIBS, ["2.17", "2.38"]), "drm") == []


def test_weston_profile_rejects_drm_build_and_the_reverse():
  errs = chk.check(make_elf(DRM_LIBS, ["2.38"]), "weston")
  assert any("libwayland-client" in e for e in errs) and any("links libdrm" in e for e in errs)
  errs = chk.check(make_elf(WESTON_LIBS, ["2.29"]), "drm")
  assert any("links libwayland-client" in e for e in errs)


def test_glibc_limit():
  assert any("GLIBC_2.40" in e for e in chk.check(make_elf(WESTON_LIBS, ["2.17", "2.40"]), "weston"))
  assert chk.check(make_elf(WESTON_LIBS, ["2.39"]), "weston") == []
  assert any("GLIBC_2.38" in e for e in chk.check(make_elf(DRM_LIBS, ["2.38"]), "drm", max_glibc="2.35"))


def test_wrong_machine_url_or_branch_fails():
  assert any("machine" in e for e in chk.check(make_elf(WESTON_LIBS, ["2.29"], machine=0x3E), "weston"))
  assert any("repository" in e for e in chk.check(make_elf(WESTON_LIBS, ["2.29"], url="https://github.com/x/openpilot.git"), "weston"))
  assert any("branch" in e for e in chk.check(make_elf(WESTON_LIBS, ["2.29"], branch="bogpilot-tesla-fix"), "weston"))


def test_cli_exit_codes(tmp_path):
  good = tmp_path / "good"
  good.write_bytes(make_elf(WESTON_LIBS, ["2.29"]))
  bad = tmp_path / "bad"
  bad.write_bytes(make_elf(DRM_LIBS, ["2.38"]))
  junk = tmp_path / "junk"
  junk.write_bytes(b"No custom software found")
  assert chk.main([str(good), "--profile", "weston"]) == 0
  assert chk.main([str(bad), "--profile", "weston"]) == 1
  assert chk.main([str(junk), "--profile", "weston"]) == 2
  assert chk.main([str(tmp_path / "missing"), "--profile", "drm"]) == 2


def test_real_aarch64_wayland_client():
  """The committed stock comma 3 updater is a Wayland client built for AGNOS 12.8: parse it for real."""
  p = REPO / "openpilot/common/hardware/comma/updater_weston"
  if not p.exists():
    pytest.skip("updater_weston not present")
  info = chk.parse_elf(p.read_bytes())
  assert info["machine"] == chk.EM_AARCH64
  assert "libwayland-client.so.0" in info["needed"]
  assert not any(n.startswith(("libdrm.so", "libgbm.so")) for n in info["needed"])
  assert max(info["glibc"], key=chk._ver) == "2.17"


DRM_ONLY = ["libGLESv2_adreno.so", "libEGL_adreno.so", "libdrm.so.2"]


def test_drm_profile_needs_libdrm_and_allows_libgbm():
  assert chk.check(make_elf(DRM_ONLY, ["2.38"]), "drm") == []            # libdrm only
  assert chk.check(make_elf(DRM_LIBS, ["2.38"]), "drm") == []            # libdrm and libgbm
  errs = chk.check(make_elf(["libGLESv2_adreno.so", "libEGL_adreno.so", "libgbm.so"], ["2.38"]), "drm")
  assert len(errs) == 1 and "libdrm.so not in NEEDED" in errs[0]        # no libdrm
  assert not any("libgbm" in e for e in chk.check(make_elf(DRM_ONLY, ["2.38"]), "drm"))


def test_drm_profile_fails_on_any_wayland_library():
  for lib in ("libwayland-client.so.0", "libwayland-egl.so.1", "libwayland-cursor.so.0", "libwayland-server.so.0"):
    errs = chk.check(make_elf(DRM_ONLY + [lib], ["2.38"]), "drm")
    assert errs == [f"drm: links {lib}, which this profile must not"], (lib, errs)


def test_weston_profile_unchanged():
  assert chk.PROFILES["weston"] == {"need": ("libwayland-client.so", "libwayland-egl.so"),
                                    "forbid": ("libdrm.so", "libgbm.so")}
  errs = chk.check(make_elf(WESTON_LIBS + ["libgbm.so"], ["2.29"]), "weston")
  assert errs == ["weston: links libgbm.so, which this profile must not"]
