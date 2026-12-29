"""Central configuration. Every secret comes from environment variables (.env).

Nothing in this file holds a credential. Copy `.env.example` to `.env` and fill it in.
"""
from __future__ import annotations

import os
import json
import math
import ipaddress
from urllib.parse import urlsplit

from dataclasses import dataclass, field
from pathlib import Path

from .validation import valid_device

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        raise ValueError(f"Invalid number for {name}") from None


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        raise ValueError(f"Invalid number for {name}") from None


def _env_bool(name: str, default: bool) -> bool:
    value = _env(name, str(default)).lower()
    if value not in ("1", "true", "yes", "on", "0", "false", "no", "off"):
        raise ValueError(f"Invalid boolean for {name}")
    return value in ("1", "true", "yes", "on")


def _env_list(name: str) -> list[str]:
    return [x.strip() for x in _env(name).split(",") if x.strip()]


@dataclass
class Thresholds:
    cpu_high_pct: float = 80.0          # CPU at/above this is "high"
    cpu_ok_pct: float = 70.0            # verifier: CPU must fall below this
    loss_pct: float = 1.0               # input-error ratio that counts as packet loss
    congestion_drop_pct: float = 0.5    # output drops / output packets
    congestion_util_pct: float = 90.0   # output utilisation of the link
    consecutive_polls: int = 2          # windowing: samples in a row before an incident


