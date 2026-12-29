"""Interface-name helpers with strict validation (used to sanitise any
parameter that ends up in a CLI command)."""
from __future__ import annotations

import re

_PREFIXES = {
    "gigabitethernet": "GigabitEthernet",
    "gi": "GigabitEthernet",
    "ge": "GigabitEthernet",
    "tengigabitethernet": "TenGigabitEthernet",
    "te": "TenGigabitEthernet",
    "fastethernet": "FastEthernet",
    "fa": "FastEthernet",
    "ethernet": "Ethernet",
    "eth": "Ethernet",
    "et": "Ethernet",
}

_IFACE_RE = re.compile(r"^\s*([A-Za-z]+?)\s*(\d+(?:/\d+){0,3})\s*$")
STRICT_IFACE_RE = re.compile(r"^(GigabitEthernet|TenGigabitEthernet|FastEthernet|Ethernet)\d+(/\d+){0,3}$")


def canonical_iface(name: str) -> str | None:
    """'Gi1/0/1' -> 'GigabitEthernet1/0/1'. Returns None if not a valid name."""
    if not isinstance(name, str) or not name.isascii() or not name.isprintable() or len(name) > 64:
        return None
    m = _IFACE_RE.match(name)
    if not m:
        return None
    prefix = m.group(1).lower()
    full = _PREFIXES.get(prefix)
    if full is None:
        for key, val in _PREFIXES.items():
            if len(prefix) >= 2 and key.startswith(prefix):
                full = val
                break
    if full is None:
        return None
    out = f"{full}{m.group(2)}"
    return out if STRICT_IFACE_RE.match(out) else None


def short_iface(name: str) -> str:
    for long, short in (("TenGigabitEthernet", "Te"), ("GigabitEthernet", "Gi"),
                        ("FastEthernet", "Fa"), ("Ethernet", "Et")):
        if name.startswith(long):
            return short + name[len(long):]
    return name
