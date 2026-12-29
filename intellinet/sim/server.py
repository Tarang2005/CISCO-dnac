"""Simulated Cisco DNA Center API (FastAPI).

Models the API subset used by the local pipeline. Live controller compatibility
requires separate validation.

  POST /dna/system/api/v1/auth/token
  GET  /dna/intent/api/v1/network-device
  GET  /dna/intent/api/v1/device-health
  GET  /dna/intent/api/v1/interface/network-device/{deviceId}
  GET  /dna/intent/api/v1/topology/physical-topology
  POST /dna/intent/api/v1/network-device-poller/cli/read-request   (Command Runner, read-only)
  GET  /dna/intent/api/v1/task/{taskId}
  GET  /dna/intent/api/v1/file/{fileId}

Simulator-only (stand-ins for the owned fault-injection lab):

  POST /sim/faults            inject a fault
  GET  /sim/faults            list injected faults
  POST /sim/reset             restore the healthy baseline
  POST /sim/clock/advance     advance virtual time (virtual clock only)
  POST /sim/ssh/{device}      emulated SSH session to a lab device (exec / config)

Run:  python -m intellinet.sim.server   (listens on 127.0.0.1:8800)
"""
from __future__ import annotations

import base64
import os
import secrets
import re
import time
import uuid as uuidlib
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from ..validation import GuardrailError, driver_show
from ..netutil import canonical_iface
from ..playbooks import PLAYBOOKS
from ..clock import Clock, VirtualClock
from . import cli
from .model import Network

TOKEN_TTL_S = 3600


class FaultIn(BaseModel):
    device: str
    issue_type: str
    cause: str
    interface: str | None = None
    params: dict = Field(default_factory=dict)


class FaultClearIn(BaseModel):
    device: str
    issue_type: str | None = None
    interface: str | None = None


class CommandRunnerIn(BaseModel):
    commands: list[str]
    deviceUuids: list[str]
    timeout: int | None = None
    name: str | None = None


class SshIn(BaseModel):
    mode: str = "exec"            # exec | config
    commands: list[str]


class AdvanceIn(BaseModel):
    seconds: float = Field(gt=0, le=86400)