@dataclass
class Settings:
    # Where the pipeline points: sim | lab | dnac
    target_mode: str = "sim"

    # Simulated DNAC API (Phase 1)
    sim_base_url: str = "http://127.0.0.1:8800"

    sim_username: str = ""
    sim_password: str = field(default="", repr=False)
    dashboard_runtime: str = "embedded"
    dashboard_approval_token: str = field(default="", repr=False)
    http_timeout_s: float = 10
    ssh_timeout_s: float = 15
    retries: int = 1

    # Cisco DNA Center (read-only: telemetry + Command Runner)
    dnac_base_url: str = ""
    dnac_username: str = ""
    dnac_password: str = field(default="", repr=False)
    dnac_verify_ssl: bool = True

    # Owned lab devices, reached over SSH for fixes
    lab_inventory: str = str(PROJECT_ROOT / "lab" / "inventory.json")
    lab_username: str = ""
    lab_password: str = field(default="", repr=False)

    # Devices that write tools may change. Anything else is refused.
    write_allowlist: list[str] = field(default_factory=list)

    # LLM (local by default; any OpenAI-compatible endpoint works)
    llm_provider: str = "ollama"            # ollama | openai_compatible | rules
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "qwen2.5:7b-instruct"
    llm_api_key: str = field(default="", repr=False)
    llm_timeout_s: float = 60.0
    llm_min_confidence: float = 0.6

    # Discord
    discord_bot_token: str = field(default="", repr=False)
    discord_channel_id: str = ""
    discord_webhook_url: str = field(default="", repr=False)
    discord_approver_ids: list[str] = field(default_factory=list)

    # Engine
    db_path: str = str(PROJECT_ROOT / "intellinet.db")
    poll_interval_s: float = 15.0
    approval_timeout_s: float = 600.0
    verify_wait_s: float = 20.0
    mode: str = "closed_loop"               # closed_loop | baseline
    thresholds: Thresholds = field(default_factory=Thresholds)

    @classmethod
    def from_env(cls) -> "Settings":
        t = Thresholds(
            cpu_high_pct=_env_float("CPU_HIGH_PCT", 80.0),
            cpu_ok_pct=_env_float("CPU_OK_PCT", 70.0),
            loss_pct=_env_float("LOSS_PCT", 1.0),
            congestion_drop_pct=_env_float("CONGESTION_DROP_PCT", 0.5),
            congestion_util_pct=_env_float("CONGESTION_UTIL_PCT", 90.0),
            consecutive_polls=_env_int("CONSECUTIVE_POLLS", 2),
        )
        settings = cls(
            target_mode=_env("TARGET_MODE", "sim"),
            sim_base_url=_env("SIM_BASE_URL", "http://127.0.0.1:8800"),
            sim_username=_env("SIM_USERNAME"),
            sim_password=_env("SIM_PASSWORD"),
            dashboard_approval_token=_env("DASHBOARD_APPROVAL_TOKEN"),
            dashboard_runtime=_env("DASHBOARD_RUNTIME", "embedded" if _env("TARGET_MODE", "sim") == "sim" else "service"),
            http_timeout_s=_env_float("HTTP_TIMEOUT_S", 10),
            ssh_timeout_s=_env_float("SSH_TIMEOUT_S", 15),
            retries=_env_int("RETRIES", 1),
            dnac_base_url=_env("DNAC_BASE_URL"),
            dnac_username=_env("DNAC_USERNAME"),
            dnac_password=_env("DNAC_PASSWORD"),
            dnac_verify_ssl=_env_bool("DNAC_VERIFY_SSL", True),
            lab_inventory=_env("LAB_INVENTORY", str(PROJECT_ROOT / "lab" / "inventory.json")),
            lab_username=_env("LAB_USERNAME"),
            lab_password=_env("LAB_PASSWORD"),
            write_allowlist=_env_list("WRITE_ALLOWLIST"),
            llm_provider=_env("LLM_PROVIDER", "ollama"),
            llm_base_url=_env("LLM_BASE_URL", "http://localhost:11434/v1"),
            llm_model=_env("LLM_MODEL", "qwen2.5:7b-instruct"),
            llm_api_key=_env("LLM_API_KEY"),
            llm_timeout_s=_env_float("LLM_TIMEOUT_S", 60.0),
            llm_min_confidence=_env_float("LLM_MIN_CONFIDENCE", 0.6),
            discord_bot_token=_env("DISCORD_BOT_TOKEN"),
            discord_channel_id=_env("DISCORD_CHANNEL_ID"),
            discord_webhook_url=_env("DISCORD_WEBHOOK_URL"),
            discord_approver_ids=_env_list("DISCORD_APPROVER_IDS"),
            db_path=_env("DB_PATH", str(PROJECT_ROOT / "intellinet.db")),
            poll_interval_s=_env_float("POLL_INTERVAL_S", 15.0),
            approval_timeout_s=_env_float("APPROVAL_TIMEOUT_S", 600.0),
            verify_wait_s=_env_float("VERIFY_WAIT_S", 20.0),
            mode=_env("ENGINE_MODE", "closed_loop"),
            thresholds=t,
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.target_mode not in {"sim", "lab", "dnac"} or self.mode not in {"baseline", "closed_loop"}:
            raise ValueError("Invalid TARGET_MODE or ENGINE_MODE")
        if self.dashboard_runtime not in {"embedded", "service"} or (
                self.target_mode != "sim" and self.dashboard_runtime != "service"):
            raise ValueError("Only simulation supports an embedded dashboard")
        if self.llm_provider not in {"rules", "ollama", "openai_compatible"}:
            raise ValueError("Invalid LLM_PROVIDER")
        if any(not valid_device(item) for item in self.write_allowlist):
            raise ValueError("Invalid WRITE_ALLOWLIST device")
        t = self.thresholds
        if (not 0 <= t.cpu_ok_pct < t.cpu_high_pct <= 100 or not 1 <= t.consecutive_polls <= 100
                or not all(0 < x <= 100 for x in (t.loss_pct, t.congestion_drop_pct, t.congestion_util_pct))
                or not 0 < self.llm_min_confidence <= 1):
            raise ValueError("Invalid thresholds or minimum confidence")
        if not 0 <= self.retries <= 3 or not all(math.isfinite(x) and 0 < x <= 86400 for x in (
                self.http_timeout_s, self.ssh_timeout_s, self.llm_timeout_s, self.poll_interval_s,
                self.verify_wait_s, self.approval_timeout_s)):
            raise ValueError("Invalid timeout, retry count or polling interval")
        if not self.db_path or Path(self.db_path).is_dir() or not Path(self.db_path).parent.is_dir():
            raise ValueError("DB_PATH must have an existing parent directory")
        if bool(self.sim_username) != bool(self.sim_password):
            raise ValueError("Configure both simulator credentials or neither")
        if self.target_mode == "sim":
            _validate_url(self.sim_base_url)
        if self.llm_provider != "rules":
            _validate_url(self.llm_base_url, require_tls=bool(self.llm_api_key))
            if not self.llm_model:
                raise ValueError("Missing LLM_MODEL")
        if self.discord_webhook_url:
            _validate_url(self.discord_webhook_url, require_tls=True)
        if self.discord_bot_token and (not self.discord_channel_id.isdigit()
                                       or not self.discord_approver_ids
                                       or not all(x.isdigit() for x in self.discord_approver_ids)):
            raise ValueError("Discord requires a numeric channel and authorized user IDs")
        if self.target_mode == "dnac":
            _validate_url(self.dnac_base_url, require_tls=True)
            if not self.dnac_username or not self.dnac_password:
                raise ValueError("DNAC requires credentials and TLS verification")
            if not self.dnac_verify_ssl and not _is_private_ip_host(self.dnac_base_url):
                raise ValueError("DNAC_VERIFY_SSL=false is only permitted for private VPN/lab IP addresses")
        if self.target_mode == "lab" or (self.target_mode == "dnac" and self.write_allowlist):
            if not self.lab_username or not self.lab_password:
                raise ValueError("Lab SSH requires credentials")
            try:
                rows = json.loads(Path(self.lab_inventory).read_text(encoding="utf-8"))["devices"]
                names = {d["name"] for d in rows}
                if not rows or len(names) != len(rows) or not set(self.write_allowlist) <= names:
                    raise ValueError
                for d in rows:
                    ipaddress.ip_address(d["ip"])
                    if not valid_device(d["name"]) or not 1 <= int(d.get("ssh_port", 22)) <= 65535:
                        raise ValueError
            except (TypeError, KeyError, OSError, ValueError):
                raise ValueError("Invalid LAB_INVENTORY or unlisted device") from None


def _is_private_ip_host(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback
    except ValueError:
        return False


def _validate_url(url: str, require_tls: bool = False) -> None:
    try:
        u = urlsplit(url)
        if (not u.hostname or u.scheme not in ({"https"} if require_tls else {"http", "https"})
                or u.username is not None or u.query or u.fragment or u.port == 0):
            raise ValueError
    except ValueError:
        raise ValueError("Invalid service URL or insecure transport") from None
