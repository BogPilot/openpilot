#!/usr/bin/env python3
"""Static check of a built comma 3 installer binary (no device, nothing is run).

Profiles:
  weston  for stock AGNOS 12.8 / AGNOS 13 and older (weston is the compositor, no magic): must link the Wayland
          client libraries and must not link libdrm or libgbm.
  drm     for AGNOS 14 and newer (raylib comma DRM backend, display from AGNOS magic): must link libdrm, may link
          libgbm (allowed, not required), and must not link any Wayland library (libwayland-*).
Both: ELF64 little-endian aarch64, highest GLIBC symbol version <= --max-glibc (default 2.39, the glibc of AGNOS 12.8
and 18.4), and the embedded repository URL and branch fields equal to the expected values.

Exit 0 = PASS, 1 = FAIL, 2 = unreadable or not an ELF file.
"""
from __future__ import annotations

import argparse
import re
import struct
import sys
from pathlib import Path

EM_AARCH64 = 0xB7
SHT_DYNAMIC = 6
SHT_GNU_VERNEED = 0x6FFFFFFE
DT_NEEDED = 1

GIT_URL = "https://github.com/BogPilot/openpilot.git"
BRANCH = "bogpilot-tesla-c3"

PROFILES = {
  "weston": {"need": ("libwayland-client.so", "libwayland-egl.so"), "forbid": ("libdrm.so", "libgbm.so")},
  # libgbm is allowed but not required: a DRM installer may get its buffers without gbm.
  "drm": {"need": ("libdrm.so",), "forbid": ("libwayland-",)},
}


class ElfError(ValueError):
  pass


def _cstr(blob: bytes, off: int) -> str:
  end = blob.find(b"\0", off)
  return blob[off:end if end >= 0 else len(blob)].decode(errors="replace")


def parse_elf(data: bytes) -> dict:
  if len(data) < 64 or data[:4] != b"\x7fELF":
    raise ElfError("not an ELF file")
  if data[4] != 2 or data[5] != 1:
    raise ElfError("not ELF64 little-endian")
  e_type, e_machine = struct.unpack_from("<HH", data, 16)
  e_shoff = struct.unpack_from("<Q", data, 40)[0]
  e_shentsize, e_shnum = struct.unpack_from("<HH", data, 58)
  if e_shoff == 0 or e_shnum == 0 or e_shoff + e_shnum * e_shentsize > len(data):
    raise ElfError("no section headers")
  sections = []
  for i in range(e_shnum):
    sh_name, sh_type, _flags, _addr, sh_offset, sh_size, sh_link, sh_info, _align, _entsize = \
      struct.unpack_from("<IIQQQQIIQQ", data, e_shoff + i * e_shentsize)
    sections.append((sh_type, sh_offset, sh_size, sh_link, sh_info))

  def section_bytes(idx: int) -> bytes:
    _t, off, size, _l, _i = sections[idx]
    return data[off:off + size]

  needed: list[str] = []
  glibc: list[str] = []
  for sh_type, off, size, link, info in sections:
    if sh_type == SHT_DYNAMIC:
      strtab = section_bytes(link)
      for j in range(0, size, 16):
        tag, val = struct.unpack_from("<qQ", data, off + j)
        if tag == 0:
          break
        if tag == DT_NEEDED:
          needed.append(_cstr(strtab, val))
    elif sh_type == SHT_GNU_VERNEED:
      strtab = section_bytes(link)
      pos = off
      for _ in range(info):
        _ver, cnt, _file, aux, nxt = struct.unpack_from("<HHIII", data, pos)
        apos = pos + aux
        for _ in range(cnt):
          _hash, _flags, _other, name, anext = struct.unpack_from("<IHHII", data, apos)
          v = _cstr(strtab, name)
          if v.startswith("GLIBC_"):
            glibc.append(v[6:])
          if anext == 0:
            break
          apos += anext
        if nxt == 0:
          break
        pos += nxt
  return {"type": e_type, "machine": e_machine, "needed": needed, "glibc": glibc}


def _ver(v: str) -> tuple[int, ...]:
  return tuple(int(x) for x in re.findall(r"\d+", v))


def patched_field(data: bytes, value: str) -> bool:
  """The installer keeps each field as '<value>?' followed by padding, so the host can patch it in place."""
  return (value + "?").encode() in data


def check(data: bytes, profile: str, max_glibc: str = "2.39", git_url: str = GIT_URL, branch: str = BRANCH) -> list[str]:
  info = parse_elf(data)
  errors = []
  if info["machine"] != EM_AARCH64:
    errors.append(f"machine 0x{info['machine']:x}, expected aarch64")
  rule = PROFILES[profile]
  for lib in rule["need"]:
    if not any(n.startswith(lib) for n in info["needed"]):
      errors.append(f"{profile}: {lib} not in NEEDED {info['needed']}")
  for lib in rule["forbid"]:
    for n in info["needed"]:
      if n.startswith(lib):
        errors.append(f"{profile}: links {n}, which this profile must not")
  if info["glibc"]:
    top = max(info["glibc"], key=_ver)
    if _ver(top) > _ver(max_glibc):
      errors.append(f"needs GLIBC_{top}, newer than GLIBC_{max_glibc}")
  if not patched_field(data, git_url):
    errors.append(f"repository field '{git_url}?' not found")
  if not patched_field(data, branch):
    errors.append(f"branch field '{branch}?' not found")
  return errors


def main(argv: list[str] | None = None) -> int:
  ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
  ap.add_argument("binary", type=Path)
  ap.add_argument("--profile", choices=sorted(PROFILES), required=True)
  ap.add_argument("--max-glibc", default="2.39")
  ap.add_argument("--git-url", default=GIT_URL)
  ap.add_argument("--branch", default=BRANCH)
  args = ap.parse_args(argv)
  try:
    data = args.binary.read_bytes()
    info = parse_elf(data)
    errors = check(data, args.profile, args.max_glibc, args.git_url, args.branch)
  except (OSError, ElfError, struct.error) as e:
    print(f"ERROR: {args.binary}: {e}", file=sys.stderr)
    return 2
  top = max(info["glibc"], key=_ver) if info["glibc"] else "none"
  print(f"{args.binary}: machine=0x{info['machine']:x} type={info['type']} max GLIBC={top} NEEDED={','.join(info['needed'])}")
  for e in errors:
    print(f"FAIL: {e}")
  print("PASS" if not errors else "FAIL")
  return 0 if not errors else 1


if __name__ == "__main__":
  sys.exit(main())
