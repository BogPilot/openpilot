#!/usr/bin/env python3
"""Denylist-only PII sanitizer for openpilot / BogPilot rlogs.

Keep every parseable Event and field except a precise PII denylist.
Unknown-but-valid services pass through. Unknown unparseable events are
dropped and counted, never written silently.

Outputs a replayable sanitized rlog (same compression as the input when
possible) plus a privacy-safe summary JSON (counts only; no payloads).

Raw rlogs must stay on the machine that holds them.
"""
from __future__ import annotations

import argparse
import bz2
import io
import json
import math
import os
import re
import struct
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from openpilot.system.bogpilot.log_upload.sanitizer.uds_filter import (  # BogPilot device: package import
    UDS_RANGE,
    check_output_uds_pii,
    is_uds_addr,
    process_uds_frames,
)

HERE = Path(__file__).resolve().parent
SCHEMA_097 = HERE / "schemas" / "097-frogpilot"
SCHEMA_0112 = HERE / "schemas" / "0112"
TOOL = "bogpilot_rlog_sanitize"
TOOL_VERSION = "1.1.0-uds"

# ---------------------------------------------------------------------------
# PII denylist
# ---------------------------------------------------------------------------

# Services dropped entirely (location, cameras, audio, nav, driver face,
# deprecated scans that carry SSIDs / cell IDs). liveDelay is NOT in this
# set (not a GPS fix). modelV2 is kept (not PII; large).
DROP_SERVICES = {
    # GPS / GNSS / absolute location
    "gpsLocation", "gpsLocationExternal", "gpsNMEA", "gpsNMEADEPRECATED",
    "ubloxGnss", "ubloxRaw", "qcomGnss",
    "gnssMeasurements", "gnssMeasurementsDEPRECATED",
    "liveLocationKalmanDEPRECATED",  # liveLocationKalman itself is kept with its position pinned (pin_location)
    "liveLocationKalmanDeprecatedDEPRECATED",
    "liveLocationDEPRECATED", "liveLocationTimingDEPRECATED",
    "liveLocationCorrectedDEPRECATED", "locationDEPRECATED",
    "applanixLocationDEPRECATED", "applanixRawDEPRECATED",
    "androidGnssDEPRECATED",
    # Navigation / maps / routes
    "navInstruction", "navRoute", "navThumbnail",
    "navInstructionDEPRECATED", "navRouteDEPRECATED", "navThumbnailDEPRECATED",
    "navStatusDEPRECATED", "navUpdateDEPRECATED",
    "navModel", "navModelDEPRECATED",
    "mapRenderState", "mapRenderStateDEPRECATED", "liveMapDataDEPRECATED",
    "gpsPlannerPointsDEPRECATED", "gpsPlannerPlanDEPRECATED",
    "uiNavigationEventDEPRECATED",
    "frogpilotNavigation",
    # Cameras, thumbnails, encode streams
    "thumbnail", "navThumbnail",
    "roadCameraState", "driverCameraState", "wideRoadCameraState",
    "narrowRoadCameraState", "cabinCameraState",
    "roadEncodeIdx", "driverEncodeIdx", "wideRoadEncodeIdx", "qRoadEncodeIdx",
    "narrowRoadEncodeIdx", "cabinEncodeIdx", "qNarrowRoadEncodeIdx",
    "livestreamRoadEncodeIdx", "livestreamWideRoadEncodeIdx",
    "livestreamDriverEncodeIdx", "livestreamNarrowRoadEncodeIdx",
    "livestreamWideRoadEncodeIdx", "livestreamCabinEncodeIdx",
    "roadEncodeData", "driverEncodeData", "wideRoadEncodeData", "qRoadEncodeData",
    "narrowRoadEncodeData", "cabinEncodeData", "qNarrowRoadEncodeData",
    "livestreamRoadEncodeData", "livestreamWideRoadEncodeData",
    "livestreamDriverEncodeData", "livestreamNarrowRoadEncodeData",
    "livestreamWideRoadEncodeData", "livestreamCabinEncodeData",
    # Microphone / audio
    "microphone", "soundPressure", "rawAudioData", "audioFeedbackDEPRECATED",
    # Driver monitoring / face
    # driverMonitoringState is kept: alert and awareness state only, no image or
    # face data. driverStateV2 (model face outputs) and the old struct stay dropped.
    "driverStateV2", "driverStateDEPRECATED",
    "driverMonitoringStateDEPRECATED",
    # Device scans that carry SSIDs, cell IDs, MACs
    "wifiScanDEPRECATED", "cellInfoDEPRECATED", "ethernetDataDEPRECATED",
}

# Services that are kept but must have fields scrubbed.
SCRUB_SERVICES = {
    "initData", "carParams", "deviceState", "frogpilotDeviceState",
    "clocks", "boot", "logMessage", "errorLogMessage", "androidLog",
    "operatingSystemLog", "procLog", "pandaStates", "pandaStateDEPRECATED",
    "sentinel",  # no wall clock; kept as-is after a light check
}

# BogPilot renamed the FrogPilot-prefixed services. Only the names changed; the
# Event field ordinals are identical, so a log decodes the same under either
# schema. Every name-keyed rule above applies to both spellings.
LEGACY_SERVICE_ALIASES = {
    "frogpilotCarControl": "bogpilotCarControl",
    "frogpilotCarParams": "bogpilotCarParams",
    "frogpilotCarState": "bogpilotCarState",
    "frogpilotControlsState": "bogpilotControlsState",
    "frogpilotDeviceState": "bogpilotDeviceState",
    "frogpilotModelV2": "bogpilotModelV2",
    "frogpilotNavigation": "bogpilotNavigation",
    "frogpilotOnroadEvents": "bogpilotOnroadEvents",
    "frogpilotPlan": "bogpilotPlan",
    "frogpilotRadarState": "bogpilotRadarState",
}


def canonical_service_name(name: str) -> str:
    """Current (bogpilot*) name for a service, accepting the pre-rename name."""
    return LEGACY_SERVICE_ALIASES.get(name, name)


for _old, _new in LEGACY_SERVICE_ALIASES.items():
    if _old in DROP_SERVICES:
        DROP_SERVICES.add(_new)
    if _old in SCRUB_SERVICES:
        SCRUB_SERVICES.add(_new)

# CAN addresses withheld (payloads never written). Includes the site tool's
# existing STATS_DENYLIST. The UDS range 0x600-0x7FF is classified by
# uds_filter.UDS_DID_TABLE, not dropped wholesale.
CAN_DENYLIST = {
    0x508: "VIN (Model S CAN3 ASCII pages)",
    0x405: "VIN (VIN_VIP_405HS, chassis on pre-AP)",
    0x3D8: "GPS latitude/longitude (MCU_locationStatus)",
    0x068: "GPS elevation (MCU_locationStatus2)",
    0x2F8: "GPS heading/speed (UI_gpsVehicleSpeed)",
    0x246: "sun position (reveals time and place, UI_solarData)",
    0x3C8: "map data / country code (UI_driverAssistMapData)",
    0x398: "country code (GTW_carConfig)",
    0x2A9: "country code / car config copy on radar bus",
    0x32D: "iBooster part/CRC identifiers (IBST_info)",
}

# Addresses withheld only on some buses. 0x2B9 is the VIN page sent to the Bosch
# radar on the radar bus (1, TX echo 129) but DAS_control (ACC state, our own
# longitudinal command, fingerprint) on buses 0 and 2. It is kept only when the
# bus (src & 0x7F) is in the set; every other bus, including unknown ones, drops it.
CAN_KEEP_ONLY_ON_BUS = {
    0x2B9: (frozenset({0, 2}), "VIN sent to the Bosch radar (radar bus)"),
}

# Addresses kept with some bits cleared. 0x318 GTW_carState: YEAR 0|7, MONTH 8|4,
# SECOND 16|6, Hour 24|5, DAY 32|5, MINUTE 40|6 (tesla_can.dbc, identical in the
# 0.9.7 and 0.11.2 trees; Intel bit numbering, bit = byte * 8 + bit-in-byte).
# Doors, lights and indicators (read by card) stay. Values are AND masks per byte.
CAN_TIME_BIT_RANGES = {
    0x318: ((0, 6), (8, 11), (16, 21), (24, 28), (32, 36), (40, 45)),
}


