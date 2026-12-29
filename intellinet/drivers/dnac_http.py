"""Cisco DNA Center HTTP driver (STRICTLY READ-ONLY).

Uses the standard DNA Center Intent & Command Runner APIs:
  - /dna/system/api/v1/auth/token
  - /dna/intent/api/v1/network-device
  - /dna/intent/api/v1/device-health
  - /dna/intent/api/v1/interface/network-device/{deviceId}
  - /dna/intent/api/v1/topology/physical-topology
  - /dna/intent/api/v1/network-device-poller/cli/read-request -> task -> file

Per Agent.md: DNA Center Command Runner is read-only; lab fixes go over SSH.
"""
from __future__ import annotations

import json
import time
from typing import Any

import httpx

from ..validation import GuardrailError, driver_show
from .base import DriverError, NetworkDriver, ReadOnlyDriverError


class DnacHttpDriver(NetworkDriver):
    def __init__(
        self,
        base_url: str,
        username: str = "",
        password: str = "",
        verify_ssl: bool = True,
        write_allowlist: list[str] | None = None,
        client: httpx.Client | Any | None = None,
        timeout_s: float = 15.0,
        retries: int = 1,
    ):
        super().__init__(write_allowlist=write_allowlist)
        self.retries = retries
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self._client = client or httpx.Client(base_url=self.base_url, verify=verify_ssl, timeout=timeout_s)
        self._use_relative = client is not None
        self._token: str | None = None
        self._token_exp: float = 0.0
        self._uuid_cache: dict[str, str] = {}

    def close(self) -> None:
        if not self._use_relative:
            self._client.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        # Only token issuance and read operations use this transport.
        for attempt in range(self.retries + 1):
            try:
                response = self._client.request(method, self._url(path), **kwargs)
                if response.status_code not in (429, 502, 503, 504) or attempt == self.retries:
                    return response
            except httpx.TransportError:
                if attempt == self.retries:
                    raise DriverError("Read service unavailable") from None
            time.sleep(0.15 * (2 ** attempt))
        raise DriverError("Retry budget exhausted")

    def _url(self, path: str) -> str:
        return path if self._use_relative else f"{self.base_url}{path}"

    def _headers(self) -> dict[str, str]:
        if not self._token or time.time() >= self._token_exp:
            auth = (self.username, self.password) if self.username else None
            r = self._request("POST", "/dna/system/api/v1/auth/token", auth=auth)
            if r.status_code >= 400:
                raise DriverError(f"DNAC auth failed ({r.status_code})")
            self._token = r.json()["Token"]
            self._token_exp = time.time() + 3000
        return {"X-Auth-Token": self._token, "Content-Type": "application/json"}

    def _get(self, path: str) -> Any:
        r = self._request("GET", path, headers=self._headers())
        if r.status_code == 401:
            self._token = None
            r = self._request("GET", path, headers=self._headers())
        if r.status_code >= 400:
            raise DriverError(f"DNAC GET {path} failed ({r.status_code})")
        return r.json()

    def _post(self, path: str, payload: dict) -> Any:
        r = self._request("POST", path, headers=self._headers(), json=payload)
        if r.status_code == 401:
            self._token = None
            r = self._request("POST", path, headers=self._headers(), json=payload)
        if r.status_code >= 400:
            raise DriverError(f"DNAC POST {path} failed ({r.status_code})")
        return r.json()

    def device_uuid(self, device: str) -> str:
        if device not in self._uuid_cache:
            for d in self.get_devices():
                host = (d.get("hostname") or "").split(".")[0]
                if host:
                    self._uuid_cache[host] = d["id"]
                    self._uuid_cache[d.get("hostname", host)] = d["id"]
        if device not in self._uuid_cache:
            raise DriverError(f"Unknown device '{device}' in DNAC inventory")
        return self._uuid_cache[device]

    def get_devices(self) -> list[dict]:
        return self._get("/dna/intent/api/v1/network-device").get("response", [])

    def get_device_health(self) -> list[dict]:
        return self._get("/dna/intent/api/v1/device-health").get("response", [])

    def get_interfaces(self, device: str) -> list[dict]:
        uid = self.device_uuid(device)
        return self._get(f"/dna/intent/api/v1/interface/network-device/{uid}").get("response", [])

    def get_topology(self) -> dict:
        return self._get("/dna/intent/api/v1/topology/physical-topology").get("response", {})

    def run_show(self, device: str, command: str) -> str:
        try:
            cmd = driver_show(command)
        except GuardrailError:
            raise ReadOnlyDriverError("Read-only command refused") from None
        uid = self.device_uuid(device)
        req = self._post(
            "/dna/intent/api/v1/network-device-poller/cli/read-request",
            {"commands": [cmd], "deviceUuids": [uid]},
        )
        task_id = req["response"]["taskId"]
        file_id = None
        for _ in range(30):
            task = self._get(f"/dna/intent/api/v1/task/{task_id}")["response"]
            if task.get("isError"):
                raise DriverError("DNAC Command Runner task error")
            prog = task.get("progress") or ""
            if "fileId" in prog:
                file_id = json.loads(prog)["fileId"]
                break
            time.sleep(0.3)
        if not file_id:
            raise DriverError(f"Timed out waiting for Command Runner fileId (task {task_id})")
        entries = self._get(f"/dna/intent/api/v1/file/{file_id}")
        resp = entries[0]["commandResponses"]
        if cmd in resp.get("SUCCESS", {}):
            return resp["SUCCESS"][cmd]
        if cmd in resp.get("BLACKLISTED", {}):
            raise ReadOnlyDriverError("Read-only command blocked")
        raise DriverError("Command Runner failed")

    def run_write_exec(self, device: str, commands: list[str]) -> str:
        raise ReadOnlyDriverError("DNA Center Command Runner is read-only; lab fixes must go over SSH")

    def run_write_config(self, device: str, lines: list[str]) -> str:
        raise ReadOnlyDriverError("DNA Center Command Runner is read-only; lab fixes must go over SSH")
