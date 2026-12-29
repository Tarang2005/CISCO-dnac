"""Parsers for Cisco IOS-XE `show` command output.

Used by both the simulator and real Cisco DNA Center / SSH lab devices so
counter, error, rate and CPU extraction work identically everywhere.
"""
from __future__ import annotations

import re

_HDR_RE = re.compile(
    r"^(\S+) is (administratively down|up|down), line protocol is (up|down)(?: \(([^)]+)\))?",
    re.I,
)
_DESC_RE = re.compile(r"^\s*Description:\s*(.+)$", re.I)
_BW_RE = re.compile(r"BW\s+(\d+)\s*Kbit", re.I)
_DUP_SPD_RE = re.compile(r"^\s*(Full-duplex|Half-duplex|Auto-duplex),\s*(\d+Mb/s|Auto-speed)", re.I)
_OUT_DROP_RE = re.compile(r"Total output drops:\s*(\d+)", re.I)
_IN_RATE_RE = re.compile(r"input rate\s+(\d+)\s+bits/sec,\s+(\d+)\s+packets/sec", re.I)
_OUT_RATE_RE = re.compile(r"output rate\s+(\d+)\s+bits/sec,\s+(\d+)\s+packets/sec", re.I)
_PKTS_IN_RE = re.compile(r"(\d+)\s+packets input,\s+(\d+)\s+bytes", re.I)
_RUNTS_RE = re.compile(r"(\d+)\s+runts", re.I)
_IN_ERR_RE = re.compile(r"(\d+)\s+input errors,\s+(\d+)\s+CRC", re.I)
_PKTS_OUT_RE = re.compile(r"(\d+)\s+packets output,\s+(\d+)\s+bytes", re.I)
_OUT_ERR_RE = re.compile(r"(\d+)\s+output errors,\s+(\d+)\s+collisions,\s+(\d+)\s+interface resets", re.I)
_LATE_COL_RE = re.compile(r"(\d+)\s+late collision", re.I)

_CPU_HDR_RE = re.compile(
    r"CPU utilization for five seconds:\s*(\d+)%(?:/(\d+)%)?;\s*one minute:\s*(\d+)%;\s*five minutes:\s*(\d+)%",
    re.I,
)
_CPU_ROW_RE = re.compile(
    r"^\s*(\d+)\s+\d+\s+\d+\s+\d+\s+([\d.]+)%\s+([\d.]+)%\s+([\d.]+)%\s+\d+\s+(.+?)\s*$"
)


def parse_show_interfaces(text: str) -> dict[str, dict]:
    interfaces: dict[str, dict] = {}
    cur: dict | None = None
    for line in text.splitlines():
        m = _HDR_RE.match(line)
        if m:
            name, st, proto, reason = m.groups()
            st_low = st.lower()
            cur = {
                "name": name,
                "observed": [],
                "admin_status": "DOWN" if "administratively" in st_low else "UP",
                "oper_status": "up" if (st_low == "up" and proto.lower() == "up") else "down",
                "status_reason": (reason or ("disabled" if "administratively" in st_low else st_low)).lower(),
                "description": "",
                "bw_kbps": 1_000_000,
                "duplex": "auto",
                "speed_mbps": 1000,
                "in_bps": 0,
                "in_pps": 0,
                "out_bps": 0,
                "out_pps": 0,
                "util_pct": 0.0,
                "in_pkts": 0,
                "in_bytes": 0,
                "out_pkts": 0,
                "out_bytes": 0,
                "in_errors": 0,
                "crc": 0,
                "runts": 0,
                "out_errors": 0,
                "late_collisions": 0,
                "out_drops": 0,
                "resets": 0,
            }
            interfaces[name] = cur
            continue
        if cur is None:
            continue
        if m := _DESC_RE.match(line):
            cur["description"] = m.group(1).strip()
        elif m := _BW_RE.search(line):
            cur["bw_kbps"] = int(m.group(1))
            cur["speed_mbps"] = max(1, cur["bw_kbps"] // 1000)
        elif m := _DUP_SPD_RE.match(line):
            dup, spd = m.group(1).lower(), m.group(2).lower()
            cur["duplex"] = "full" if "full" in dup else ("half" if "half" in dup else "auto")
            if spd.endswith("mb/s"):
                cur["speed_mbps"] = int(spd[:-4])
        elif m := _OUT_DROP_RE.search(line):
            cur["observed"].append("out_drops")
            cur["out_drops"] = int(m.group(1))
        elif m := _IN_RATE_RE.search(line):
            cur["in_bps"], cur["in_pps"] = int(m.group(1)), int(m.group(2))
        elif m := _OUT_RATE_RE.search(line):
            cur["out_bps"], cur["out_pps"] = int(m.group(1)), int(m.group(2))
        elif m := _PKTS_IN_RE.search(line):
            cur["in_pkts"], cur["in_bytes"] = int(m.group(1)), int(m.group(2))
        elif m := _RUNTS_RE.search(line):
            cur["runts"] = int(m.group(1))
        elif m := _IN_ERR_RE.search(line):
            cur["observed"].append("in_errors")
            cur["in_errors"], cur["crc"] = int(m.group(1)), int(m.group(2))
        elif m := _PKTS_OUT_RE.search(line):
            cur["out_pkts"], cur["out_bytes"] = int(m.group(1)), int(m.group(2))
        elif m := _OUT_ERR_RE.search(line):
            cur["observed"].append("out_errors")
            cur["out_errors"] = int(m.group(1))
            cur["resets"] = int(m.group(3))
        elif m := _LATE_COL_RE.search(line):
            cur["late_collisions"] = int(m.group(1))

    for item in interfaces.values():
        cap_bps = max(1, item["bw_kbps"] * 1000)
        item["util_pct"] = round(100.0 * max(item["in_bps"], item["out_bps"]) / cap_bps, 2)
    return interfaces


def parse_show_processes_cpu(text: str) -> dict:
    out: dict = {"five_sec": 0, "interrupt": 0, "one_min": 0, "five_min": 0, "top_processes": []}
    for line in text.splitlines():
        if m := _CPU_HDR_RE.search(line):
            out["observed"] = True
            out["five_sec"] = int(m.group(1))
            out["interrupt"] = int(m.group(2) or 0)
            out["one_min"] = int(m.group(3))
            out["five_min"] = int(m.group(4))
        elif m := _CPU_ROW_RE.match(line):
            pct = float(m.group(2))
            if pct >= 0.5 or len(out["top_processes"]) < 5:
                out["top_processes"].append({
                    "pid": int(m.group(1)),
                    "five_sec": pct,
                    "one_min": float(m.group(3)),
                    "five_min": float(m.group(4)),
                    "process": m.group(5),
                })
    return out
