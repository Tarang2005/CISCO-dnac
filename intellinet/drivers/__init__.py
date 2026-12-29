"""Driver factory configured from `Settings`."""
from __future__ import annotations

from ..config import Settings
from .base import DriverError, NetworkDriver, ReadOnlyDriverError, WriteNotAllowedError
from .dnac_http import DnacHttpDriver
from .sim_driver import SimDriver
from .ssh_lab import HybridDnacSshDriver, SshLabDriver


def build_driver(settings: Settings, sim_client=None) -> NetworkDriver:
    mode = settings.target_mode.lower()
    if mode == "sim":
        return SimDriver(
            base_url=settings.sim_base_url,
            write_allowlist=settings.write_allowlist,
            client=sim_client, username=settings.sim_username, password=settings.sim_password,
            timeout_s=settings.http_timeout_s, retries=settings.retries,
        )
    if mode == "lab":
        return SshLabDriver(
            inventory_path=settings.lab_inventory, timeout_s=settings.ssh_timeout_s, retries=settings.retries,
            username=settings.lab_username,
            password=settings.lab_password,
            write_allowlist=settings.write_allowlist,
        )
    if mode == "dnac":
        dnac = DnacHttpDriver(
            base_url=settings.dnac_base_url,
            username=settings.dnac_username,
            password=settings.dnac_password,
            verify_ssl=settings.dnac_verify_ssl, timeout_s=settings.http_timeout_s, retries=settings.retries,
            write_allowlist=[],
        )
        if settings.write_allowlist and settings.lab_username:
            ssh = SshLabDriver(
                inventory_path=settings.lab_inventory, timeout_s=settings.ssh_timeout_s, retries=settings.retries,
                username=settings.lab_username,
                password=settings.lab_password,
                write_allowlist=settings.write_allowlist,
            )
            return HybridDnacSshDriver(dnac, ssh)
        return dnac
    raise ValueError(f"Unknown TARGET_MODE '{settings.target_mode}' (expected sim | lab | dnac)")


__all__ = [
    "DriverError",
    "ReadOnlyDriverError",
    "WriteNotAllowedError",
    "NetworkDriver",
    "DnacHttpDriver",
    "SimDriver",
    "SshLabDriver",
    "HybridDnacSshDriver",
    "build_driver",
]
