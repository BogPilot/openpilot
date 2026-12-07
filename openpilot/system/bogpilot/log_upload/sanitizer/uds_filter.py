#!/usr/bin/env python3
"""UDS / ISO-TP privacy filter.

Single source of DID keep/drop/round decisions for sanitize_rlog.py.
The browser port in site/debug.bogpilot.app/js/uds-filter.js must stay in sync
with UDS_DID_TABLE, UDS_RANGE, and the SID keep/drop sets below.

Reassemble ISO-TP (SF / FF / CF) per (origin, bus, addr) before deciding.
Requests are kept (0x22, 0x10, 0x3E, ...). Positive 0x22 replies are
classified by DID. Dates are rounded to year-month when decodable.
Unknown DIDs are dropped and counted. VIN / serial payloads never leave.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Optional

# Diagnostic 11-bit range previously withheld wholesale. The filter now
# classifies frames in this range instead of dropping them all.
UDS_RANGE = (0x600, 0x7FF)

# ---------------------------------------------------------------------------
# UDS_DID_TABLE, the one clearly named DID decision table.
# action: keep | drop | round_date
# firmware: include a decoded (non-PII) value in the carParams-style list
# inspect_payload: keep only if the data has no VIN / serial-looking token
# ---------------------------------------------------------------------------

UDS_DID_TABLE: dict[int, dict[str, Any]] = {
    # ISO 14229 software / data identification
    0xF180: {"action": "keep", "name": "boot_software_id", "firmware": True},
    0xF181: {"action": "keep", "name": "application_software_id", "firmware": True},  # StdQueries.UDS_VERSION (Tesla 0.9.7 / Tinkla)
    0xF182: {"action": "keep", "name": "application_data_id", "firmware": True},
    0xF183: {"action": "keep", "name": "boot_software_fingerprint", "firmware": True},
    0xF184: {"action": "keep", "name": "application_software_fingerprint", "firmware": True},
    0xF185: {"action": "keep", "name": "application_data_fingerprint", "firmware": True},
    0xF186: {"action": "keep", "name": "active_diagnostic_session", "firmware": False},
    # Part numbers, manufacturer / supplier SW + HW
    0xF187: {"action": "keep", "name": "spare_part_number", "firmware": True},
    0xF188: {"action": "keep", "name": "manufacturer_software_number", "firmware": True},  # StdQueries.MANUFACTURER_SOFTWARE_VERSION
    0xF189: {"action": "keep", "name": "manufacturer_software_version", "firmware": True},
    0xF18A: {"action": "keep", "name": "system_supplier_identifier", "firmware": False, "inspect_payload": True},
    0xF18B: {"action": "round_date", "name": "manufacturing_date"},
    0xF18C: {"action": "drop", "name": "ecu_serial_number", "reason": "serial"},
    0xF18D: {"action": "keep", "name": "supported_functional_units", "firmware": False},
    0xF18E: {"action": "keep", "name": "kit_assembly_part_number", "firmware": True},
    0xF190: {"action": "drop", "name": "vin", "reason": "vin"},
    0xF191: {"action": "keep", "name": "manufacturer_hardware_number", "firmware": True},
    0xF192: {"action": "keep", "name": "supplier_hardware_number", "firmware": True},
    0xF193: {"action": "keep", "name": "supplier_hardware_version", "firmware": True},
    0xF194: {"action": "keep", "name": "supplier_software_number", "firmware": True},
    0xF195: {"action": "keep", "name": "supplier_software_version", "firmware": True},  # StdQueries.SUPPLIER_SOFTWARE_VERSION (Tesla 0.9.7 + 0.11.2)
    0xF196: {"action": "keep", "name": "type_approval_number", "firmware": False, "inspect_payload": True},
    0xF197: {"action": "keep", "name": "system_name_or_engine_type", "firmware": False, "inspect_payload": True},
    0xF198: {"action": "drop", "name": "repair_shop_or_tester_serial", "reason": "serial"},
    0xF199: {"action": "round_date", "name": "programming_date"},
    0xF19A: {"action": "drop", "name": "calibration_shop_or_equipment_serial", "reason": "serial"},
    0xF19B: {"action": "round_date", "name": "calibration_date"},
    0xF19C: {"action": "keep", "name": "calibration_equipment_software_number", "firmware": True},
    0xF19D: {"action": "round_date", "name": "ecu_installation_date"},
    0xF19E: {"action": "keep", "name": "odx_file", "firmware": False, "inspect_payload": True},
    # 0xF1A0-ish OEM application identifier (kept as firmware; not a wide F1A0-F1FF sweep)
    0xF1A0: {"action": "keep", "name": "oem_application_identifier", "firmware": True},
    # Promoted from AP1 route review (stable Tesla part numbers / OEM versions).
    # Not ISO 14229; not in openpilot Tesla fw_query (which uses F181 / F195).
    0xF108: {"action": "keep", "name": "oem_part_or_software", "firmware": True},
    0xF124: {"action": "keep", "name": "oem_part_or_software", "firmware": True},
    0xF125: {"action": "keep", "name": "oem_part_or_software", "firmware": True},
    0x0F04: {"action": "keep", "name": "oem_version", "firmware": True},
    0xF151: {"action": "keep", "name": "oem_version", "firmware": True},
    0xFD0F: {"action": "keep", "name": "oem_software_id", "firmware": True},
}

# Serial / VIN DIDs used by the output self-check (must be zero in the result).
UDS_SERIAL_DIDS = frozenset(
    did for did, rec in UDS_DID_TABLE.items() if rec.get("reason") in ("serial", "vin")
)
UDS_VIN_DIDS = frozenset(
    did for did, rec in UDS_DID_TABLE.items() if rec.get("reason") == "vin"
)

# Session / tester / DTC, no identifier payload. Responses are request + 0x40.
UDS_KEEP_SIDS = frozenset({
    0x10, 0x50,  # DiagnosticSessionControl
    0x11, 0x51,  # ECUReset
    0x14, 0x54,  # ClearDiagnosticInformation
    0x19, 0x59,  # ReadDTCInformation
    0x3E, 0x7E,  # TesterPresent
    0x22,        # ReadDataByIdentifier request (0x62 classified by DID)
    0x7F,        # Negative response
})
# Services that can carry or request PII / secrets. Drop by default.
UDS_DROP_SIDS = frozenset({
    0x27, 0x67,  # SecurityAccess (seed/key)
    0x2E, 0x6E,  # WriteDataByIdentifier
    0x23, 0x63,  # ReadMemoryByAddress
    0x3D, 0x7D,  # WriteMemoryByAddress
    0x2C, 0x6C,  # DynamicallyDefineDataIdentifier
    0x2F, 0x6F,  # InputOutputControlByIdentifier
    0x31, 0x71,  # RoutineControl
    0x34, 0x74, 0x35, 0x75, 0x36, 0x76, 0x37, 0x77,  # download / transfer
})

# SIDs that start a real UDS / OBD / KWP PDU. Do not use a wide 0x10-0x7F
# sweep: periodic CAN in 0x600-0x7FF often starts with those bytes.
UDS_PDU_SIDS = frozenset({
    0x10, 0x50, 0x11, 0x51, 0x14, 0x54, 0x19, 0x59,
    0x22, 0x62, 0x2E, 0x6E, 0x23, 0x63, 0x3D, 0x7D,
    0x27, 0x67, 0x28, 0x68, 0x2F, 0x6F, 0x31, 0x71,
    0x2C, 0x6C, 0x3E, 0x7E, 0x7F,
    0x1A, 0x5A,
})
# OBD modes (including Mode 09 / 0x49) only on standard OBD addresses.
OBD_PDU_SIDS = frozenset({
    0x01, 0x02, 0x03, 0x04, 0x06, 0x07, 0x08, 0x09, 0x0A,
    0x41, 0x42, 0x43, 0x44, 0x46, 0x47, 0x48, 0x49, 0x4A,
})


def is_uds_pdu(pdu: bytes, addr: Optional[int] = None) -> bool:
    if not pdu:
        return False
    sid = pdu[0]
    if sid in OBD_PDU_SIDS:
        if addr is None:
            return False
        a = int(addr) & 0xFFF
        return 0x7E0 <= a <= 0x7EF or a == 0x7DF
    return sid in UDS_PDU_SIDS


# Tesla fw_query addresses from openpilot 0.9.7 / Tinkla tesla values.py.
# 0.11.2 queries F195 on bus 0; Pre-AP uses F181 (+ F195 on EPS) with these
# request addresses and rx_offset 0x08 (EPS) or 0x10 (adas / iBooster / radar).
# Pre-AP panda also allows a narrow F190 read on radar request 0x641, that
# response is dropped by the DID table, not by address.
TESLA_ECU_BY_REQUEST = {
    0x730: {"ecu": "eps", "rx_offset": 0x08},
    0x649: {"ecu": "adas", "rx_offset": 0x10},
    0x64D: {"ecu": "electricBrakeBooster", "rx_offset": 0x10},
    0x64d: {"ecu": "electricBrakeBooster", "rx_offset": 0x10},
    0x671: {"ecu": "fwdRadar", "rx_offset": 0x10},
    0x641: {"ecu": "fwdRadar", "rx_offset": 0x10},  # Pre-AP radar UDS (F190 allow in panda)
}

VIN_RE = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])")
_SERIAL_MARK_RE = re.compile(
    r"(?:S/?N|SER(?:IAL)?(?:\s*(?:NO|NUM|NUMBER|#))?)[:#\s-]*[A-Z0-9]{6,}",
    re.I,
)


def is_uds_addr(addr: int) -> bool:
    a = int(addr) & 0xFFFFFFFF
    return UDS_RANGE[0] <= a <= UDS_RANGE[1]


def looks_like_vin_token(tok: str) -> bool:
    letters = sum(c.isalpha() for c in tok)
    digits = sum(c.isdigit() for c in tok)
    return letters >= 2 and digits >= 3 and "I" not in tok and "O" not in tok and "Q" not in tok


def _is_vin_token(tok: str) -> bool:
    return bool(tok) and len(tok) == 17 and looks_like_vin_token(tok) and bool(VIN_RE.fullmatch(tok))


def payload_has_vin(data: bytes, extra_vins: Optional[list[str]] = None) -> bool:
    """True if `data` contains a 17-char VIN token (binary-adjacent included)."""
    if not data:
        return False
    if extra_vins:
        for v in extra_vins:
            if not v:
                continue
            b = v.encode("ascii", "ignore") if isinstance(v, str) else v
            if b and len(b) >= 11 and b in data:
                return True
    # Slide a 17-byte window so a VIN glued to a binary DID/SID byte still matches.
    # (Word-boundary regex fails when the previous byte is an ASCII digit/letter.)
    for i in range(0, len(data) - 16):
        chunk = data[i:i + 17]
        if any(b < 0x20 or b > 0x7E for b in chunk):
            continue
        tok = chunk.decode("ascii", "ignore")
        if _is_vin_token(tok):
            return True
    return False


def payload_has_serial_token(data: bytes) -> bool:
    """True when a system-name / identifier payload looks like a serial, not a part name."""
    if payload_has_vin(data):
        return True
    raw = data.strip(b"\x00 ")
    if not raw:
        return False
    try:
        text = raw.decode("ascii")
    except Exception:
        return False
    if _SERIAL_MARK_RE.search(text):
        return True
    compact = "".join(ch for ch in text if ch.isalnum())
    # Long run of hex often is an ECU serial, not a firmware label.
    if len(compact) >= 8 and all(c in "0123456789abcdefABCDEF" for c in compact):
        if sum(c.isdigit() for c in compact) >= 4:
            return True
    return False


def _bcd_nibble(b: int) -> Optional[int]:
    hi, lo = (b >> 4) & 0xF, b & 0xF
    if hi > 9 or lo > 9:
        return None
    return hi * 10 + lo


def _valid_year_month(year: int, month: int) -> bool:
    return 1980 <= year <= 2099 and 1 <= month <= 12


def _zero_day_ascii(s: str, year: int, month: int, style: str) -> str:
    if style == "yyyymmdd":
        return "%04d%02d00" % (year, month)
    if style == "yymmdd":
        return "%02d%02d00" % (year % 100, month)
    if style == "yyyy-mm-dd":
        return "%04d-%02d-00" % (year, month)
    if style == "yyyy.mm.dd":
        return "%04d.%02d.00" % (year, month)
    if style == "yyyy/mm/dd":
        return "%04d/%02d/00" % (year, month)
    return "%04d%02d00" % (year, month)


_PAD_BYTES = frozenset((0x00, 0xFF, 0xAA, 0xCC, 0x20))


def _is_trailing_pad(data: bytes, start: int) -> bool:
    return start <= len(data) and all(b in _PAD_BYTES for b in data[start:])


def round_date_payload(data: bytes) -> Optional[bytes]:
    """Round a date DID payload to year-month (day zeroed). None if undecodable."""
    if not data:
        return None
    # ASCII (allow trailing padding). Do not rstrip 0x00 before binary attempts:
    # a already-rounded BCD date ends in 0x00 for the day.
    core = data.rstrip(bytes(_PAD_BYTES))
    try:
        text = core.decode("ascii")
    except Exception:
        text = None
    if text is not None:
        s = text.strip()
        m = re.fullmatch(r"(\d{4})([./-])(\d{2})\2(\d{2})", s)
        if m:
            year, month = int(m.group(1)), int(m.group(3))
            if _valid_year_month(year, month) and 0 <= int(m.group(4)) <= 31:
                sep = m.group(2)
                style = {"-": "yyyy-mm-dd", ".": "yyyy.mm.dd", "/": "yyyy/mm/dd"}[sep]
                out = _zero_day_ascii(s, year, month, style).encode("ascii")
                return out + data[len(out):] if len(data) >= len(out) else out.ljust(len(data), b"\x00")
        if re.fullmatch(r"\d{8}", s):
            year, month, day = int(s[0:4]), int(s[4:6]), int(s[6:8])
            if _valid_year_month(year, month) and 0 <= day <= 31:
                out = _zero_day_ascii(s, year, month, "yyyymmdd").encode("ascii")
                return out + data[len(out):] if len(data) >= len(out) else out
        if re.fullmatch(r"\d{6}", s):
            yyyy, mm = int(s[0:4]), int(s[4:6])
            if _valid_year_month(yyyy, mm):
                return data  # already year-month
            year, month, day = 2000 + int(s[0:2]), int(s[2:4]), int(s[4:6])
            if year < 1980:
                year = 1900 + int(s[0:2])
            if _valid_year_month(year, month) and 0 <= day <= 31:
                out = _zero_day_ascii(s, year, month, "yymmdd").encode("ascii")
                return out + data[len(out):] if len(data) >= len(out) else out

    # Binary: only when the payload is exactly 3 or 4 significant bytes
    # (optional trailing pad). Prefer 4-byte forms so a zeroed day is not
    # misread as a 3-byte date.
    if len(data) >= 4 and _is_trailing_pad(data, 4):
        y1, y2, mo, da = (_bcd_nibble(data[0]), _bcd_nibble(data[1]), _bcd_nibble(data[2]), _bcd_nibble(data[3]))
        if None not in (y1, y2, mo) and da is not None and 0 <= da <= 31:
            year = y1 * 100 + y2
            if _valid_year_month(year, mo):
                out = bytearray(data)
                out[3] = 0x00
                return bytes(out)
        year = (data[0] << 8) | data[1]
        mo, da = data[2], data[3]
        if _valid_year_month(year, mo) and 0 <= da <= 31:
            out = bytearray(data)
            out[3] = 0x00
            return bytes(out)
    if len(data) >= 3 and _is_trailing_pad(data, 3) and not (len(data) >= 4 and not _is_trailing_pad(data, 4)):
        # 3-byte BCD YY MM DD only when there is no 4th significant byte.
        yy, mo, da = _bcd_nibble(data[0]), _bcd_nibble(data[1]), _bcd_nibble(data[2])
        if None not in (yy, mo) and da is not None and 0 <= da <= 31:
            year = 2000 + yy if (2000 + yy) >= 1980 else 1900 + yy
            if _valid_year_month(year, mo):
                out = bytearray(data)
                out[2] = 0x00
                return bytes(out)
    return None


def decode_identifier_text(data: bytes) -> str:
    raw = data.strip(b"\x00 ")
    if not raw:
        return ""
    try:
        text = raw.decode("ascii")
    except Exception:
        return raw.hex()
    if all(32 <= ord(c) < 127 for c in text):
        return text.strip()
    return raw.hex()


def did_label(did: int) -> str:
    rec = UDS_DID_TABLE.get(did)
    name = rec["name"] if rec else "unknown"
    return "0x%04X:%s" % (did, name)


def lookup_ecu(addr: int, bus: int, request_addr: Optional[int] = None) -> tuple[str, int, Optional[int]]:
    """Return (ecu, address, subaddress). address is the request address when known."""
    req = request_addr if request_addr is not None else addr
    meta = TESLA_ECU_BY_REQUEST.get(req) or TESLA_ECU_BY_REQUEST.get(addr)
    if meta and addr in TESLA_ECU_BY_REQUEST:
        return meta["ecu"], addr, None
    if request_addr is not None and request_addr in TESLA_ECU_BY_REQUEST:
        return TESLA_ECU_BY_REQUEST[request_addr]["ecu"], request_addr, None
    for a, rec in TESLA_ECU_BY_REQUEST.items():
        if addr == a + rec["rx_offset"]:
            return rec["ecu"], a, None
    if 0x7E0 <= addr <= 0x7E7:
        return "obd", addr, None
    if 0x7E8 <= addr <= 0x7EF:
        return "obd", addr - 8, None
    return "unknown", req, None


# ---------------------------------------------------------------------------
# ISO-TP
# ---------------------------------------------------------------------------

def isotp_segment(pdu: bytes, frame_len: int = 8, pad: int = 0x00) -> list[bytes]:
    frame_len = max(8, int(frame_len) or 8)
    if len(pdu) <= frame_len - 1:
        fr = bytes([len(pdu) & 0x0F]) + pdu
        if len(fr) < frame_len:
            fr = fr + bytes([pad] * (frame_len - len(fr)))
        return [fr]
    length = len(pdu)
    if length > 4095:
        length = 4095
        pdu = pdu[:4095]
    ff_n = frame_len - 2
    frames = [bytes([0x10 | ((length >> 8) & 0x0F), length & 0xFF]) + pdu[:ff_n]]
    rest = pdu[ff_n:]
    sn = 1
    cf_n = frame_len - 1
    while rest:
        chunk = rest[:cf_n]
        fr = bytes([0x20 | (sn & 0x0F)]) + chunk
        if len(fr) < frame_len:
            fr = fr + bytes([pad] * (frame_len - len(fr)))
        frames.append(fr)
        rest = rest[cf_n:]
        sn = (sn + 1) & 0x0F
    return frames


def _pci_type(dat: bytes) -> Optional[int]:
    if not dat:
        return None
    return (dat[0] >> 4) & 0xF


def reassemble_group(frames: list[dict]) -> list[dict]:
    """Reassemble ISO-TP on one (origin, bus, addr) stream.

    Yields message dicts: {seqs, pdu, kind, frame_len, pad, complete}.
    kind is 'sf'|'ffcf'|'fc'|'raw'.
    """
    out: list[dict] = []
    buf: Optional[dict] = None

    def flush_incomplete():
        nonlocal buf
        if buf is not None:
            out.append({
                "seqs": list(buf["seqs"]),
                "pdu": bytes(buf["data"]),
                "kind": "ffcf",
                "frame_len": buf["frame_len"],
                "pad": buf.get("pad", 0),
                "complete": False,
            })
            buf = None

    for fr in frames:
        dat = fr["dat"]
        if not dat:
            out.append({"seqs": [fr["seq"]], "pdu": b"", "kind": "raw", "frame_len": 8, "pad": 0, "complete": False})
            continue
        pci = _pci_type(dat)
        if pci == 3:  # Flow Control, no payload
            flush_incomplete()
            out.append({"seqs": [fr["seq"]], "pdu": dat, "kind": "fc", "frame_len": len(dat), "pad": 0, "complete": True})
            continue
        if pci == 0:  # Single Frame
            flush_incomplete()
            length = dat[0] & 0x0F
            pdu = bytes(dat[1:1 + length]) if length <= len(dat) - 1 else bytes(dat[1:])
            pad = dat[-1] if len(dat) > 1 + length else 0
            complete = length <= len(dat) - 1
            out.append({"seqs": [fr["seq"]], "pdu": pdu, "kind": "sf", "frame_len": len(dat), "pad": pad, "complete": complete})
            continue
        if pci == 1:  # First Frame
            flush_incomplete()
            if len(dat) < 2:
                out.append({"seqs": [fr["seq"]], "pdu": dat, "kind": "raw", "frame_len": len(dat), "pad": 0, "complete": False})
                continue
            length = ((dat[0] & 0x0F) << 8) | dat[1]
            data = bytearray(dat[2:])
            pad = 0
            if length <= len(data) and length > 0:
                out.append({"seqs": [fr["seq"]], "pdu": bytes(data[:length]), "kind": "ffcf", "frame_len": len(dat), "pad": pad, "complete": True})
            else:
                buf = {"expected": length, "data": data, "sn": 1, "seqs": [fr["seq"]], "frame_len": len(dat), "pad": pad}
            continue
        if pci == 2:  # Consecutive Frame
            if buf is None:
                out.append({"seqs": [fr["seq"]], "pdu": dat, "kind": "raw", "frame_len": len(dat), "pad": 0, "complete": False})
                continue
            sn = dat[0] & 0x0F
            if sn != buf["sn"]:
                flush_incomplete()
                out.append({"seqs": [fr["seq"]], "pdu": dat, "kind": "raw", "frame_len": len(dat), "pad": 0, "complete": False})
                continue
            buf["data"].extend(dat[1:])
            buf["seqs"].append(fr["seq"])
            buf["sn"] = (sn + 1) & 0x0F
            if buf["expected"] and len(buf["data"]) >= buf["expected"]:
                pdu = bytes(buf["data"][:buf["expected"]])
                out.append({"seqs": list(buf["seqs"]), "pdu": pdu, "kind": "ffcf", "frame_len": buf["frame_len"], "pad": buf.get("pad", 0), "complete": True})
                buf = None
            continue
        flush_incomplete()
        out.append({"seqs": [fr["seq"]], "pdu": dat, "kind": "raw", "frame_len": len(dat), "pad": 0, "complete": False})
    flush_incomplete()
    return out


# ---------------------------------------------------------------------------
# PDU decision
# ---------------------------------------------------------------------------

def decide_pdu(pdu: bytes, extra_vins: Optional[list[str]] = None) -> dict[str, Any]:
    """Classify one reassembled UDS PDU. Never returns VIN/serial data."""
    if not pdu:
        return {"action": "drop", "reason": "empty", "did": None, "sid": None, "pdu_out": None}
    sid = pdu[0]
    if payload_has_vin(pdu, extra_vins):
        did = None
        if sid in (0x62, 0x6E) and len(pdu) >= 3:
            did = (pdu[1] << 8) | pdu[2]
        elif sid == 0x22 and len(pdu) >= 3:
            did = (pdu[1] << 8) | pdu[2]
        return {"action": "drop", "reason": "vin_payload", "did": did, "sid": sid, "pdu_out": None}

    if sid == 0x7F:
        return {"action": "keep", "reason": "negative_response", "did": None, "sid": sid, "pdu_out": pdu}

    if sid in UDS_DROP_SIDS:
        return {"action": "drop", "reason": "sid_0x%02X" % sid, "did": None, "sid": sid, "pdu_out": None}

    if sid in (0x10, 0x50, 0x11, 0x51, 0x14, 0x54, 0x19, 0x59, 0x3E, 0x7E):
        return {"action": "keep", "reason": "session_or_tester", "did": None, "sid": sid, "pdu_out": pdu}

    if sid == 0x22:
        # ReadDataByIdentifier request, no data payload of interest; keep.
        did = (pdu[1] << 8) | pdu[2] if len(pdu) >= 3 else None
        return {"action": "keep", "reason": "rdbi_request", "did": did, "sid": sid, "pdu_out": pdu}

    # OBD-II Mode 09 (request 0x09, positive 0x49)
    if sid in (0x09, 0x49):
        pid = pdu[1] if len(pdu) >= 2 else None
        if pid == 0x02:  # VIN
            return {"action": "drop", "reason": "obd_vin", "did": 0x0902, "sid": sid, "pdu_out": None}
        if pid in (0x04, 0x06, 0x08, 0x0A):  # CALID / CVN / IUPR / ECUNAME
            data = pdu[2:]
            if payload_has_vin(data, extra_vins) or (pid == 0x0A and payload_has_serial_token(data)):
                return {"action": "drop", "reason": "obd_pii", "did": 0x0900 + pid, "sid": sid, "pdu_out": None}
            return {"action": "keep", "reason": "obd_calid", "did": 0x0900 + pid, "sid": sid, "pdu_out": pdu, "firmware": pid in (0x04, 0x06)}
        return {"action": "drop", "reason": "obd_unknown", "did": (0x0900 + pid) if pid is not None else None, "sid": sid, "pdu_out": None}

    # KWP ReadEcuIdentification
    if sid in (0x1A, 0x5A):
        rec_id = pdu[1] if len(pdu) >= 2 else None
        if rec_id == 0x90:
            return {"action": "drop", "reason": "kwp_vin", "did": 0x1A90, "sid": sid, "pdu_out": None}
        return {"action": "drop", "reason": "kwp_unknown", "did": rec_id, "sid": sid, "pdu_out": None}

    if sid == 0x62:
        if len(pdu) < 3:
            return {"action": "drop", "reason": "short_rdbi_response", "did": None, "sid": sid, "pdu_out": None}
        did = (pdu[1] << 8) | pdu[2]
        data = pdu[3:]
        rec = UDS_DID_TABLE.get(did)
        if rec is None:
            return {"action": "drop", "reason": "unknown_did", "did": did, "sid": sid, "pdu_out": None}
        if rec["action"] == "drop":
            return {"action": "drop", "reason": rec.get("reason") or "did_drop", "did": did, "sid": sid, "pdu_out": None}
        if rec.get("inspect_payload") and payload_has_serial_token(data):
            return {"action": "drop", "reason": "serial_in_payload", "did": did, "sid": sid, "pdu_out": None}
        if rec["action"] == "round_date":
            rounded = round_date_payload(data)
            if rounded is None:
                return {"action": "drop", "reason": "date_undecodable", "did": did, "sid": sid, "pdu_out": None}
            return {
                "action": "replace" if rounded != data else "keep",
                "reason": "date_rounded" if rounded != data else "date_already_month",
                "did": did,
                "sid": sid,
                "pdu_out": bytes([0x62, (did >> 8) & 0xFF, did & 0xFF]) + rounded,
                "date_rounded": True,
            }
        # keep
        return {
            "action": "keep",
            "reason": "did_keep",
            "did": did,
            "sid": sid,
            "pdu_out": pdu,
            "firmware": bool(rec.get("firmware")),
            "did_name": rec["name"],
        }

    # Anything else: drop by default and count under sid
    return {"action": "drop", "reason": "unknown_sid_0x%02X" % sid, "did": None, "sid": sid, "pdu_out": None}


def _empty_stats() -> dict[str, Any]:
    return {
        "messages_seen": 0,
        "messages_kept": 0,
        "messages_replaced": 0,
        "messages_dropped": 0,
        "incomplete_isotp": 0,
        "non_uds_in_range": 0,
        "flow_control_kept": 0,
        "did_kept": Counter(),
        "did_dropped": Counter(),
        "did_dates_rounded": Counter(),
        "did_dates_undecodable": Counter(),
        "dropped_by_reason": Counter(),
        "vin_payloads_dropped": 0,
        "frames_in": 0,
        "frames_kept": 0,
        "frames_dropped": 0,
        "frames_replaced": 0,
    }


def process_uds_frames(frames: list[dict], extra_vins: Optional[list[str]] = None) -> dict[str, Any]:
    """Classify every UDS frame. `frames` must be in log order with unique `seq`.

    Each frame dict needs: seq, origin, t, addr, src, dat (bytes).
    bus is src % 128 when not provided.
    """
    stats = _empty_stats()
    stats["frames_in"] = len(frames)
    by_seq: dict[int, dict[str, Any]] = {}
    firmware_list: list[dict[str, Any]] = []
    seen_fw: set[tuple] = set()
    # last 0x22 request address per (origin_bus_pair key) for rx_offset pairing
    last_request: dict[tuple, int] = {}  # (bus, origin) wait: (bus, req_addr) -> present

    groups: dict[tuple, list] = defaultdict(list)
    for fr in frames:
        bus = int(fr.get("bus", int(fr["src"]) % 128))
        key = (fr.get("origin"), bus, int(fr["addr"]))
        groups[key].append(fr)

    # First pass over requests so pairing works regardless of group order
    for fr in frames:
        dat = fr["dat"]
        if dat and (dat[0] >> 4) == 0 and len(dat) >= 4:
            length = dat[0] & 0x0F
            pdu = dat[1:1 + length]
            if pdu and pdu[0] == 0x22:
                bus = int(fr.get("bus", int(fr["src"]) % 128))
                last_request[(bus, int(fr["addr"]))] = int(fr["addr"])

    def request_addr_for(bus: int, addr: int) -> Optional[int]:
        for off in (0x08, 0x10):
            if (bus, addr - off) in last_request:
                return addr - off
        if addr in TESLA_ECU_BY_REQUEST:
            return addr
        for a, rec in TESLA_ECU_BY_REQUEST.items():
            if addr == a + rec["rx_offset"]:
                return a
        return None

    for key, gframes in groups.items():
        origin, bus, addr = key
        messages = reassemble_group(gframes)
        for msg in messages:
            stats["messages_seen"] += 1
            seqs = msg["seqs"]
            if msg["kind"] == "fc":
                for s in seqs:
                    by_seq[s] = {"action": "keep", "reason": "flow_control"}
                stats["flow_control_kept"] += 1
                stats["messages_kept"] += 1
                stats["frames_kept"] += len(seqs)
                continue
            # Periodic (non-UDS) CAN in 0x600-0x7FF is not ISO-TP. Drop and
            # count separately; do not call it incomplete ISO-TP.
            if msg["kind"] == "raw" or not is_uds_pdu(msg.get("pdu") or b"", addr):
                stats["non_uds_in_range"] += 1
                stats["messages_dropped"] += 1
                stats["dropped_by_reason"]["non_uds_in_range"] += 1
                for s in seqs:
                    by_seq[s] = {"action": "drop", "reason": "non_uds_in_range"}
                stats["frames_dropped"] += len(seqs)
                continue
            if not msg["complete"]:
                # A legal ISO-TP single frame cannot be "incomplete" (length
                # must fit the DLC). Those are periodic CAN, not missing CFs.
                if msg["kind"] != "ffcf":
                    stats["non_uds_in_range"] += 1
                    stats["messages_dropped"] += 1
                    stats["dropped_by_reason"]["non_uds_in_range"] += 1
                    for s in seqs:
                        by_seq[s] = {"action": "drop", "reason": "non_uds_in_range"}
                    stats["frames_dropped"] += len(seqs)
                    continue
                stats["incomplete_isotp"] += 1
                stats["messages_dropped"] += 1
                stats["dropped_by_reason"]["incomplete_isotp"] += 1
                for s in seqs:
                    by_seq[s] = {"action": "drop", "reason": "incomplete_isotp"}
                stats["frames_dropped"] += len(seqs)
                continue
            dec = decide_pdu(msg["pdu"], extra_vins)
            did = dec.get("did")
            did_key = ("0x%04X" % did) if isinstance(did, int) else "none"

            if dec["action"] == "drop":
                stats["messages_dropped"] += 1
                stats["dropped_by_reason"][dec["reason"]] += 1
                if dec["reason"] in ("vin_payload", "vin", "obd_vin", "kwp_vin"):
                    stats["vin_payloads_dropped"] += 1
                if dec["reason"] == "date_undecodable" and isinstance(did, int):
                    stats["did_dates_undecodable"][did_key] += 1
                if isinstance(did, int):
                    stats["did_dropped"][did_key] += 1
                elif dec["reason"].startswith("unknown_sid") or dec["reason"].startswith("sid_"):
                    stats["did_dropped"]["sid:%s" % dec["reason"]] += 1
                for s in seqs:
                    by_seq[s] = {"action": "drop", "reason": dec["reason"], "did": did, "sid": dec.get("sid")}
                stats["frames_dropped"] += len(seqs)
                continue

            # keep or replace
            pdu_out = dec.get("pdu_out") or msg["pdu"]
            changed = dec["action"] == "replace" or pdu_out != msg["pdu"]
            if changed:
                new_frames = isotp_segment(pdu_out, frame_len=msg.get("frame_len") or 8, pad=msg.get("pad") or 0)
                stats["messages_replaced"] += 1
                # Map new frames onto original seqs; extras hang off the last seq.
                for i, s in enumerate(seqs):
                    if i < len(new_frames):
                        if i == len(seqs) - 1 and len(new_frames) > len(seqs):
                            by_seq[s] = {
                                "action": "replace",
                                "dat": new_frames[i],
                                "extra": new_frames[len(seqs):],
                                "reason": dec["reason"],
                                "did": did,
                                "sid": dec.get("sid"),
                            }
                        else:
                            by_seq[s] = {
                                "action": "replace",
                                "dat": new_frames[i],
                                "reason": dec["reason"],
                                "did": did,
                                "sid": dec.get("sid"),
                            }
                    else:
                        by_seq[s] = {"action": "drop", "reason": "replaced_shorter"}
                if len(new_frames) <= len(seqs):
                    stats["frames_replaced"] += len(new_frames)
                    stats["frames_dropped"] += max(0, len(seqs) - len(new_frames))
                else:
                    stats["frames_replaced"] += len(seqs)
                    stats["frames_kept"] += len(new_frames) - len(seqs)  # extras counted as kept net
            else:
                stats["messages_kept"] += 1
                for s in seqs:
                    by_seq[s] = {
                        "action": "keep",
                        "reason": dec["reason"],
                        "did": did,
                        "sid": dec.get("sid"),
                        "annotation": {
                            "sid": dec.get("sid"),
                            "did": did_key if did is not None else None,
                            "reason": dec["reason"],
                        },
                    }
                stats["frames_kept"] += len(seqs)

            if dec.get("date_rounded") and isinstance(did, int):
                stats["did_dates_rounded"][did_key] += 1
            if isinstance(did, int) and dec["action"] in ("keep", "replace") and dec["reason"] != "rdbi_request":
                if dec.get("date_rounded") or dec["reason"] in ("did_keep", "date_already_month", "obd_calid"):
                    stats["did_kept"][did_key] += 1
            elif dec["reason"] == "rdbi_request" and isinstance(did, int):
                # Requests are kept but counted separately so DID review is about replies.
                stats["did_kept"]["request:" + did_key] += 1

            if dec.get("firmware") and isinstance(did, int) and pdu_out and len(pdu_out) >= 3:
                version = decode_identifier_text(pdu_out[3:])
                vinish = payload_has_vin(pdu_out[3:], extra_vins) or (len(version) == 17 and looks_like_vin_token(version))
                if version and not vinish:
                    req_a = request_addr_for(bus, addr)
                    ecu, address, sub = lookup_ecu(addr, bus, req_a)
                    rec = (ecu, address, sub, did, version)
                    if rec not in seen_fw:
                        seen_fw.add(rec)
                        firmware_list.append({
                            "ecu": ecu,
                            "address": address,
                            "subaddress": sub,
                            "version": version,
                            "did": "0x%04X" % did,
                            "did_name": UDS_DID_TABLE.get(did, {}).get("name", "unknown"),
                            "bus": bus,
                        })

    # Any frame never assigned (shouldn't happen) is dropped conservatively.
    for fr in frames:
        if fr["seq"] not in by_seq:
            by_seq[fr["seq"]] = {"action": "drop", "reason": "unassigned"}
            stats["frames_dropped"] += 1
            stats["dropped_by_reason"]["unassigned"] += 1

    def _ctr(c: Counter) -> dict[str, int]:
        return dict(sorted(c.items(), key=lambda kv: kv[0]))

    return {
        "by_seq": by_seq,
        "stats": {
            **{k: v for k, v in stats.items() if not isinstance(v, Counter)},
            "did_kept": _ctr(stats["did_kept"]),
            "did_dropped": _ctr(stats["did_dropped"]),
            "did_dates_rounded": _ctr(stats["did_dates_rounded"]),
            "did_dates_undecodable": _ctr(stats["did_dates_undecodable"]),
            "dropped_by_reason": _ctr(stats["dropped_by_reason"]),
        },
        "firmware_list": firmware_list,
    }


def check_output_uds_pii(frames: list[dict], extra_vins: Optional[list[str]] = None) -> dict[str, int]:
    """Self-check remaining UDS frames: VIN regex and serial/VIN DIDs must be 0."""
    hits: Counter = Counter()
    groups: dict[tuple, list] = defaultdict(list)
    for fr in frames:
        bus = int(fr.get("bus", int(fr["src"]) % 128))
        groups[(fr.get("origin"), bus, int(fr["addr"]))].append(fr)
    for _key, gframes in groups.items():
        for msg in reassemble_group(gframes):
            pdu = msg["pdu"] or b""
            if payload_has_vin(pdu, extra_vins):
                hits["uds_vin_payload"] += 1
            if not msg["complete"] or msg["kind"] == "fc":
                continue
            if not pdu:
                continue
            sid = pdu[0]
            if sid == 0x62 and len(pdu) >= 3:
                did = (pdu[1] << 8) | pdu[2]
                if did in UDS_VIN_DIDS:
                    hits["uds_vin_did"] += 1
                if did in UDS_SERIAL_DIDS:
                    hits["uds_serial_did"] += 1
            if sid in (0x09, 0x49) and len(pdu) >= 2 and pdu[1] == 0x02:
                hits["uds_obd_vin"] += 1
            if sid in (0x1A, 0x5A) and len(pdu) >= 2 and pdu[1] == 0x90:
                hits["uds_kwp_vin"] += 1
    return dict(hits)
