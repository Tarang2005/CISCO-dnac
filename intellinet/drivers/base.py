"""Network driver interface and safety exceptions."""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..validation import valid_device


class DriverError(RuntimeError):
    pass


class ReadOnlyDriverError(DriverError):
    """Raised when a write is attempted through a read-only driver (e.g. Cisco DNAC)."""


class WriteNotAllowedError(DriverError):
    """Raised when a device is not on the owned-lab WRITE_ALLOWLIST."""


class NetworkDriver(ABC):
    def __init__(self, write_allowlist: list[str] | None = None):
        self.write_allowlist = set(write_allowlist or [])

    def close(self) -> None:
        """Release owned transport resources, if any."""

    def check_write_allowed(self, device: str) -> None:
        if not valid_device(device) or device not in self.write_allowlist:
            raise WriteNotAllowedError(
                "Device not in WRITE_ALLOWLIST"
            )

    @abstractmethod
    def get_devices(self) -> list[dict]:
        ...

    @abstractmethod
    def get_device_health(self) -> list[dict]:
        ...

    @abstractmethod
    def get_interfaces(self, device: str) -> list[dict]:
        ...

    @abstractmethod
    def get_topology(self) -> dict:
        ...

    @abstractmethod
    def run_show(self, device: str, command: str) -> str:
        ...

    @abstractmethod
    def run_write_exec(self, device: str, commands: list[str]) -> str:
        ...

    @abstractmethod
    def run_write_config(self, device: str, lines: list[str]) -> str:
        ...
