"""Input validation shared by MCP, drivers and the diagnosis adapter."""
import os
import re

from .netutil import canonical_iface

_STATIC_SHOW_ALLOWLIST = {
    "show version",
    "show processes cpu",
    "show processes cpu sorted",
    "show interfaces",
    "show interfaces status",
    "show interfaces status err-disabled",
    "show interfaces counters errors",
    "show ip interface brief",
    "show logging",
    "show debugging",
    "show policy-map control-plane",
    "show cdp neighbors",
    "show cdp neighbor",
}

_IFACE_SHOW_PREFIXES = (
    "show interfaces ",
    "show policy-map interface ",
    "show running-config interface ",
)


class GuardrailError(PermissionError):
    """Raised when an MCP tool call violates a safety guardrail."""


def normalize_allowed_show(command: str) -> str:
    if not isinstance(command, str) or not command.isprintable() or len(command) > 128:
        raise GuardrailError("Expected one printable read-only command")
    cmd = re.sub(r"\s+", " ", (command or "").strip())
    if any(ch in cmd for ch in (";", "|", "\n", "\r", "`")):
        raise GuardrailError("Pipe/chained characters are not allowed in show commands")
    low = cmd.lower()
    if low in _STATIC_SHOW_ALLOWLIST:
        return low
    for prefix in _IFACE_SHOW_PREFIXES:
        if low.startswith(prefix):
            iface = canonical_iface(cmd[len(prefix):])
            if not iface:
                raise GuardrailError("Invalid interface name")
            return f"{prefix}{iface}"
    raise GuardrailError("Command is not on the read-only show allowlist")


def driver_show(command: str) -> str:
    # Full config is reserved for internal backup and rollback checks.
    return command if command == "show running-config" else normalize_allowed_show(command)


def valid_device(name: str) -> bool:
    return isinstance(name, str) and bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", name))


_SENSITIVE = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_ -]?key|authorization|community|"
    r"private key|pre-shared-key|key-string|bearer|snmp-server user)\b|/api/webhooks/"
)


def redact(text: str) -> str:
    for key in ("DNAC_PASSWORD", "SIM_PASSWORD", "LAB_PASSWORD", "LLM_API_KEY", "DISCORD_BOT_TOKEN",
                "DISCORD_WEBHOOK_URL", "DASHBOARD_APPROVAL_TOKEN", "GROQ_API_KEY"):
        value = os.getenv(key)
        if value and value in text:
            text = text.replace(value, "[redacted]")
    return "\n".join("[redacted]" if _SENSITIVE.search(line) else line for line in text.splitlines())