def create_app(network: Network | None = None, clock: Clock | None = None) -> FastAPI:
    clock = clock or Clock()
    net = network or Network(clock.now)
    app = FastAPI(title="Intelli-Net Simulated DNA Center", version="1.0")
    app.state.network = net
    app.state.clock = clock
    tokens: dict[str, float] = {}
    tasks: dict[str, dict] = {}
    files: dict[str, Any] = {}

    sim_user = os.getenv("SIM_USERNAME", "") if not isinstance(clock, VirtualClock) else ""
    sim_pass = os.getenv("SIM_PASSWORD", "") if not isinstance(clock, VirtualClock) else ""
    if bool(sim_user) != bool(sim_pass):
        raise ValueError("Incomplete simulator credentials")

    def check_basic(authorization: str | None) -> None:
        if not sim_user:          # open local simulator (no credentials configured)
            return
        try:
            scheme, raw = (authorization or "").split(" ", 1)
            user, pw = base64.b64decode(raw).decode().split(":", 1)
        except Exception:
            raise HTTPException(401, "Basic auth required")
        if scheme.lower() != "basic" or not (secrets.compare_digest(user.encode(), sim_user.encode())
                                             and secrets.compare_digest(pw.encode(), sim_pass.encode())):
            raise HTTPException(401, "Invalid credentials")

    def require_token(x_auth_token: str | None = Header(default=None)) -> None:
        exp = tokens.get(x_auth_token or "")
        if exp is None or exp < time.time():
            raise HTTPException(401, "Invalid or expired X-Auth-Token")

    # ── auth ─────────────────────────────────────────────────────────────
    @app.post("/dna/system/api/v1/auth/token")
    def auth_token(authorization: str | None = Header(default=None)):
        check_basic(authorization)
        tok = secrets.token_urlsafe(32)
        if len(tokens) >= 512:
            tokens.pop(next(iter(tokens)), None)
        tokens[tok] = time.time() + TOKEN_TTL_S
        return {"Token": tok}

    # ── inventory & health ───────────────────────────────────────────────
    @app.get("/dna/intent/api/v1/network-device", dependencies=[Depends(require_token)])
    def network_device():
        net.tick_all()
        resp = [{
            "id": d.uuid, "hostname": d.name, "managementIpAddress": d.ip,
            "platformId": d.platform, "role": d.role, "family": "Switches and Hubs",
            "series": "Cisco Catalyst 9000 Series Virtual Switches", "softwareType": "IOS-XE",
            "softwareVersion": d.os_version, "serialNumber": d.serial, "macAddress": d.mac,
            "reachabilityStatus": "Reachable", "collectionStatus": "Managed",
        } for d in net.devices.values()]
        return {"response": resp, "version": "1.0"}

    @app.get("/dna/intent/api/v1/device-health", dependencies=[Depends(require_token)])
    def device_health():
        net.tick_all()
        now = clock.now()
        resp = [d.health(now) for d in net.devices.values()]
        return {"version": "1.0", "totalCount": len(resp), "response": resp}

    @app.get("/dna/intent/api/v1/interface/network-device/{device_id}",
             dependencies=[Depends(require_token)])
    def interfaces(device_id: str):
        try:
            dev = net.device_by_uuid(device_id)
        except KeyError:
            raise HTTPException(404, "device not found")
        resp = []
        for idx, i in enumerate(dev.ifaces.values(), start=1):
            resp.append({
                "id": str(uuidlib.uuid5(uuidlib.NAMESPACE_DNS, dev.name + i.name)),
                "deviceId": dev.uuid, "portName": i.name, "description": i.description,
                "status": "up" if i.oper_up else "down",
                "adminStatus": "DOWN" if i.shutdown else "UP",
                "speed": str(i.speed * 1000), "duplex": "FullDuplex" if i.duplex == "full" else "HalfDuplex",
                "portMode": i.port_mode, "interfaceType": "Physical", "ifIndex": str(idx),
                "macAddress": i.mac, "portType": "Ethernet Port",
                "lastUpdated": str(int(i.last_change * 1000)),
            })
        return {"response": resp, "version": "1.0"}

    @app.get("/dna/intent/api/v1/topology/physical-topology", dependencies=[Depends(require_token)])
    def physical_topology():
        return {"response": net.topology(), "version": "1.0"}

    # ── Command Runner (read-only) ───────────────────────────────────────
    @app.post("/dna/intent/api/v1/network-device-poller/cli/read-request",
              dependencies=[Depends(require_token)])
    def command_runner(body: CommandRunnerIn):
        results = []
        for du in body.deviceUuids:
            try:
                dev = net.device_by_uuid(du)
            except KeyError:
                results.append({"deviceUuid": du, "commandResponses": {
                    "SUCCESS": {}, "FAILURE": {c: "device not found" for c in body.commands},
                    "BLACKLISTED": {}}})
                continue
            ok_map: dict[str, str] = {}
            fail_map: dict[str, str] = {}
            black: dict[str, str] = {}
            for c in body.commands:
                try:
                    driver_show(c)
                except GuardrailError:
                    black[c] = "Command is not allowed: Command Runner is read-only"
                    continue
                ok, out = cli.run_show(net, dev, c)
                (ok_map if ok else fail_map)[c] = out
            results.append({"deviceUuid": du, "commandResponses": {
                "SUCCESS": ok_map, "FAILURE": fail_map, "BLACKLISTED": black}})
        file_id = uuidlib.uuid4().hex
        task_id = uuidlib.uuid4().hex
        # Command Runner files are ephemeral, bound memory on long-running demos.
        for cache in (files, tasks):
            if len(cache) >= 512:
                cache.pop(next(iter(cache)), None)
        files[file_id] = results
        tasks[task_id] = {"id": task_id, "progress": f'{{"fileId":"{file_id}"}}', "isError": False,
                          "startTime": int(time.time() * 1000), "endTime": int(time.time() * 1000)}
        return {"response": {"taskId": task_id, "url": f"/api/v1/task/{task_id}"}, "version": "1.0"}

    @app.get("/dna/intent/api/v1/task/{task_id}", dependencies=[Depends(require_token)])
    def task(task_id: str):
        t = tasks.get(task_id)
        if not t:
            raise HTTPException(404, "task not found")
        return {"response": t, "version": "1.0"}

    @app.get("/dna/intent/api/v1/file/{file_id}", dependencies=[Depends(require_token)])
    def file(file_id: str):
        if file_id not in files:
            raise HTTPException(404, "file not found")
        return files[file_id]

    @app.get("/dna/intent/api/v1/issues", dependencies=[Depends(require_token)])
    def issues():
        net.tick_all()
        now = clock.now()
        resp = [{"issueId": d.uuid[:8], "name": f"Device {d.name} health degraded",
                 "deviceId": d.uuid, "priority": "P1", "status": "active"}
                for d in net.devices.values() if d.health(now)["overallHealth"] < 70]
        return {"version": "1.0", "totalCount": len(resp), "response": resp}

    # ── simulator / lab controls ─────────────────────────────────────────
    @app.post("/sim/faults")
    def inject(body: FaultIn, authorization: str | None = Header(default=None)):
        check_basic(authorization)
        try:
            f = net.inject(body.device, body.issue_type, body.cause, body.interface, body.params)
        except (KeyError, ValueError, TypeError):
            raise HTTPException(400, "Invalid fault request") from None
        return f.__dict__

    @app.get("/sim/faults")
    def list_faults():
        return [f.__dict__ for f in net.faults]

    @app.post("/sim/faults/clear")
    def clear_fault(body: FaultClearIn, authorization: str | None = Header(default=None)):
        check_basic(authorization)
        try:
            return net.clear_fault(body.device, body.issue_type, body.interface)
        except KeyError:
            raise HTTPException(404, "device not found") from None

    @app.post("/sim/reset")
    def reset(authorization: str | None = Header(default=None)):
        check_basic(authorization)
        net.reset()
        return {"ok": True}

    @app.post("/sim/clock/advance")
    def advance(body: AdvanceIn, authorization: str | None = Header(default=None)):
        check_basic(authorization)
        if not isinstance(clock, VirtualClock):
            raise HTTPException(400, "simulator is running on wall-clock time")
        clock.advance(body.seconds)
        net.tick_all()
        return {"now": clock.now()}

    @app.post("/sim/ssh/{device}")
    def ssh(device: str, body: SshIn, authorization: str | None = Header(default=None)):
        """Stand-in for an SSH session to an owned lab device (not a DNAC API)."""
        check_basic(authorization)
        try:
            dev = net.device(device)
        except KeyError:
            raise HTTPException(404, "device not found")
        if not body.commands:
            raise HTTPException(400, "Missing commands")
        first = body.commands[0]
        iface = canonical_iface(first.removeprefix("interface ")) or ""
        allowed = any(
            pb.mode == body.mode and pb.mode != "none"
            and (not pb.requires_interface or iface in dev.ifaces)
            and body.commands == [line.format(interface=iface) for line in pb.template]
            for pb in PLAYBOOKS.values()
        )
        if not allowed and not (body.mode == "exec" and len(body.commands) == 1 and re.fullmatch(
            r"(?:copy running-config flash:[\w.-]+\.cfg|configure replace flash:[\w.-]+\.cfg force)", first
        )):
            raise HTTPException(400, "Unsupported simulated write")
        if body.mode == "config":
            ok, out = cli.apply_config(net, dev, body.commands)
            return {"ok": ok, "output": out}
        outputs, all_ok = [], True
        for c in body.commands:
            ok, out = cli.run_exec(net, dev, c)
            outputs.append(f"{dev.name}#{c}\n{out}")
            all_ok = all_ok and ok
            if not ok:
                break
        return {"ok": all_ok, "output": "\n".join(outputs)}

    @app.get("/healthz")
    def healthcheck():
        return {"ready": bool(net.devices), "simulated": True}

    @app.get("/")
    def root():
        return {"service": "Intelli-Net Simulated DNA Center", "devices": list(net.devices)}

    return app


app = None


def main() -> None:  # pragma: no cover
    import uvicorn

    from dotenv import load_dotenv
    load_dotenv()
    host = os.getenv("SIM_HOST", "127.0.0.1")
    port = int(os.getenv("SIM_PORT", "8800"))
    uvicorn.run(create_app(), host=host, port=port, log_level="info", access_log=False)


if __name__ == "__main__":  # pragma: no cover
    main()