def _and_mask(ranges, nbytes: int = 8) -> bytes:
    m = bytearray(b"\xff" * nbytes)
    for lo, hi in ranges:
        for b in range(lo, hi + 1):
            m[b // 8] &= ~(1 << (b % 8)) & 0xFF
    return bytes(m)


CAN_TIME_MASKS = {a: _and_mask(r) for a, r in CAN_TIME_BIT_RANGES.items()}


def mask_can_time(addr: int, dat: bytes) -> bytes:
    """Payload with the wall-clock bits cleared (unchanged for other addresses)."""
    m = CAN_TIME_MASKS.get(int(addr) & 0xFFFFFFFF)
    if m is None:
        return dat
    return bytes(x & (m[i] if i < len(m) else 0xFF) for i, x in enumerate(dat))


def can_time_bits_set(addr: int, dat: bytes) -> bool:
    m = CAN_TIME_MASKS.get(int(addr) & 0xFFFFFFFF)
    return m is not None and any(x & ~(m[i] if i < len(m) else 0xFF) & 0xFF for i, x in enumerate(dat))


# Flip to False only if mileage / lifetime energy is approved for publication.
# Unique-enough counters can identify a car over time. Decision unchanged.
WITHHOLD_ODOMETER_CAN = True
ODOMETER_CAN_ADDRS = {
    0x5D8: "odometer",
    0x562: "battery odometer",
    0x209: "odometer sent to the radar (GTW_odo)",
    0x3D2: "lifetime energy counters",
}

DIAG_LO, DIAG_HI = UDS_RANGE  # 0x600-0x7FF; classified by uds_filter, not a blanket deny

# User-params keys (initData.params) that carry personal data. Matched on
# lowercase key; a key is denied if it equals a name or contains a needle.
PARAM_DENY_EXACT = {
    "githubusername", "sshkeys", "sshenabled", "dongleid", "imei", "iccid",
    "email", "wifissid", "wifipassword", "wifikeys", "accesstoken",
    "navdestination", "navdestinations", "homedestination", "workdestination",
    "homeaddress", "workaddress", "mapboxaccesstoken", "offroad_connectivity",
}
PARAM_DENY_NEEDLES = (
    "destination", "token", "password", "passwd", "ssid", "github",
    "sshkey", "ssh_key", "imei", "dongle", "mapbox", "latitude",
    "longitude", "wifi", "email", "apicache", "api_cache", "auth",
    "privatekey", "private_key", "secret", "iccid", "attestation",
    "gps", "offroadstatus", "offroad_status",
)

# initData / deviceState text fields that are device or user identifiers.
INIT_CLEAR_TEXT = {
    "dongleId", "bootlogId",
}
PANDAINFO_CLEAR_TEXT = {"dongleId"}
ANDROID_BUILD_CLEAR = {"serial", "user", "id", "fingerprint", "radioVersion", "host"}

VIN_RE = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
IPV4_RE = re.compile(
    r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"
)
MAC_RE = re.compile(
    r"(?<![0-9a-fA-F])(?:[0-9a-fA-F]{2}[:-]){5}[A-Fa-f0-9]{2}(?![0-9a-fA-F])"
)
PATH_RE = re.compile(r"(?:/home/|/Users/|\\Users\\)[^\s'\"]+")
# High-precision coordinate pair (5+ fraction digits), as used by the site tool.
COORD_RE = re.compile(r"(-?\d{1,3}\.\d{5,})([^0-9-]{1,30}?)(-?\d{1,3}\.\d{5,})")  # same as the browser tool
WORDS_RE = re.compile(r"dongle|serial|imei|iccid|/data/media|androidboot", re.I)

# Wi-Fi network names. Group 1 is everything before the value (key and separator), group 2 is set when the key is an
# SSID key (ssid, essid, ssid_hex), groups 3/4/5/6 are the escaped-double-quoted (\"x\"), single-quoted, double-quoted
# and bare value.
# Covers wpa_supplicant "SSID 'x'", kernel "ssid:x bssid:", ssid=x, "ssid": "x", iw/iwconfig ESSID:"x", ssid_hex=..,
# and NetworkManager / iwd "connection 'x'" / "network 'x'". Same expression in the browser tool.
SSID_PLACEHOLDER = "RedactedSSID"
SSID_RE = re.compile(r"""((?<![A-Za-z0-9_])(?:(e?ssid(?:[_-]hex)?)["']?(?:\s+value)?(?:\s*[=:]\s*|\s+(?=\\?['"]))|(?:connection|network)\s+(?=\\?['"])))(?:\\"([^"\\\n]*)\\"|'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|((?:(?!\s+(?:bssid|freq|channel|chan|rssi|signal|security|auth|len)\b|\s+[A-Za-z_]+[=:])(?:[^\s'",;()\[\]{}<]|[ \t](?=[^\s'",;()\[\]{}<])))+)?)""", re.I)
# exact Wi-Fi names harvested from the source log (set by run_one, cleared after each file)
SSID_VALUES: list[str] = []
# words never treated as a harvested name for exact matching elsewhere (the keyed forms still rewrite them)
SSID_STOP = {"openpilot", "bogpilot", "hidden", "<hidden>", "wlan0", "none", "null", "any"}


def _ssid_real(v: str) -> bool:
    """A value that is a real name: not empty, not "<redacted...>", not the placeholder (or its same-length form in
    binary data: cut short, or padded with "_")."""
    if not v or v.startswith("<redacted"):
        return False
    return not (SSID_PLACEHOLDER.startswith(v) or re.fullmatch(re.escape(SSID_PLACEHOLDER) + "_*", v))


def _ssid_value(m) -> str:
    for g in (3, 4, 5):
        if m.group(g) is not None:
            return m.group(g).strip()
    v = m.group(6) or ""
    return v.strip()


def _ssid_sub(m) -> str:
    v = _ssid_value(m)
    if not _ssid_real(v):
        return m.group(0)
    if m.group(3) is not None:
        return m.group(1) + '\\"' + SSID_PLACEHOLDER + '\\"'
    if m.group(4) is not None:
        return m.group(1) + "'" + SSID_PLACEHOLDER + "'"
    if m.group(5) is not None:
        return m.group(1) + '"' + SSID_PLACEHOLDER + '"'
    if (m.group(2) or "").lower().endswith("hex"):  # a hex value is one token: keep what follows it
        tok = m.group(6).split()[0]
        return m.group(1) + SSID_PLACEHOLDER + m.group(6)[len(tok):]
    return m.group(1) + SSID_PLACEHOLDER


def ssid_left(t: str) -> int:
    """Wi-Fi names still present (any form above whose value is not the placeholder)."""
    return sum(1 for m in SSID_RE.finditer(t) if _ssid_real(_ssid_value(m)))


def harvest_ssids(t: str, acc: set) -> None:
    """Exact Wi-Fi names from SSID-keyed forms (not "connection"/"network", which can name other things), plus their
    \\xNN-unescaped and hex-decoded spellings, so other mentions of the same name are caught too."""
    for m in SSID_RE.finditer(t or ""):
        if not m.group(2):
            continue
        v = _ssid_value(m)
        if not _ssid_real(v):
            continue
        if m.group(2).lower().endswith("hex"):
            v = v.split()[0]
        cands = [v]
        if m.group(2).lower().endswith("hex") and re.fullmatch(r"(?:[0-9A-Fa-f]{2})+", v):
            cands.append(bytes.fromhex(v).decode("utf-8", "ignore"))
        if "\\x" in v:
            cands.append(re.sub(r"\\x([0-9A-Fa-f]{2})", lambda h: chr(int(h.group(1), 16)), v).encode("latin-1", "ignore").decode("utf-8", "ignore"))
        for c in cands:
            c = c.strip()
            if len(c) >= 4 and c != SSID_PLACEHOLDER and c.lower() not in SSID_STOP:
                acc.add(c)


def redact_ssids(out: str) -> tuple[str, bool]:
    new = SSID_RE.sub(_ssid_sub, out)
    for sv in SSID_VALUES:
        if sv in new:
            new = re.sub(r"(?<![A-Za-z0-9])" + re.escape(sv) + r"(?![A-Za-z0-9])", SSID_PLACEHOLDER, new)
    return new, new != out


def looks_like_vin(tok: str) -> bool:
    letters = sum(c.isalpha() for c in tok)
    digits = sum(c.isdigit() for c in tok)
    return letters >= 2 and digits >= 3


def param_key_denied(key: str) -> bool:
    k = (key or "").lower().replace("-", "").replace(" ", "")
    if k in PARAM_DENY_EXACT:
        return True
    # "serial" as a standalone key or suffix, not e.g. SerialConsoleOff
    if k == "serial" or k.endswith("serial") and "console" not in k:
        return True
    return any(n in k for n in PARAM_DENY_NEEDLES)


def redact_text(s: str, secrets: list[bytes] | list[str]) -> tuple[str, list[str]]:
    notes: list[str] = []
    out = "" if s is None else str(s)
    for sec in secrets:
        if not sec:
            continue
        token = sec.decode("utf-8", "replace") if isinstance(sec, (bytes, bytearray)) else str(sec)
        if len(token) >= 5 and token.lower() in out.lower():
            out = re.sub(re.escape(token), "<redacted>", out, flags=re.I)
            notes.append("known identifier")
    out, changed = redact_ssids(out)
    if changed:
        notes.append("Wi-Fi name")
    def _vin(m):
        if looks_like_vin(m.group(0)):
            notes.append("VIN-like text")
            return "<redacted-vin>"
        return m.group(0)
    out = VIN_RE.sub(_vin, out)
    if EMAIL_RE.search(out):
        out = EMAIL_RE.sub("<redacted-email>", out)
        notes.append("email")
    if IPV4_RE.search(out):
        out = IPV4_RE.sub("<redacted-ip>", out)
        notes.append("IP address")
    if MAC_RE.search(out):
        out = MAC_RE.sub("<redacted-mac>", out)
        notes.append("MAC address")
    if PATH_RE.search(out):
        out = PATH_RE.sub("<redacted-path>", out)
        notes.append("home path")
    def _coord(m):
        if _coord_pair(m):
            notes.append("coordinate pair")
            return "<redacted-coord>"
        return m.group(0)
    out = COORD_RE.sub(_coord, out)
    if WORDS_RE.search(out):
        out = WORDS_RE.sub("<redacted-keyword>", out)
        notes.append("identifier keyword")
    return out, notes


def _coord_pair(m) -> bool:
    """A COORD_RE match whose two numbers fit a latitude and a longitude (either order), as in the browser tool."""
    la, lo = abs(float(m.group(1))), abs(float(m.group(3)))
    return (la <= 90 and lo <= 180) or (lo <= 90 and la <= 180)


def denied_can(addr: int, src: Optional[int] = None) -> Optional[str]:
    """Reason a frame is withheld, or None. src is the frame's bus; None counts as any bus."""
    addr = int(addr) & 0xFFFFFFFF
    scoped = CAN_KEEP_ONLY_ON_BUS.get(addr)
    if scoped is not None:
        if src is None or (int(src) & 0x7F) not in scoped[0]:
            return scoped[1]
        return None
    if addr in CAN_DENYLIST:
        return CAN_DENYLIST[addr]
    if WITHHOLD_ODOMETER_CAN and addr in ODOMETER_CAN_ADDRS:
        return ODOMETER_CAN_ADDRS[addr]
    return None


# ---------------------------------------------------------------------------
# Compression / schema
# ---------------------------------------------------------------------------

def _maybe_require_venv() -> None:
    """If system Python's pycapnp cannot load the schema, use BOGPILOT_CAPNP_VENV."""
    venv = os.environ.get("BOGPILOT_CAPNP_VENV")
    if not venv:
        return
    venv_py = os.path.join(venv, "bin", "python")
    if sys.platform == "darwin" and os.path.exists(venv_py):
        prefix = os.path.realpath(sys.prefix)
        want = os.path.realpath(venv)
        if prefix != want:
            os.execv(venv_py, [venv_py, os.path.abspath(__file__), *sys.argv[1:]])


def load_schema(schema_dir: Path):
    import capnp
    capnp.remove_import_hook()
    log_path = schema_dir / "log.capnp"
    imports = [str(schema_dir)]
    inc = schema_dir / "include"
    if inc.is_dir():
        imports.append(str(schema_dir))  # /include/c++.capnp and ./include/c++.capnp
    return capnp.load(str(log_path), imports=imports)


def decompress(path: Path) -> tuple[bytes, str]:
    data = path.read_bytes()
    name = path.name.lower()
    if name.endswith(".bz2") or data[:3] == b"BZh":
        return bz2.decompress(data), "bz2"
    if name.endswith(".zst") or data[:4] == b"\x28\xb5\x2f\xfd":
        try:
            import zstandard as zstd
        except ImportError:
            try:
                import zstd  # type: ignore
                return zstd.decompress(data), "zst"
            except Exception as e:
                raise SystemExit("zstandard required to read .zst rlogs: %s" % e)
        # loggerd writes streaming frames without the content size in the frame header, so read through a stream
        with zstd.ZstdDecompressor().stream_reader(io.BytesIO(data)) as r:
            return r.read(), "zst"
    return data, "raw"


# Output compression: level 4 on up to 4 threads. Offroad the device has idle cores, and on a real rlog this is
# ~6x faster than single-threaded level 10 for ~6% more bytes. The result is still one ordinary zstd frame.
ZSTD_LEVEL = 4
ZSTD_MAX_THREADS = 4


def zstd_threads() -> int:
    return max(1, min(ZSTD_MAX_THREADS, os.cpu_count() or 1))


def compress(data: bytes, kind: str) -> bytes:
    if kind == "bz2":
        return bz2.compress(data)
    if kind == "zst":
        try:
            import zstandard as zstd
            return zstd.ZstdCompressor(level=ZSTD_LEVEL, threads=zstd_threads()).compress(data)
        except ImportError:
            import zstd  # type: ignore
            return zstd.compress(data)
    return data


def _unpacked_header(buf: bytes, offset: int):
    """Return (end_offset, slice) of one unpacked capnp message, or None."""
    import struct
    n = len(buf)
    if offset + 8 > n:
        return None
    seg_minus = struct.unpack_from("<I", buf, offset)[0]
    seg_count = seg_minus + 1
    if seg_count < 1 or seg_count > 512:
        return None
    header_u32 = 1 + seg_count
    header_bytes = ((header_u32 + 1) // 2) * 8  # 8-byte padded
    if offset + 4 + seg_count * 4 > n:
        return None
    total_words = 0
    for i in range(seg_count):
        total_words += struct.unpack_from("<I", buf, offset + 4 + i * 4)[0]
        if total_words > 50_000_000:
            return None
    end = offset + header_bytes + total_words * 8
    if end > n or end <= offset:
        return None
    return end, buf[offset:end]


def iter_unpacked_slices(data: bytes):
    offset = 0
    while True:
        rec = _unpacked_header(data, offset)
        if rec is None:
            break
        end, sl = rec
        if end <= offset:
            break
        yield sl
        offset = end


def looks_like_unpacked_stream(Event, data: bytes) -> bool:
    rec = _unpacked_header(data, 0)
    if rec is None:
        return False
    _, sl = rec
    try:
        # pycapnp from_bytes is a context manager
        with Event.from_bytes(sl) as ev:
            ev.which()
            ev.logMonoTime
        return True
    except Exception:
        return False


def iter_events(Event, data: bytes):
    """Yield (event_or_None, unparseable_bool) without aborting the stream.

    openpilot rlogs may be packed or a concatenation of unpacked messages
    (both of the test logs used here are unpacked after decompression).
    pycapnp Event.read() / read_packed() need a real fileno, so BytesIO is
    not used. Unparseable messages are counted and skipped.
    """
    if looks_like_unpacked_stream(Event, data):
        for sl in iter_unpacked_slices(data):
            try:
                # from_bytes is a context manager; copy to a builder so the
                # event survives after the reader is released.
                with Event.from_bytes(sl) as ev:
                    ev.which()
                    ev.logMonoTime
                    ev_b = ev.as_builder()
            except Exception:
                yield None, True
                continue
            yield ev_b, False
        return
    # packed stream: need a real file for read_packed
    import tempfile
    with tempfile.NamedTemporaryFile(prefix="sanitize_packed_") as f:
        f.write(data)
        f.flush()
        f.seek(0)
        while True:
            pos = f.tell()
            try:
                ev = Event.read_packed(f)
            except Exception:
                if f.tell() <= pos:
                    if pos < len(data):
                        yield None, True
                    break
                yield None, True
                continue
            try:
                ev.which()
                ev.logMonoTime
            except Exception:
                yield None, True
                continue
            yield ev, False


def capnp_format(Event, data: bytes) -> str:
    return "unpacked" if looks_like_unpacked_stream(Event, data) else "packed"


def score_schema(Event, data: bytes, limit: int = 200) -> tuple[int, int, Counter]:
    ok = 0
    bad = 0
    names: Counter = Counter()
    for i, (ev, unp) in enumerate(iter_events(Event, data)):
        if unp or ev is None:
            bad += 1
        else:
            ok += 1
            names[ev.which()] += 1
        if i + 1 >= limit:
            break
    return ok, bad, names


def _probe_one_schema(schema_dir: Path, data: bytes, limit: int = 200) -> dict:
    """Load a schema and score it. Must run in a process that has not already
    loaded a cereal log.capnp, 0.9.7 and 0.11.2 share file ID @0xf3b1f17e25a4285b.
    """
    mod = load_schema(schema_dir)
    ok, bad, names = score_schema(mod.Event, data, limit)
    version = None
    if "initData" in names:
        for ev, unp in iter_events(mod.Event, data):
            if unp or ev is None:
                continue
            if ev.which() == "initData":
                try:
                    version = ev.initData.version
                except Exception:
                    version = None
                break
    return {
        "ok": ok,
        "bad": bad,
        "names": dict(names),
        "version": version,
    }


def _probe_one_schema_subprocess(label: str, schema_dir: Path, unpacked_path: Path) -> dict:
    import subprocess
    code = r"""
import json, sys
from pathlib import Path
# local imports of this module's helpers via a thin re-exec path set below
sys.path.insert(0, sys.argv[1])
from sanitize_rlog import load_schema, _probe_one_schema
schema_dir = Path(sys.argv[2])
data = Path(sys.argv[3]).read_bytes()
try:
    rec = _probe_one_schema(schema_dir, data, 200)
    rec["error"] = None
except Exception as e:
    rec = {"ok": 0, "bad": 10**9, "names": {}, "version": None, "error": "%s: %s" % (type(e).__name__, e)}
print(json.dumps(rec))
"""
    cmd = [sys.executable, "-c", code, str(HERE), str(schema_dir), str(unpacked_path)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        return {"ok": 0, "bad": 10**9, "names": {}, "version": None,
                "error": "probe %s rc=%s: %s" % (label, p.returncode, (p.stderr or p.stdout)[-400:])}
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except Exception as e:
        return {"ok": 0, "bad": 10**9, "names": {}, "version": None,
                "error": "probe %s parse: %s (%s)" % (label, e, p.stdout[-200:])}


def pick_schema(data: bytes, unpacked_path: Optional[Path] = None):
    """Choose 0.9.7 vs 0.11.2, then load only the winner in this process."""
    import tempfile
    tmp = None
    if unpacked_path is None:
        tmp = tempfile.NamedTemporaryFile(prefix="sanitize_unpacked_", suffix=".bin", delete=False)
        tmp.write(data)
        tmp.close()
        unpacked_path = Path(tmp.name)
    try:
        probes = []
        for label, path in (("0.11.2", SCHEMA_0112), ("0.9.7-frogpilot", SCHEMA_097)):
            rec = _probe_one_schema_subprocess(label, path, unpacked_path)
            rec["label"] = label
            rec["path"] = path
            probes.append(rec)
        def key(rec):
            ver = (rec.get("version") or "").lower()
            match = 0
            if rec["label"].startswith("0.11") and ("0.11" in ver or "0.10" in ver):
                match = 2
            if rec["label"].startswith("0.9") and ("0.9" in ver or "0.8" in ver):
                match = 2
            err = 1 if rec.get("error") else 0
            # On a tie (trimmed logs with no initData.version), prefer 0.9.7
            # FrogPilot, Pre-AP / AP1 tester logs in this project are 0.9.7.
            prefer097 = 1 if rec["label"].startswith("0.9") else 0
            return (match, rec.get("ok") or 0, -(rec.get("bad") or 0), prefer097, -err)
        probes.sort(key=key, reverse=True)
        best = probes[0]
        if (best.get("ok") or 0) <= 0 and best.get("error"):
            raise SystemExit("no schema loaded: " + " | ".join(
                "%s: %s" % (r["label"], r.get("error")) for r in probes))
        mod = load_schema(best["path"])
        names = Counter(best.get("names") or {})
        return (best["label"], best["path"], mod, best.get("ok") or 0,
                best.get("bad") or 0, names, best.get("version"))
    finally:
        if tmp is not None:
            try:
                Path(tmp.name).unlink()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Collect secrets (never printed) and scrubbers
# ---------------------------------------------------------------------------

def _safe_text(obj, field: str) -> str:
    try:
        if obj is None or not obj._has(field):
            return ""
    except Exception:
        try:
            v = getattr(obj, field, "")
            return "" if v is None else str(v)
        except Exception:
            return ""
    try:
        v = getattr(obj, field)
        return "" if v is None else str(v)
    except Exception:
        return ""


def collect_secrets(Event, data: bytes) -> dict[str, Any]:
    """Harvest identifiers from the unsanitized log for the self-check.

    Values are kept only in memory and never written to the summary.
    """
    vins: set[str] = set()
    dongles: set[str] = set()
    other: set[str] = set()
    src_counts: Counter = Counter()
    can_denied: Counter = Counter()
    tx_echo = 0
    n_events = 0
    n_unparseable = 0
    uds_frames: list[dict] = []
    uds_seq = 0
    gps: set[float] = set()
    ssids: set[str] = set()
    for ev, unp in iter_events(Event, data):
        if unp or ev is None:
            n_unparseable += 1
            continue
        n_events += 1
        which = ev.which()
        src_counts[which] += 1
        try:
            if which in SSID_TEXT_SERVICES:
                for t in _ssid_texts(ev, which):
                    if t and re.search(r"ssid", t, re.I):
                        harvest_ssids(t, ssids)
            if which == "carParams":
                vin = _safe_text(ev.carParams, "carVin")
                if vin and not re.fullmatch(r"0+", vin) and len(vin) >= 11:
                    vins.add(vin)
            elif which == "initData":
                d = ev.initData
                did = _safe_text(d, "dongleId")
                if did:
                    dongles.add(did)
                try:
                    if d._has("pandaInfo"):
                        pd = _safe_text(d.pandaInfo, "dongleId")
                        if pd:
                            dongles.add(pd)
                except Exception:
                    pass
                try:
                    if d._has("androidBuildInfo"):
                        ser = _safe_text(d.androidBuildInfo, "serial")
                        if ser:
                            other.add(ser)
                except Exception:
                    pass
                try:
                    # cached CarParams messages carry the VIN too (a log may have no carParams event)
                    for ent in d.params.entries:
                        if str(ent.key).startswith("CarParams"):
                            pv = _param_car_vin(Event, bytes(ent.value))
                            if pv and not re.fullmatch(r"0+", pv) and len(pv) >= 11:
                                vins.add(pv)
                except Exception:
                    pass
            elif which in ("gpsLocation", "gpsLocationExternal"):
                g = getattr(ev, which)
                for v in (g.latitude, g.longitude):
                    if math.isfinite(v) and abs(v) >= 0.001:
                        gps.add(float(v))
            elif which == "liveLocationKalman":
                L = ev.liveLocationKalman
                for v in list(L.positionGeodetic.value)[:2] + list(L.positionECEF.value)[:3]:
                    if math.isfinite(v) and abs(v) >= 0.001 and v not in PIN_VALUES:
                        gps.add(float(v))
            elif which in ("can", "sendcan"):
                frames = ev.can if which == "can" else ev.sendcan
                try:
                    mono = int(ev.logMonoTime)
                except Exception:
                    mono = 0
                for fr in frames:
                    addr = int(fr.address)
                    src = int(fr.src)
                    if which == "can" and src >= 128:
                        tx_echo += 1
                    if is_uds_addr(addr):
                        uds_frames.append({
                            "seq": uds_seq,
                            "origin": which,
                            "t": mono,
                            "addr": addr,
                            "src": src,
                            "bus": src % 128,
                            "dat": bytes(fr.dat),
                        })
                        uds_seq += 1
                    else:
                        why = denied_can(addr, src)
                        if why:
                            can_denied[addr] += 1
        except Exception:
            continue
    return {
        "vins": vins,
        "dongles": dongles,
        "other": other,
        "src_counts": src_counts,
        "can_denied": can_denied,
        "tx_echo": tx_echo,
        "n_events": n_events,
        "n_unparseable": n_unparseable,
        "uds_frames": uds_frames,
        "gps": gps,
        "ssids": ssids,
    }


SSID_TEXT_SERVICES = {"logMessage", "errorLogMessage", "androidLog", "operatingSystemLog", "procLog", "initData"}


def _ssid_texts(ev, which: str):
    """Text fields that can name a Wi-Fi network (same list as the browser tool)."""
    if which in ("logMessage", "errorLogMessage"):
        yield str(getattr(ev, which))
    elif which in ("androidLog", "operatingSystemLog"):
        st = getattr(ev, which)
        for f in ("tag", "message", "text", "source"):
            try:
                yield str(getattr(st, f))
            except Exception:
                pass
    elif which == "procLog":
        for p in ev.procLog.procs:
            yield from (str(x) for x in p.cmdline)
            yield str(p.exe)
    elif which == "initData":
        for e in ev.initData.params.entries:
            v = bytes(e.value)
            if param_value_is_text(v):
                yield v.decode("utf-8")


def _clear_text_field(builder, field: str, replacement: str = "") -> bool:
    try:
        if not builder._has(field):
            return False
        setattr(builder, field, replacement)
        return True
    except Exception:
        return False


def param_value_is_text(v: bytes) -> bool:
    """A param value is treated as text only when it is valid UTF-8 without NUL bytes. Anything else (a serialized
    CarParams, a float array, ...) is binary and is never decoded and re-encoded."""
    if not v:
        return True
    if b"\x00" in v:
        return False
    try:
        v.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def scrub_binary_value(v: bytes, secrets, vin_shapes: bool = False) -> tuple[bytes, int]:
    """Binary Data: each harvested value, and with vin_shapes each VIN-shaped run, is overwritten in place with ASCII
    zeros of the same length, so lengths, pointers and every other byte stay as they were (a CarParams blob still
    parses and its VIN reads as the all-zero placeholder). Same rule as the browser tool."""
    out = bytearray(v)
    n = 0
    needles = sorted({(x.encode("utf-8") if isinstance(x, str) else bytes(x)) for x in secrets if x and len(x) >= 5},
                     key=len, reverse=True)
    for nd in needles:
        i = out.find(nd)
        while i >= 0:
            out[i:i + len(nd)] = b"0" * len(nd)
            n += 1
            i = out.find(nd, i + len(nd))
    t = bytes(out).decode("latin-1")
    spans = [(m.start(m.lastindex), m.end(m.lastindex)) for m in SSID_RE.finditer(t)
             if m.lastindex in (3, 4, 5, 6) and _ssid_real(_ssid_value(m))]
    for sv in SSID_VALUES:
        vb = sv.encode("utf-8")
        i = out.find(vb)
        while i >= 0:
            spans.append((i, i + len(vb)))
            i = out.find(vb, i + len(vb))
    for a, b in spans:  # Wi-Fi names in binary data: same-length placeholder, structure unchanged
        out[a:b] = (SSID_PLACEHOLDER + "_" * (b - a)).encode()[:b - a]
        n += 1
    if vin_shapes:
        t = bytes(out).decode("latin-1")
        for m in VIN_RE.finditer(t):
            tok = m.group(0)
            if looks_like_vin(tok) and not re.fullmatch(r"0+", tok):
                out[m.start():m.end()] = b"0" * len(tok)
                n += 1
    return bytes(out), n


def _scrub_params(init_b, secrets: list[str], stats: Optional[dict] = None) -> tuple[int, int]:
    kept = dropped = 0
    try:
        if not init_b._has("params"):
            return 0, 0
        params = init_b.params
        # Map(Text, Data) with .entries
        if not hasattr(params, "entries"):
            return 0, 0
        entries = list(params.entries)
        survivors = []
        for e in entries:
            key = str(e.key)
            if param_key_denied(key):
                dropped += 1
                continue
            # still redact identifier-like values
            try:
                raw = bytes(e.value)
            except Exception:
                raw = b""
            if param_value_is_text(raw):
                text = raw.decode("utf-8")
                if key == "GitRemote":
                    fixed = normalize_git_remote(text)
                    if fixed != text and stats is not None:
                        stats["fields_cleared"]["params.GitRemote.ssh_normalized"] += 1
                    text = fixed
                    raw = fixed.encode("utf-8")
                red, notes = redact_text(text, secrets)
                if notes and red != text:
                    # keep the key with a redacted value
                    survivors.append((key, red.encode("utf-8")))
                else:
                    survivors.append((key, raw))
            else:
                new, n = scrub_binary_value(raw, secrets, vin_shapes=key.startswith("CarParams"))
                survivors.append((key, new))
                if n and stats is not None:
                    stats["fields_cleared"]["params.binary_in_place"] += n
            kept += 1
        # rebuild entries
        new = init_b.params.init("entries", len(survivors))
        for i, (k, v) in enumerate(survivors):
            new[i].key = k
            new[i].value = v
    except Exception:
        # If the map cannot be rebuilt safely, drop all params.
        try:
            init_b.params.init("entries", 0)
        except Exception:
            pass
        return 0, 0
    return kept, dropped


# SSH git remotes ("git@github.com:Org/Repo.git", "ssh://git@host/Org/Repo.git") look like an e-mail address to the
# privacy self-check. Rewrite them to the https form, which keeps the host and repository.
SSH_URL_REMOTE_RE = re.compile(r"\Assh://(?:[^@/\s]+@)?([^/:\s]+)(?::\d+)?/(.+)\Z", re.I)
SCP_REMOTE_RE = re.compile(r"\A(?:[^@/:\s]+@)?([A-Za-z0-9.-]+\.[A-Za-z]{2,}):(?!/)(.+)\Z")
HTTP_USERINFO_REMOTE_RE = re.compile(r"\A(https?://)[^/@\s]+@(.+)\Z", re.I)


def normalize_git_remote(remote: str) -> str:
    s = "" if remote is None else str(remote)
    m = SSH_URL_REMOTE_RE.match(s)
    if m:
        return f"https://{m.group(1)}/{m.group(2)}"
    m = SCP_REMOTE_RE.match(s)
    if m:
        return f"https://{m.group(1)}/{m.group(2)}"
    m = HTTP_USERINFO_REMOTE_RE.match(s)   # https://user[:token]@host/... : drop the user info
    if m:
        return m.group(1) + m.group(2)
    return s


def scrub_init_data(ev_b, secrets: list[str], stats: dict) -> None:
    d = ev_b.initData
    try:
        if d._has("gitRemote") and d.gitRemote:
            fixed = normalize_git_remote(str(d.gitRemote))
            if fixed != d.gitRemote:
                d.gitRemote = fixed
                stats["fields_cleared"]["gitRemote.ssh_normalized"] += 1
    except Exception:
        pass
    for field in INIT_CLEAR_TEXT:
        if _clear_text_field(d, field, ""):
            stats["fields_cleared"][field] += 1
    # wall clock
    try:
        if d._has("wallTimeNanos") and d.wallTimeNanos:
            d.wallTimeNanos = 0
            stats["fields_cleared"]["wallTimeNanos"] += 1
    except Exception:
        pass
    # kernel args / commands may contain serials or paths
    for list_field in ("kernelArgs", "commands"):
        try:
            if not d._has(list_field):
                continue
            lst = getattr(d, list_field)
            # Text list: rewrite in place if the builder supports item assign
            vals = [redact_text(str(x), secrets)[0] for x in lst]
            new = d.init(list_field, len(vals))
            for i, v in enumerate(vals):
                new[i] = v
        except Exception:
            pass
    try:
        if d._has("pandaInfo"):
            pi = d.pandaInfo
            if _clear_text_field(pi, "dongleId", ""):
                stats["fields_cleared"]["pandaInfo.dongleId"] += 1
            # stVersion / espVersion (panda firmware) are KEPT, not PII
    except Exception:
        pass
    try:
        if d._has("androidBuildInfo"):
            ab = d.androidBuildInfo
            for f in ANDROID_BUILD_CLEAR:
                if _clear_text_field(ab, f, ""):
                    stats["fields_cleared"]["androidBuildInfo." + f] += 1
    except Exception:
        pass
    # androidProperties map-like: drop identifier keys
    try:
        if d._has("androidProperties") and hasattr(d.androidProperties, "entries"):
            entries = list(d.androidProperties.entries)
            keep = []
            for e in entries:
                k = str(e.key).lower()
                if any(s in k for s in ("serial", "imei", "dongle", "mac", "ssid", "androidboot.serial")):
                    continue
                keep.append((str(e.key), str(e.value) if not isinstance(e.value, (bytes, bytearray)) else e.value))
            new = d.androidProperties.init("entries", len(keep))
            for i, (k, v) in enumerate(keep):
                new[i].key = k
                new[i].value = v
    except Exception:
        pass
    k_kept, k_drop = _scrub_params(d, secrets, stats)
    stats["params_kept"] += k_kept
    stats["params_dropped"] += k_drop


def scrub_car_params(ev_b, secrets: list[str], stats: dict) -> None:
    cp = ev_b.carParams
    vin = _safe_text(cp, "carVin")
    if vin:
        _clear_text_field(cp, "carVin", "")
        stats["fields_cleared"]["carVin"] += 1
    # redact VIN fragments inside ECU fw blobs
    try:
        if not cp._has("carFw"):
            return
        vin_bytes = [s.encode("utf-8") for s in secrets if isinstance(s, str) and len(s) >= 8]
        if vin and len(vin) >= 8:
            vin_bytes.append(vin.encode("utf-8"))
        for fw in cp.carFw:
            try:
                data = bytes(fw.fwVersion) if fw._has("fwVersion") else b""
            except Exception:
                try:
                    data = bytes(fw.fwVersion)
                except Exception:
                    data = b""
            if not data or not vin_bytes:
                continue
            new = data
            for vb in vin_bytes:
                if vb and vb in new:
                    new = new.replace(vb, b"X" * len(vb))
            # also ASCII VIN regex on the blob
            try:
                txt = data.decode("latin-1")
                def repl(m):
                    return "X" * len(m.group(0)) if looks_like_vin(m.group(0)) else m.group(0)
                red = VIN_RE.sub(repl, txt)
                if red != txt:
                    new = red.encode("latin-1")
            except Exception:
                pass
            if new != data:
                try:
                    fw.fwVersion = new
                    stats["fields_cleared"]["carFw.fwVersion"] += 1
                except Exception:
                    pass
    except Exception:
        pass


def scrub_clocks(ev_b, stats: dict) -> None:
    try:
        c = ev_b.clocks
        if c._has("wallTimeNanos") and c.wallTimeNanos:
            c.wallTimeNanos = 0
            stats["fields_cleared"]["clocks.wallTimeNanos"] += 1
    except Exception:
        pass


def scrub_boot(ev_b, secrets: list[str], stats: dict) -> None:
    try:
        b = ev_b.boot
        if b._has("wallTimeNanos") and b.wallTimeNanos:
            b.wallTimeNanos = 0
            stats["fields_cleared"]["boot.wallTimeNanos"] += 1
        for field in ("launchLog",):
            val = _safe_text(b, field)
            if val:
                red, _ = redact_text(val, secrets)
                _clear_text_field(b, field, red)
    except Exception:
        pass


def scrub_device_state(ev_b, stats: dict) -> None:
    ds = None
    for field in ("deviceState", "frogpilotDeviceState", "bogpilotDeviceState"):
        try:
            ds = getattr(ev_b, field)
            break
        except Exception:
            continue
    if ds is None:
        return
    try:
        if ds._has("networkInfo"):
            ni = ds.networkInfo
            # extra can hold cell/SSID-like text; operator is a carrier name
            if _clear_text_field(ni, "extra", ""):
                stats["fields_cleared"]["networkInfo.extra"] += 1
    except Exception:
        pass


def scrub_text_event(ev_b, which: str, secrets: list[str], stats: dict) -> None:
    # logMessage / errorLogMessage are a single Text pointer on the Event union
    try:
        val = getattr(ev_b, which)
        if isinstance(val, str):
            red, notes = redact_text(val, secrets)
            setattr(ev_b, which, red)
            if notes:
                stats["log_redactions"] += 1
            return
    except Exception:
        pass
    # androidLog / operatingSystemLog structs with tag + message
    try:
        st = getattr(ev_b, which)
        for field in ("tag", "message", "text", "source"):
            try:
                if st._has(field):
                    red, notes = redact_text(str(getattr(st, field)), secrets)
                    setattr(st, field, red)
                    if notes:
                        stats["log_redactions"] += 1
            except Exception:
                continue
    except Exception:
        pass


def scrub_proc_log(ev_b, secrets: list[str], stats: dict) -> None:
    """procLog: command lines and executable paths get the same text rules as the logs (as in the browser tool)."""
    try:
        procs = ev_b.procLog.procs
    except Exception:
        return
    for p in procs:
        try:
            cl = p.cmdline
            for i in range(len(cl)):
                red, notes = redact_text(str(cl[i]), secrets)
                if red != cl[i]:
                    cl[i] = red
                if notes:
                    stats["log_redactions"] += 1
        except Exception:
            pass
        try:
            exe = str(p.exe)
            red, notes = redact_text(exe, secrets)
            if red != exe:
                p.exe = red
            if notes:
                stats["log_redactions"] += 1
        except Exception:
            pass


def filter_can_event(ev_b, which: str, secrets: list[str], stats: dict,
                     uds_by_seq: dict | None = None, uds_seq: list[int] | None = None) -> bool:
    """Rewrite can/sendcan, dropping denylisted addresses and VIN-containing frames.

    UDS (0x600-0x7FF) is classified by uds_filter after ISO-TP reassembly.
    Returns False if frames were removed and none remain (caller should drop the event).
    TX echo (src>=128 on can) is KEPT, it is not PII.
    """
    frames = ev_b.can if which == "can" else ev_b.sendcan
    vin_bytes = [s.encode("utf-8") for s in secrets if isinstance(s, str) and 11 <= len(s) <= 20]
    kept = []
    for fr in frames:
        addr = int(fr.address)
        try:
            busTime = int(fr.busTime)
        except Exception:
            try:
                busTime = int(fr.deprecated.busTime)
            except Exception:
                busTime = 0
        src = int(fr.src)
        if is_uds_addr(addr):
            seq = (uds_seq or [0])[0]
            if uds_seq is not None:
                uds_seq[0] += 1
            dec = (uds_by_seq or {}).get(seq) or {"action": "drop", "reason": "unassigned"}
            if dec.get("action") == "drop":
                stats["can_dropped_uds"] += 1
                stats["can_dropped_by_addr"][addr] += 1
                continue
            if dec.get("action") == "replace" and dec.get("dat") is not None:
                dat = bytes(dec["dat"])
                stats["can_uds_frames_replaced"] += 1
            else:
                dat = bytes(fr.dat)
            kept.append((addr, busTime, src, dat))
            stats["can_frames_kept"] += 1
            if which == "can" and src >= 128:
                stats["tx_echo_kept"] += 1
            for extra in dec.get("extra") or []:
                kept.append((addr, busTime, src, bytes(extra)))
                stats["can_frames_kept"] += 1
            continue
        why = denied_can(addr, src)
        if why:
            stats["can_dropped_denylist"] += 1
            stats["can_dropped_by_addr"][addr] += 1
            continue
        dat = bytes(fr.dat)
        if addr in CAN_TIME_MASKS:
            masked = mask_can_time(addr, dat)
            if masked != dat:
                stats["can_time_bits_cleared"] = stats.get("can_time_bits_cleared", 0) + 1  # .get: callers may pass a partial stats dict
            dat = masked
        if vin_bytes and any(vb in dat for vb in vin_bytes):
            stats["can_dropped_vin_payload"] += 1
            continue
        kept.append((addr, busTime, src, dat))
        stats["can_frames_kept"] += 1
        if which == "can" and src >= 128:
            stats["tx_echo_kept"] += 1
    if not kept and len(frames):
        return False  # every frame was withheld; an event that was empty to begin with is kept, as in the browser tool
    lst = ev_b.init(which, len(kept))
    for i, (addr, busTime, src, dat) in enumerate(kept):
        lst[i].address = addr
        try:
            lst[i].busTime = busTime
        except Exception:  # 0.11.2 moved busTime into the deprecated group
            try:
                lst[i].deprecated.busTime = busTime
            except Exception:
                pass
        lst[i].src = src
        lst[i].dat = dat
    return True


def sanitize_event(ev, Event, secrets: list[str], stats: dict,
                   uds_by_seq: dict | None = None, uds_seq: list[int] | None = None):
    which = ev.which()
    if which in DROP_SERVICES:
        stats["dropped"][which] += 1
        return None
    try:
        ev_b = ev.as_builder() if hasattr(ev, "as_builder") else ev
    except Exception:
        stats["unparseable_as_builder"] += 1
        return None
    if which in ("can", "sendcan"):
        if not filter_can_event(ev_b, which, secrets, stats, uds_by_seq, uds_seq):
            stats["dropped"][which + "_empty_after_filter"] += 1
            return None
        stats["kept"][which] += 1
        return ev_b
    if which == "initData":
        scrub_init_data(ev_b, secrets, stats)
        stats["kept"][which] += 1
        return ev_b
    if which == "carParams":
        scrub_car_params(ev_b, secrets, stats)
        stats["kept"][which] += 1
        return ev_b
    if which == "clocks":
        scrub_clocks(ev_b, stats)
        stats["kept"][which] += 1
        return ev_b
    if which == "boot":
        scrub_boot(ev_b, secrets, stats)
        stats["kept"][which] += 1
        return ev_b
    if which in ("deviceState", "frogpilotDeviceState", "bogpilotDeviceState"):
        scrub_device_state(ev_b, stats)
        stats["kept"][which] += 1
        return ev_b
    if which in ("logMessage", "errorLogMessage", "androidLog", "operatingSystemLog"):
        scrub_text_event(ev_b, which, secrets, stats)
        stats["kept"][which] += 1
        return ev_b
    if which == "procLog":
        scrub_proc_log(ev_b, secrets, stats)
        stats["kept"][which] += 1
        return ev_b
    if which == "liveLocationKalman":
        pin_location(ev_b.liveLocationKalman, stats)
        stats["kept"][which] += 1
        return ev_b
    if which == "livePose":
        clear_filter_state(ev_b.livePose, "livePose", stats)
        stats["kept"][which] += 1
        return ev_b
    # pandaStates: no dongle/serial/fw field in the schema; keep all
    # (firmware lives in initData.pandaInfo.stVersion / espVersion).
    stats["kept"][which] += 1
    return ev_b


# ---- liveLocationKalman: position pinned to one fixed place, everything else kept
# Orientation (roll/pitch/yaw), angular velocity, device/calibrated velocity and acceleration, GPS week and time of week,
# status and OK flags are kept as they are. Absolute position (positionGeodetic, positionECEF) is set to a fixed point
# at the Bonneville Salt Flats. The ECEF-frame values (velocityECEF, orientationECEF, calibratedOrientationECEF) are
# rotated from the true local frame into the frame at the fixed point: the rotation between ECEF and NED depends only on
# latitude and longitude, so leaving them as they were would give the position back (orientationECEF with
# orientationNED, or velocityECEF with velocityNED). The NED values derived from them stay exactly as logged.
# velocityNED is kept (it gives the route shape when integrated, not its place; see README). filterState (the raw EKF
# state, which starts with the ECEF position) is zeroed and marked invalid. Same rule as the browser tool.
PIN_LAT, PIN_LON, PIN_ALT = 40.76, -113.89, 1290.0


def _geodetic_to_ecef(lat: float, lon: float, alt: float) -> list[float]:
    a, f = 6378137.0, 1 / 298.257223563
    e2 = f * (2 - f)
    la, lo = math.radians(lat), math.radians(lon)
    n = a / math.sqrt(1 - e2 * math.sin(la) ** 2)
    return [(n + alt) * math.cos(la) * math.cos(lo), (n + alt) * math.cos(la) * math.sin(lo), (n * (1 - e2) + alt) * math.sin(la)]


def _ecef_to_latlon(x: float, y: float, z: float) -> tuple[float, float]:
    a, f = 6378137.0, 1 / 298.257223563
    e2 = f * (2 - f)
    lon = math.atan2(y, x)
    p = math.hypot(x, y)
    lat = math.atan2(z, p * (1 - e2))
    for _ in range(6):
        n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        h = p / math.cos(lat) - n
        lat = math.atan2(z, p * (1 - e2 * n / (n + h)))
    return math.degrees(lat), math.degrees(lon)


# the same point in ECEF (WGS84, metres), written out so both tools store identical doubles
PIN_ECEF = [-1959712.613, -4424427.49, 4143114.061]
PIN_VALUES = {PIN_LAT, PIN_LON, PIN_ALT, *PIN_ECEF}


def _ned_from_ecef(lat: float, lon: float) -> list[list[float]]:
    a, b = math.radians(lat), math.radians(lon)
    sa, ca, sb, cb = math.sin(a), math.cos(a), math.sin(b), math.cos(b)
    return [[-sa * cb, -sa * sb, ca], [-sb, cb, 0.0], [-ca * cb, -ca * sb, -sa]]


def _mm(A, B):
    return [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _tr(A):
    return [list(r) for r in zip(*A)]


def _mv(A, v):
    return [sum(A[i][k] * v[k] for k in range(3)) for i in range(3)]


def _euler2rot(r: float, p: float, y: float):
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return [[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
            [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
            [-sp, cp * sr, cp * cr]]


def _rot2euler(R):
    return [math.atan2(R[2][1], R[2][2]), -math.asin(max(-1.0, min(1.0, R[2][0]))), math.atan2(R[1][0], R[0][0])]


def _finite3(lst) -> Optional[list[float]]:
    v = [float(x) for x in lst]
    return v if len(v) == 3 and all(math.isfinite(x) for x in v) else None


def _set_list(lst, vals) -> None:
    for i, x in enumerate(vals):
        lst[i] = float(x)


def clear_filter_state(st, which: str, stats: Optional[dict] = None) -> None:
    """Raw EKF state (starts with the ECEF position): zeroed in place and marked invalid when present."""
    try:
        if not st._has("filterState"):  # reading an unset struct on a builder would create it
            return
        fs = st.filterState
        n = len(fs.value) + len(fs.std)
    except Exception:
        return
    if not n:
        return
    _set_list(fs.value, [0.0] * len(fs.value))
    _set_list(fs.std, [0.0] * len(fs.std))
    fs.valid = False
    if stats is not None:
        stats["fields_cleared"][which + ".filterState"] += 1


def pin_location(L, stats: Optional[dict] = None) -> None:
    """liveLocationKalman: see the block comment above. Lists are rewritten in place (same length)."""
    orig = None
    g = list(L.positionGeodetic.value) if L._has("positionGeodetic") else []
    if len(g) >= 2 and all(math.isfinite(x) for x in g[:2]) and abs(g[0]) <= 90 and abs(g[1]) <= 180 and (g[0], g[1]) != (PIN_LAT, PIN_LON):
        orig = (g[0], g[1])
    else:
        e = _finite3(L.positionECEF.value) if L._has("positionECEF") else None
        if e and math.hypot(*e) > 6.0e6 and e != PIN_ECEF:
            orig = _ecef_to_latlon(*e)
    changed = False
    if len(g):
        _set_list(L.positionGeodetic.value, [PIN_LAT, PIN_LON, PIN_ALT][:len(g)] + [0.0] * max(0, len(g) - 3))
        changed = True
    if L._has("positionECEF") and len(L.positionECEF.value):
        n = len(L.positionECEF.value)
        _set_list(L.positionECEF.value, (PIN_ECEF + [0.0] * n)[:n])
        changed = True
    R = _mm(_tr(_ned_from_ecef(PIN_LAT, PIN_LON)), _ned_from_ecef(*orig)) if orig else None  # true ECEF -> pinned ECEF
    for f in ("velocityECEF", "orientationECEF", "calibratedOrientationECEF"):
        try:
            if not L._has(f):
                continue
            m = getattr(L, f)
        except Exception:
            continue
        v = _finite3(m.value)
        if v is None and not len(m.value):
            continue
        if R is None or v is None:  # place unknown: the frame cannot be moved, so the values go
            _set_list(m.value, [0.0] * len(m.value))
            m.valid = False
        elif f == "velocityECEF":
            _set_list(m.value, _mv(R, v))
        else:
            _set_list(m.value, _rot2euler(_mm(R, _euler2rot(*v))))
        sd = _finite3(m.std)
        if sd is not None and R is not None and f == "velocityECEF":  # per-axis spread follows the axes
            _set_list(m.std, [math.sqrt(sum((R[i][k] * sd[k]) ** 2 for k in range(3))) for i in range(3)])
        changed = True
    clear_filter_state(L, "liveLocationKalman", stats)
    if changed and stats is not None:
        stats["fields_cleared"]["liveLocationKalman.position_pinned"] += 1


def location_left(st, which: str) -> bool:
    """Gate: a position other than the fixed point, or a non-zero filterState, is still in the message."""
    try:
        fs = st.filterState
        if any(x != 0 for x in fs.value):
            return True
    except Exception:
        pass
    if which != "liveLocationKalman":
        return False
    g = [float(x) for x in st.positionGeodetic.value]
    if g and g[:3] != [PIN_LAT, PIN_LON, PIN_ALT][:len(g[:3])]:
        return True
    e = [float(x) for x in st.positionECEF.value]
    if e and any(abs(a - b) > 1e-6 for a, b in zip(e, PIN_ECEF)):
        return True
    return False


def write_event(ev_b, out: io.BytesIO, fmt: str = "packed") -> None:
    if fmt == "unpacked":
        out.write(ev_b.to_bytes())
    else:
        out.write(ev_b.to_bytes_packed())


# ---------------------------------------------------------------------------
# PII self-check on the sanitized bytes (no secret values in the report)
# ---------------------------------------------------------------------------

# Event types whose schema can hold Text (rlog_event_table.py, made by tools/gen_rlog_event_table.py, the table the
# upload server uses). Only these get the text rules that misfire on binary data. Without the table every event is
# walked, which is slower but never weaker.
try:
    from rlog_event_table import EVENTS as _RLOG_EVENTS
except Exception:  # pragma: no cover - standalone copy without the table
    _RLOG_EVENTS = None


def text_event_types(schema_label: Optional[str]) -> Optional[set]:
    if not _RLOG_EVENTS or not schema_label:
        return None
    key = "0.11.2" if str(schema_label).startswith("0.11") else "0.9.7" if str(schema_label).startswith("0.9") else None
    if key not in _RLOG_EVENTS:
        return None
    names = set(_RLOG_EVENTS[key]["text"].values())
    return names | {canonical_service_name(n) for n in names} | {o for o, n in LEGACY_SERVICE_ALIASES.items() if n in names}


def _blob_strings(obj):
    """Every Text (str) and Data (bytes) value inside a to_dict() tree."""
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _blob_strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _blob_strings(v)
    elif isinstance(obj, (bytes, bytearray)):
        yield bytes(obj)
    elif isinstance(obj, str):
        yield obj.encode("utf-8", "replace")


def scan_text_blob(b: bytes, hits: Counter, gps_rounded: set) -> None:
    """Text rules on one Text/Data value (same gate as the browser tool's scanBlob, plus the coordinate pair)."""
    if len(b) < 6:
        return
    printable = sum(1 for c in b if 32 <= c < 127 or c in (0, 9, 10, 13))
    if printable < len(b) * 0.9:
        return  # binary Data (a nested message, a float array): exact identifiers are searched for elsewhere
    t = b.decode("utf-8", "replace")
    if len(b) >= 17:
        hits["vin_shaped"] += sum(1 for m in VIN_RE.finditer(t) if looks_like_vin(m.group(0)))
    if "@" in t:
        hits["email"] += len(EMAIL_RE.findall(t))
    if "." in t:
        hits["coordinate_pair"] += sum(1 for m in COORD_RE.finditer(t) if _coord_pair(m))
        if gps_rounded:
            for m in re.finditer(r"-?\d{1,3}\.\d{4,}", t):
                v = abs(float(m.group(0)))
                if v >= 1 and round(v * 1e4) in gps_rounded:
                    hits["gps_text"] += 1
    if re.search(r"latitude|longitude", t, re.I):
        hits["latlon_word"] += 1
    if re.search(r"ssid|connection|network", t, re.I):
        hits["ssid_left"] += ssid_left(t)
    for k in [k for k, v in hits.items() if v == 0]:
        del hits[k]


_CARPARAMS_MODULES: dict = {}


def _param_car_vin(Event, raw: bytes) -> Optional[str]:
    """carVin of a CarParams message stored in a param, or None when it does not parse."""
    try:
        import capnp
        key = id(Event)
        mod = _CARPARAMS_MODULES.get(key)
        if mod is None:
            mod = capnp.lib.capnp._StructModule(Event.schema.fields["carParams"].schema, "CarParams")
            _CARPARAMS_MODULES[key] = mod
        with mod.from_bytes(raw) as cp:
            return str(cp.carVin)
    except Exception:
        return None


def _vin_value_left(v: str) -> bool:
    return bool(v) and not re.fullmatch(r"0+", v)


def pii_self_check(out_data: bytes, Event, secrets: dict, schema_label: Optional[str] = None) -> dict:
    hits = Counter()
    info = Counter()
    # Whole file, high-confidence only: exact identifiers harvested from the source, and exact GPS doubles.
    try:
        text = out_data.decode("latin-1", "replace")
    except Exception:
        text = ""
    def absent_or_hit(label, values):
        for v in values:
            if v and v in text:
                hits[label] += 1
    absent_or_hit("vin_secret", secrets["vins"])
    absent_or_hit("dongle_secret", secrets["dongles"])
    absent_or_hit("other_secret", secrets["other"])
    absent_or_hit("ssid_secret", [x.encode("utf-8").decode("latin-1") for x in (secrets.get("ssids") or ())])
    gps_vals = set(secrets.get("gps") or ())
    if gps_vals:
        needles = {struct.pack("<d", v) for v in gps_vals}
        n = sum(1 for i in range(0, len(out_data) - 7, 8) if out_data[i:i + 8] in needles)
        if n:
            hits["gps_double"] += n
    gps_rounded = {round(abs(v) * 1e4) for v in gps_vals if abs(v) >= 1}
    # Text rules (VIN shape, e-mail, coordinates, GPS text, latitude/longitude) run per Text/Data value: on every value
    # of the event types that can hold Text, and on each CAN payload (mostly printable ones only, as the browser tool
    # does). A whole-file regex misfires on binary CAN runs and floats.
    text_types = text_event_types(schema_label)
    if text_types is None:
        info["text_rules_on_every_event"] += 1

    out_counts: Counter = Counter()
    can_denied_left = Counter()
    uds_out: list[dict] = []
    n_unp = 0
    n_ev = 0
    for ev, unp in iter_events(Event, out_data):
        if unp or ev is None:
            n_unp += 1
            continue
        n_ev += 1
        which = ev.which()
        out_counts[which] += 1
        if which in DROP_SERVICES:
            hits["dropped_service_leaked:" + which] += 1
        if which in ("can", "sendcan") and text_types is None:
            # can/sendcan hold only CanData lists, whose only Text/Data field is each frame's dat, and every frame's
            # dat is scanned by the CAN loop below. Walking ev.to_dict() here would scan the same payloads a second
            # time (about a third of the self-check time on a real rlog), so skip it. Same payloads, same rules.
            pass
        elif text_types is None or which in text_types:
            try:
                blobs = list(_blob_strings(ev.to_dict()))
            except Exception:
                info["text_walk_fallback"] += 1
                blobs = [ev.as_builder().to_bytes()]
            for b in blobs:
                scan_text_blob(b, hits, gps_rounded)
        if which in ("can", "sendcan"):
            frames = ev.can if which == "can" else ev.sendcan
            try:
                mono = int(ev.logMonoTime)
            except Exception:
                mono = 0
            for fr in frames:
                addr = int(fr.address)
                src = int(fr.src)
                scan_text_blob(bytes(fr.dat), hits, gps_rounded)
                if is_uds_addr(addr):
                    uds_out.append({
                        "seq": len(uds_out),
                        "origin": which,
                        "t": mono,
                        "addr": addr,
                        "src": src,
                        "bus": src % 128,
                        "dat": bytes(fr.dat),
                    })
                else:
                    why = denied_can(addr, src)
                    if why:
                        can_denied_left[addr] += 1
                    elif can_time_bits_set(addr, bytes(fr.dat)):
                        hits["can_time_bits_left"] += 1
        if which == "carParams":
            if _vin_value_left(_safe_text(ev.carParams, "carVin")):
                hits["carVin_present"] += 1
        if which in ("liveLocationKalman", "livePose"):
            if location_left(getattr(ev, which), which):
                hits[which + "_position_left"] += 1
        if which == "initData":
            did = _safe_text(ev.initData, "dongleId")
            if did:
                hits["initData.dongleId"] += 1
            try:
                if ev.initData._has("wallTimeNanos") and ev.initData.wallTimeNanos:
                    hits["initData.wallTimeNanos"] += 1
            except Exception:
                pass
            try:
                if ev.initData._has("params") and hasattr(ev.initData.params, "entries"):
                    for ent in ev.initData.params.entries:
                        key = str(ent.key)
                        if param_key_denied(key):
                            hits["denied_param_left"] += 1
                        if key.startswith("CarParams"):
                            # cached CarParams messages: their VIN must be empty or zero as well
                            vin = _param_car_vin(Event, bytes(ent.value))
                            if vin is None:
                                info["params_carparams_unreadable"] += 1
                            elif _vin_value_left(vin):
                                hits["params_carVin_present"] += 1
            except Exception:
                pass
        if which == "clocks":
            try:
                if ev.clocks._has("wallTimeNanos") and ev.clocks.wallTimeNanos:
                    hits["clocks.wallTimeNanos"] += 1
            except Exception:
                pass
    if can_denied_left:
        hits["can_denylist_left"] = sum(can_denied_left.values())
    uds_hits = check_output_uds_pii(uds_out, extra_vins=list(secrets.get("vins") or []))
    for k, n in uds_hits.items():
        hits[k] += n
    return {
        "events_in_output": n_ev,
        "unparseable_in_output": n_unp,
        "service_counts": dict(out_counts),
        "hits": dict(hits),
        "can_denylist_left": {("0x%x" % a): n for a, n in sorted(can_denied_left.items())},
        "uds_pii_hits": uds_hits,
        "info": dict(info),
        "pass": not hits and n_unp == 0,
    }


# What the deployed 1.3.0-browser debug pack would keep (for the before table).
SITE_130_HANDLED = {
    "can", "sendcan", "carParams", "initData", "logMessage", "errorLogMessage",
    "androidLog", "carState", "controlsState", "carControl", "pandaStates",
    "pandaStateDEPRECATED", "peripheralState",
}
SITE_130_DROP_ALWAYS = set(DROP_SERVICES)  # subset used; site also drops unknowns


def site_130_before(src_counts: Counter, tx_echo: int, can_denied: Counter) -> dict:
    kept = {}
    dropped = {}
    for name, n in src_counts.items():
        if name in SITE_130_HANDLED:
            kept[name] = n
        else:
            dropped[name] = n
    return {
        "tool": "bogpilot_fingerprint_browser 1.3.0-browser buildDebugPack",
        "kept_services": kept,
        "dropped_services": dropped,
        "notes": {
            "can_tx_echo_src_ge_128_dropped": tx_echo,
            "can_denylist_frames": int(sum(can_denied.values())),
            "initData_fields": "software only; params, pandaInfo, dongle, wall clock not exported (params never extracted)",
            "panda_firmware": "not extracted; stVersion/espVersion live on initData.pandaInfo",
            "carFw": "deleted from the debug-pack carParams object",
            "unknown_or_unhandled": "dropped with comment 'Anything else unknown: drop (safer)'",
        },
    }


def run_one(path: Path, out_dir: Path, schema=None) -> dict:
    t0 = time.time()
    raw, comp = decompress(path)
    if schema is None:
        label, schema_dir, mod, ok, bad, sample_names, version = pick_schema(raw)
    else:  # BogPilot device: (label, schema_dir, loaded log module) of the running build, no probing
        label, schema_dir, mod = schema
        ok, bad, sample_names, version = 0, 0, [], None
    Event = mod.Event
    fmt = capnp_format(Event, raw)
    secrets_doc = collect_secrets(Event, raw)
    secret_list = sorted(secrets_doc["vins"] | secrets_doc["dongles"] | secrets_doc["other"])
    SSID_VALUES[:] = sorted(secrets_doc.get("ssids") or (), key=len, reverse=True)
    uds_result = process_uds_frames(
        secrets_doc.get("uds_frames") or [],
        extra_vins=list(secrets_doc["vins"]),
    )
    uds_seq = [0]
    stats = {
        "kept": Counter(),
        "dropped": Counter(),
        "fields_cleared": Counter(),
        "params_kept": 0,
        "params_dropped": 0,
        "log_redactions": 0,
        "can_frames_kept": 0,
        "can_dropped_denylist": 0,
        "can_dropped_uds": 0,
        "can_dropped_vin_payload": 0,
        "can_time_bits_cleared": 0,
        "can_dropped_by_addr": Counter(),
        "can_uds_frames_replaced": 0,
        "tx_echo_kept": 0,
        "unparseable": 0,
        "unparseable_as_builder": 0,
    }
    out_buf = io.BytesIO()
    for ev, unp in iter_events(Event, raw):
        if unp or ev is None:
            stats["unparseable"] += 1
            continue
        ev_b = sanitize_event(ev, Event, secret_list, stats, uds_result["by_seq"], uds_seq)
        if ev_b is None:
            continue
        try:
            write_event(ev_b, out_buf, fmt)
        except Exception:
            stats["unparseable_as_builder"] += 1
    out_data = out_buf.getvalue()
    out_file = out_dir / (path.name + ".sanitized" + ("" if comp == "raw" else "." + comp if not path.name.endswith("." + comp) else ""))
    # nicer names
    if path.name.endswith(".bz2"):
        out_file = out_dir / (path.name[:-4] + ".sanitized.rlog.bz2")
    elif path.name.endswith(".zst"):
        out_file = out_dir / (path.name[:-4] + ".sanitized.rlog.zst")
    elif path.name == "rlog" or path.name.endswith(".rlog"):
        out_file = out_dir / (path.stem + ".sanitized.rlog")
    else:
        out_file = out_dir / (path.name + ".sanitized.rlog")
    out_bytes = compress(out_data, comp)
    out_file.write_bytes(out_bytes)
    check = pii_self_check(out_data, Event, secrets_doc, label)
    # relative timestamps are not rewritten in the rlog (logMonoTime is
    # monotonic and is kept so the file stays replayable). Wall-clock fields
    # are zeroed. The JS JSON pack still uses relative-ms for scan hygiene.
    summary = {
        "tool": TOOL,
        "tool_version": TOOL_VERSION,
        "privacy": (
            "Denylist-only sanitized rlog. Dropped GPS/GNSS/nav/cameras/audio/"
            "driver-face/SSID-scans. Scrubbed VIN, dongle/serials, wall clock, "
            "personal params, log paths/IDs. Removed denylisted CAN (VIN, GPS, "
            "country, odometer, wall-clock). UDS 0x600-0x7FF is filtered by "
            "UDS_DID_TABLE after ISO-TP reassembly: firmware/part/HW DIDs and "
            "requests/NRCs kept; VIN/serials dropped; dates rounded to year-month "
            "or dropped if undecodable; unknown DIDs dropped and counted. "
            "logMonoTime is monotonic and kept for replay. No secret values "
            "(VIN, serials) are written in this summary."
        ),
        "input": {
            "name": path.name,
            "bytes": path.stat().st_size,
            "compression": comp,
            "unpacked_bytes": len(raw),
        },
        "output": {
            "name": out_file.name,
            "bytes": len(out_bytes),
            "unpacked_bytes": len(out_data),
        },
        "schema": {
            "label": label,
            "dir": str(schema_dir.name),
            "capnp_format": fmt,
            "initData_version_present": bool(version),
            # do not export the raw version string if it could be custom; a
            # short family tag is enough
            "version_family": (
                "0.11" if version and "0.11" in version else
                "0.9" if version and "0.9" in version else
                "unknown"
            ),
            "probe_ok": ok,
            "probe_unparseable": bad,
        },
        "before_source_service_counts": dict(secrets_doc["src_counts"]),
        "before_site_1_3_0_debug_pack": site_130_before(
            secrets_doc["src_counts"], secrets_doc["tx_echo"], secrets_doc["can_denied"]
        ),
        "after_kept_services": dict(stats["kept"]),
        "after_dropped_services": dict(stats["dropped"]),
        "unparseable_dropped": stats["unparseable"],
        "unparseable_as_builder": stats["unparseable_as_builder"],
        "source_events": secrets_doc["n_events"],
        "source_unparseable": secrets_doc["n_unparseable"],
        "tx_echo_in_source": secrets_doc["tx_echo"],
        "tx_echo_kept": stats["tx_echo_kept"],
        "can_frames_kept": stats["can_frames_kept"],
        "can_dropped_denylist": stats["can_dropped_denylist"],
        "can_dropped_uds": stats["can_dropped_uds"],
        "can_dropped_vin_payload": stats["can_dropped_vin_payload"],
        "can_time_bits_cleared": stats["can_time_bits_cleared"],
        "can_uds_frames_replaced": stats["can_uds_frames_replaced"],
        "can_dropped_by_addr": {("0x%x" % a): n for a, n in sorted(stats["can_dropped_by_addr"].items())},
        "uds": {
            **uds_result["stats"],
            "firmware_list": uds_result["firmware_list"],
            "frames_in_source": len(secrets_doc.get("uds_frames") or []),
            "frames_consumed": uds_seq[0],
        },
        "params_kept": stats["params_kept"],
        "params_dropped": stats["params_dropped"],
        "fields_cleared": dict(stats["fields_cleared"]),
        "log_redactions": stats["log_redactions"],
        "secrets_seen_in_source": {
            "vin_count": len(secrets_doc["vins"]),
            "dongle_count": len(secrets_doc["dongles"]),
            "other_id_count": len(secrets_doc["other"]),
            "gps_value_count": len(secrets_doc.get("gps") or ()),
            "ssid_count": len(secrets_doc.get("ssids") or ()),
        },
        "pii_self_check": check,
        "elapsed_s": round(time.time() - t0, 3),
    }
    sum_path = out_dir / (out_file.name + ".summary.json")
    # The self-check 'service_counts' is the after list; already present.
    # Strip any accidental long strings
    sum_path.write_text(json.dumps(summary, indent=2, sort_keys=False) + "\n")
    return {
        "summary_path": str(sum_path),
        "output_path": str(out_file),
        "pass": check["pass"],
        "summary": summary,
    }


def main():
    _maybe_require_venv()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rlogs", nargs="+", type=Path, help="rlog / rlog.bz2 / rlog.zst paths")
    ap.add_argument("-o", "--out-dir", type=Path, required=True, help="output directory (must be local)")
    ap.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    if not args.one:
        # One file per process: 0.9.7 and 0.11.2 log.capnp share a file ID,
        # so they cannot both be loaded in the same interpreter.
        import subprocess
        results = []
        any_fail = False
        for p in args.rlogs:
            if not p.is_file():
                raise SystemExit("not a file: %s" % p)
            print("sanitizing %s ..." % p.name, flush=True)
            cmd = [sys.executable, str(Path(__file__).resolve()), "--one", str(p), "-o", str(args.out_dir)]
            proc = subprocess.run(cmd)
            if proc.returncode != 0:
                any_fail = True
        # reload per-file summaries written by workers
        sums = sorted(args.out_dir.glob("*.summary.json"))
        for sp in sums:
            try:
                doc = json.loads(sp.read_text())
                results.append({"name": doc.get("input", {}).get("name"), "pass": doc.get("pii_self_check", {}).get("pass"), "summary": str(sp)})
            except Exception:
                results.append({"name": sp.name, "pass": False, "summary": str(sp)})
        (args.out_dir / "index.json").write_text(json.dumps(results, indent=2) + "\n")
        sys.exit(1 if any_fail else 0)

    results = []
    any_fail = False
    for p in args.rlogs:
        if not p.is_file():
            raise SystemExit("not a file: %s" % p)
        print("sanitizing %s ..." % p.name, flush=True)
        rec = run_one(p, args.out_dir)
        s = rec["summary"]
        print(
            "  schema=%s events %s -> kept %s dropped_svc %s unparseable %s "
            "out=%s bytes (%s unpacked) pii_pass=%s"
            % (
                s["schema"]["label"],
                s["source_events"],
                sum(s["after_kept_services"].values()),
                sum(s["after_dropped_services"].values()),
                s["unparseable_dropped"],
                s["output"]["bytes"],
                s["output"]["unpacked_bytes"],
                s["pii_self_check"]["pass"],
            ),
            flush=True,
        )
        if not rec["pass"]:
            any_fail = True
            print("  PII self-check HITS: %s" % s["pii_self_check"]["hits"], flush=True)
        results.append({"name": p.name, "pass": rec["pass"], "summary": rec["summary_path"]})
    (args.out_dir / "index.json").write_text(json.dumps(results, indent=2) + "\n")
    sys.exit(1 if any_fail else 0)


if __name__ == "__main__":
    main()
