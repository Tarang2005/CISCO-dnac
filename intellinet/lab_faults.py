"""Fault-Injection Lab helper & Read-Only Cisco DNA Center verification probe.

Safety rules (Agent.md):
  - Refuses to touch any device outside `WRITE_ALLOWLIST`.
  - Requires explicit operator confirmation (`confirmed=True` or interactive `[y/N]`)
    before sending any fault-injection command to a device.
  - Real Cisco DNA Center probing is strictly read-only (health, topology, `show version`).
"""
from __future__ import annotations

import argparse
import httpx

from .config import Settings
from .drivers import DnacHttpDriver, SshLabDriver, WriteNotAllowedError
from .netutil import canonical_iface

LAB_FAULT_RECIPES: dict[str, dict] = {
    "DEBUG_ENABLED": {
        "issue_type": "HIGH_CPU",
        "requires_interface": False,
        "mode": "exec",
        "commands": ["debug ip packet detail"],
    },
    "ADMIN_SHUTDOWN": {
        "issue_type": "INTERFACE_FAILURE",
        "requires_interface": True,
        "mode": "config",
        "commands": ["interface {interface}", "shutdown"],
    },
    "DUPLEX_MISMATCH": {
        "issue_type": "PACKET_LOSS",
        "requires_interface": True,
        "mode": "config",
        "commands": ["interface {interface}", "speed 100", "duplex half"],
    },
    "SPEED_MISCONFIG": {
        "issue_type": "CONGESTION",
        "requires_interface": True,
        "mode": "config",
        "commands": ["interface {interface}", "speed 100"],
    },
}


class ConfirmationRequiredError(PermissionError):
    """Raised when a device-modifying lab action is invoked without operator confirmation."""


def inject_lab_fault(
    settings: Settings,
    device: str,
    cause: str,
    interface: str | None = None,
    *,
    confirmed: bool = False,
    ssh_driver: SshLabDriver | None = None,
    http_client: httpx.Client | None = None,
) -> dict:
    if settings.target_mode not in {"sim", "lab"}:
        raise ConfirmationRequiredError("Injection requires explicit sim or lab mode")
    if device not in set(settings.write_allowlist):
        raise WriteNotAllowedError(
            f"Refusing to inject fault on '{device}': not in WRITE_ALLOWLIST"
        )
    if not confirmed:
        raise ConfirmationRequiredError(
            f"Operator confirmation required before modifying device '{device}' (cause={cause})"
        )

    if settings.target_mode == "sim":
        recipe = LAB_FAULT_RECIPES.get(cause)
        issue_type = recipe["issue_type"] if recipe else "HIGH_CPU"
        own = http_client is None
        client = http_client or httpx.Client(
            base_url=settings.sim_base_url, timeout=settings.http_timeout_s,
            auth=(settings.sim_username, settings.sim_password) if settings.sim_username else None,
        )
        try:
            r = client.post(
                "/sim/faults",
                json={"device": device, "issue_type": issue_type, "cause": cause, "interface": interface},
            )
            r.raise_for_status()
            return r.json()
        finally:
            if own:
                client.close()

    recipe = LAB_FAULT_RECIPES.get(cause)
    if recipe is None:
        raise ValueError(f"Unsupported SSH lab fault recipe '{cause}' (supported: {sorted(LAB_FAULT_RECIPES)})")
    clean_if = None
    if recipe["requires_interface"]:
        clean_if = canonical_iface(interface or "")
        if not clean_if:
            raise ValueError(f"Fault '{cause}' requires a valid interface name")

    drv = ssh_driver or SshLabDriver(
        inventory_path=settings.lab_inventory,
        username=settings.lab_username,
        password=settings.lab_password,
        write_allowlist=settings.write_allowlist,
    )
    cmds = [c.format(interface=clean_if or "") for c in recipe["commands"]]
    if recipe["mode"] == "exec":
        out = drv.run_write_exec(device, cmds)
    else:
        out = drv.run_write_config(device, cmds)
    return {"device": device, "cause": cause, "interface": clean_if, "commands": cmds, "output": out}


