"""Simulator driver: reads through the DNAC REST + Command Runner endpoints,
writes through the emulated lab SSH endpoint (`/sim/ssh/{device}`)."""
from __future__ import annotations

from typing import Any

import httpx

from .base import DriverError
from .dnac_http import DnacHttpDriver


class SimDriver(DnacHttpDriver):
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8800",
        username: str = "",
        password: str = "",
        write_allowlist: list[str] | None = None,
        client: httpx.Client | Any | None = None,
        timeout_s: float = 10,
        retries: int = 1,
    ):
        super().__init__(
            base_url=base_url,
            username=username,
            password=password,
            verify_ssl=True,
            timeout_s=timeout_s, retries=retries,
            write_allowlist=write_allowlist,
            client=client,
        )

    def _ssh(self, device: str, mode: str, commands: list[str]) -> str:
        self.check_write_allowed(device)
        options: dict[str, Any] = {"auth": (self.username, self.password)} if self.username else {}
        r = self._client.post(
            self._url(f"/sim/ssh/{device}"),
            json={"mode": mode, "commands": commands},
            **options,
        )
        if r.status_code >= 400:
            raise DriverError(f"Sim SSH to {device} failed ({r.status_code})")
        data = r.json()
        if not data.get("ok"):
            raise DriverError("Sim CLI command rejected")
        return data.get("output", "")

    def run_write_exec(self, device: str, commands: list[str]) -> str:
        return self._ssh(device, "exec", commands)

    def run_write_config(self, device: str, lines: list[str]) -> str:
        return self._ssh(device, "config", lines)
