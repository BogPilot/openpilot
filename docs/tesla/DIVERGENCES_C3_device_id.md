# comma 3 (tici): positive device identification — divergences

References: comma openpilot release-tici `551d0884` (MIT), `system/hardware/tici/hardware.h` (`get_name`,
`get_device_type`, `set_ir_power`) and `system/hardware/tici/hardware.py` (`get_device_type`). The same devicetree model
file is read; the strings `comma tici`, `tici` and the early return in `set_ir_power` come from there. Everything else
(the exact-match rule, the refusals, the launch guard and the tests) is new code. Divergence from `bogpilot-tesla-fix`,
whose `hardware.h` lists tizi and mici only and asserts. Index entry for `DIVERGENCES_C3.md`.

## Why
- `/AGNOS` and `/TICI` exist on every AGNOS device, including the comma 3X and the comma four, so they cannot identify a
  comma 3. The devicetree model string is the only source (`/sys/firmware/devicetree/base/model`, NUL terminated).
- Stock matching is loose: `get_device_type()` in Python returns `model.split('comma ')[-1]`, and `hardware.h` does
  `substr(6)` on the file, which throws on a short or missing file. An unknown model hit an `assert`, which does nothing in
  an NDEBUG build. This branch's device stack and prebuilts are tici-only, so a device it was installed on by mistake must
  be refused before anything is flashed or started.

## Rule
The model, with leading and trailing NUL, space, tab, CR, LF, VT and FF removed, must equal `comma tici` byte for byte.
Anything else is a refusal: `comma tizi`, `comma mici`, a PC, `comma tici2`, `tici`, text before or after, a different
case, an embedded NUL, an empty, missing, unreadable or non-file model path, and a file over 256 bytes. There is no
fallback to TICI and no inference from `/AGNOS` or `/TICI`.

## Ours
- `openpilot/common/hardware/comma/device_id.py`: `model_is_tici`, `read_model`, `is_tici`, `require_tici` (raises
  `DeviceNotSupported`, logs the first refusal to `/data/log/bogpilot_c3_refused_<UTC>.log`). Imports nothing from
  openpilot.
- `launch_env.sh` `c3_require_tici()` and its call in `launch_chffrplus.sh`, the first statement after the environment is
  sourced: compares the model as hex, prints the reason, writes the same log and `exit 1`. This runs before `agnos_init`,
  `abctl`, an AGNOS update or the manager. An undefined function, a missing file or a missing coreutils tool is also a
  refusal. The overlay-update path inside `launch` (which can run an AGNOS verify and reboot) is after the guard.
- `openpilot/common/hardware/comma/device_id.h` and `hardware.h`: the device map is `tici` only; an unknown model calls an
  explicit `abort()` after printing the model (not an `assert`); `get_name()` returns `tici` or an empty string instead of
  throwing. `set_ir_power()` returns on tici, as release-tici does (the comma 3 has no IR LEDs).
- `openpilot/system/manager/manager.py` `main()` calls `require_tici()` first. `HardwareComma.set_ir_power()` returns on
  tici. `openpilot/common/hardware/__init__.py` is unchanged (PC and AGNOS selection); the gate is explicit at start-up, so
  host tests that import the hardware package keep working.

## Not done here
- USB panda IRQ affinity for the comma 3 belongs with the USB pandad work.
- Every other tizi/mici branch in the tree (UI, thermal, fan, amplifier, camera) is untouched.
- Proving the guard on a real comma 3, a comma 3X and a comma four needs a device.
