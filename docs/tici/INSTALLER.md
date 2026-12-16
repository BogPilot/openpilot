# Installing bogpilot-tesla-c3 on a comma 3

This branch is for the comma 3 only. It is in development: install it only as a beta tester who can return the
device to stock (see the beta tester guide, `docs/tici/BETA_TESTING.md`).

## Which installer a comma 3 needs
A comma 3 usually starts from stock openpilot 0.10.0 on AGNOS 12.8 (earlier AGNOS versions are also weston). On AGNOS 12.8 the display belongs to weston, and there
is no `magic` display broker, so an installer built for AGNOS 14 and newer (raylib comma DRM backend, display from
`magic`) cannot draw there. The setup screen downloads the installer and only checks that it is an ELF file.

| AGNOS on the device | Display | Installer variant | Built as |
|---|---|---|---|
| 13 and older (stock comma 3: 12.8) | weston (Wayland) | `weston` | `installer_bogpilot_c3_weston` (only when `C3_WESTON_RAYLIB_DIR` is set) |
| 14 and newer (this branch after its AGNOS update: 18.4) | `magic` + DRM | `drm` | `installer_bogpilot_c3` |

The `drm` variant is built from `openpilot/selfdrive/ui/installer/installer.cc`. The `weston` variant is built from
`openpilot/selfdrive/ui/installer/installer_c3_weston.cc`: the openpilot v0.10.0 installer screen (release-tici, MIT,
credit comma.ai) with its single embedded font and only the raylib calls that installer made, so it links against the
Wayland raylib of that era, plus the same BogPilot logic from `installer_logic.h` (network-time wait, shallow
single-branch clone or factory-cache fetch of only our branch, stall detection and retries, error screen and
`/data/bogpilot_installer.log`, boot background). It logs `variant=weston-0.10`. Both clone
`https://github.com/BogPilot/openpilot.git` at `bogpilot-tesla-c3`, and refuse every device but the comma 3 before
downloading anything. Host tests: `tools/bogpilot/tests/test_c3_installer_weston.py` (compiled with `-DINSTALLER_TEST`,
fake git). Check a build with:

```
python3 tools/bogpilot/c3_installer_elf_check.py --profile weston installer_bogpilot_c3_weston
python3 tools/bogpilot/c3_installer_elf_check.py --profile drm installer_bogpilot_c3
```

The `weston` variant needs a Wayland-platform raylib built for the AGNOS 12.8 userspace (the stock comma 3 installer
linked `raylib`, `GLESv2`, `wayland-client`, `wayland-egl` and `EGL`). The release-tici tree ships one
(`third_party/raylib/include` and `third_party/raylib/larch64/libraylib.a`); `C3_WESTON_RAYLIB_DIR` must point at a
directory with `include/raylib.h` and `lib/libraylib.a`. The build runs inside an AGNOS 12.8 userspace container.

Built once from commit db34973 inside an AGNOS 12.8 container (glibc 2.39, g++ 13.3, ld 2.42, aarch64), with the
release-tici raylib header and `libraylib.a` (sha256 `309055ea...c60d` and `9c312523...b481`). The `ld -r -b binary`
resources, one `g++ -std=c++17 -O2 -Wall -Werror -DBRANCH='"bogpilot-tesla-c3"'` compile and one link
(`-Wl,-strip-debug -Wl,--build-id=none ... -lraylib -lGLESv2 -lwayland-client -lwayland-egl -lEGL -lm -lpthread -ldl`)
follow the SConscript target step by step, without scons. Two builds are byte-identical:
`installer_bogpilot_c3_weston` is 1188184 bytes, sha256 `fba4a01fe1fcbc250f813f37e7f86bc5b6932d6c5d7306da797e21b7418b8cbf`.
It passes `c3_installer_elf_check.py --profile weston` (aarch64 PIE, highest glibc symbol 2.38, needs only the libraries the
12.8 image provides), and `ldd -r` in that image finds nothing missing. Installer binaries are not committed
(`openpilot/selfdrive/ui/.gitignore` ignores `installer/installers/*`); the binary is not installed or booted anywhere.

## Install routes
- Fallback, works without any change on our side: on the setup screen choose Custom Software and type
  `BogPilot/bogpilot-tesla-c3`. Setup expands it to `https://installer.comma.ai/BogPilot/bogpilot-tesla-c3`; comma's host
  returns its own Wayland-era installer for AGNOS 13 and older, with our repository and branch patched in. It has no
  device refusal, no retries and no install log; the branch's own start-up guard still refuses other devices.
- Primary, not live yet: `https://installer.bogpilot.app/bogpilot-tesla-c3`. Today that path returns 404.

## What the installer.bogpilot.app host change needs (not done)
1. A new path `/bogpilot-tesla-c3` only. The existing paths stay as they are.
2. Choose the file by the `User-Agent: AGNOSSetup-<version>` header that setup sends:
   - version 13 or older (including 12.8): serve the `weston` variant;
   - version 14 or newer (including 18.4): serve the `drm` variant;
   - no `AGNOSSetup-` user agent (a browser): serve no installer (a short text page is enough).
   The response must vary by user agent (`Vary: User-Agent`) so caches do not mix the two.
3. Refuse other devices when setup says what it is: newer setup sends `X-openpilot-device-type`; if it is present and
   is not `tici`, answer HTTP 409 with a one-line message (setup shows the 409 body to the user). Stock comma 3 setup
   (0.10.0 on AGNOS 12.8) does not send this header, so a missing header must not be refused; the installer's own
   check covers that case.
4. Publish the sha256 of both served files next to the release, and run the ELF check on the exact served bytes.
5. Verify after the change, from any computer (no device): fetch the path with user agents `AGNOSSetup-12.8`, `-13`,
   `-14` and `-18.4`, each with device type `tici`, `tizi`, `mici` and none. Expected: 12.8 and 13 get the `weston`
   file, 14 and 18.4 get the `drm` file, `tizi` and `mici` get 409, none gets the file for its version, a browser
   gets no ELF.

Nothing in this branch changes the host.