def probe_dnac_readonly(settings: Settings, client: httpx.Client | None = None) -> dict:
    """Strictly read-only connectivity & Command Runner check against Cisco DNA Center."""
    drv = DnacHttpDriver(
        base_url=settings.dnac_base_url,
        username=settings.dnac_username,
        password=settings.dnac_password,
        verify_ssl=settings.dnac_verify_ssl,
        write_allowlist=[],
        client=client,
    )
    devices = drv.get_devices()
    health = drv.get_device_health()
    topo = drv.get_topology()
    sample_version = None
    if devices:
        first_host = (devices[0].get("hostname") or "").split(".")[0]
        if first_host:
            sample_version = drv.run_show(first_host, "show version").splitlines()[0]
    return {
        "devices": len(devices),
        "health_records": len(health),
        "topology_links": len(topo.get("links", [])),
        "sample_show_version": sample_version,
    }


def capture_dnac_session(
    settings: Settings, db_path: str = "catalyst_live.db", client: httpx.Client | None = None
) -> dict:
    """Poll a live Cisco Catalyst / DNA Center instance (over VPN) into a standalone
    SQLite database (`catalyst_live.db`) so real controller telemetry, Command Runner
    outputs and audit logs can also be inspected offline when VPN is disconnected."""
    import json
    from pathlib import Path
    from .config import PROJECT_ROOT
    from .db import Database
    from .engine import SelfHealingEngine
    from .ops import heartbeat

    probe = probe_dnac_readonly(settings, client=client)
    cap_settings = Settings(
        target_mode="dnac",
        mode="closed_loop",
        dashboard_runtime="service",
        dnac_base_url=settings.dnac_base_url,
        dnac_username=settings.dnac_username,
        dnac_password=settings.dnac_password,
        dnac_verify_ssl=settings.dnac_verify_ssl,
        llm_provider="rules",
        write_allowlist=[],
        db_path=db_path,
    )
    drv = DnacHttpDriver(
        base_url=cap_settings.dnac_base_url,
        username=cap_settings.dnac_username,
        password=cap_settings.dnac_password,
        verify_ssl=cap_settings.dnac_verify_ssl,
        write_allowlist=[],
        client=client,
    )
    db = Database(db_path)
    try:
        db.bind("dnac", "closed_loop", "service")
        engine = SelfHealingEngine(cap_settings, db, drv)
        cycle1 = engine.step()
        cycle2 = engine.step()
        heartbeat(db, "ready")
        summary = {
            "db_path": db_path,
            "probe": probe,
            "devices_polled": cycle2["devices_polled"],
            "incidents_opened": len(db.all_incidents()),
        }
        out_dir = PROJECT_ROOT / "eval_results"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "catalyst_center_capture.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8"
        )
        return summary
    finally:
        drv.close()
        db.close()


def main() -> None:  # pragma: no cover
    parser = argparse.ArgumentParser(description="Intelli-Net Lab Fault Injector & DNAC Read-Only Probe")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("probe-dnac", help="Read-only check against Cisco DNA Center")

    p_cap = sub.add_parser(
        "capture-dnac",
        help="Capture real Catalyst/DNA Center telemetry over VPN into a standalone SQLite DB for offline viewing",
    )
    p_cap.add_argument("--db", default="catalyst_live.db", help="Target SQLite database file")

    p_inj = sub.add_parser("inject", help="Inject a controlled fault on an allowlisted lab/sim device")
    p_inj.add_argument("--device", required=True)
    p_inj.add_argument("--cause", required=True, choices=sorted(LAB_FAULT_RECIPES))
    p_inj.add_argument("--interface", default=None)
    p_inj.add_argument("--yes", action="store_true", help="Confirm device modification")

    args = parser.parse_args()
    settings = Settings.from_env()

    if args.cmd == "probe-dnac":
        print(probe_dnac_readonly(settings))
        return

    if args.cmd == "capture-dnac":
        print(capture_dnac_session(settings, db_path=args.db))
        return

    confirmed = args.yes
    if not confirmed:
        ans = input(
            f"About to inject '{args.cause}' on device '{args.device}' ({args.interface or 'device'}). Proceed? [y/N]: "
        ).strip().lower()
        confirmed = ans in ("y", "yes")
    inject_lab_fault(settings, args.device, args.cause, args.interface, confirmed=confirmed)
    print("Injection request completed")


if __name__ == "__main__":  # pragma: no cover
    main()
