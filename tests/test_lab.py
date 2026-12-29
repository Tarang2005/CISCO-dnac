import pytest
from fastapi.testclient import TestClient

from intellinet.clock import VirtualClock
from intellinet.config import Settings
from intellinet.db import Database
from intellinet.drivers import DnacHttpDriver, HybridDnacSshDriver, SshLabDriver, WriteNotAllowedError
from intellinet.lab_faults import ConfirmationRequiredError, inject_lab_fault, probe_dnac_readonly
from intellinet.mcp_server import NetworkTools
from intellinet.sim import cli as sim_cli
from intellinet.sim.model import Network
from intellinet.sim.server import create_app


class FakeNetmikoSession:
    """Routes Netmiko send_command / send_config_set calls into the simulator's IOS CLI."""

    def __init__(self, net: Network, device_name: str):
        self.net = net
        self.dev = net.device(device_name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def send_command(self, cmd: str) -> str:
        ok, out = sim_cli.run_show(self.net, self.dev, cmd)
        assert ok, out
        return out

    def send_command_timing(self, cmd: str) -> str:
        if cmd == "\n":
            return ""
        ok, out = sim_cli.run_exec(self.net, self.dev, cmd)
        return out

    def send_config_set(self, lines: list[str]) -> str:
        ok, out = sim_cli.apply_config(self.net, self.dev, lines)
        return out


def test_ssh_lab_driver_and_hybrid_dnac_read_ssh_write(tmp_path):
    clock = VirtualClock(1_700_000_000.0)
    net = Network(clock.now)
    client = TestClient(create_app(net, clock))
    db = Database(":memory:", clock)

    # Map inventory IPs back to simulator device names
    ip_to_name = {
        "172.20.20.10": "dist1",
        "172.20.20.11": "sw1",
        "172.20.20.12": "sw2",
        "172.20.20.13": "sw3",
        "172.20.20.14": "sw4",
    }

    def fake_connect(**kwargs):
        return FakeNetmikoSession(net, ip_to_name[kwargs["host"]])

    ssh = SshLabDriver(
        inventory_path="lab/inventory.json",
        username="admin",
        password="env-password",
        write_allowlist=["sw1", "sw2"],
        connect_fn=fake_connect,
    )
    dnac = DnacHttpDriver("http://sim", client=client)
    hybrid = HybridDnacSshDriver(dnac, ssh)
    tools = NetworkTools(hybrid, db)

    # Fault injection requires BOTH WRITE_ALLOWLIST membership AND explicit confirmation
    settings = Settings(
        target_mode="lab",
        lab_inventory="lab/inventory.json",
        write_allowlist=["sw1", "sw2"],
    )
    with pytest.raises(WriteNotAllowedError):
        inject_lab_fault(settings, "sw4", "ADMIN_SHUTDOWN", "Gi1/0/5", confirmed=True, ssh_driver=ssh)
    with pytest.raises(ConfirmationRequiredError):
        inject_lab_fault(settings, "sw1", "ADMIN_SHUTDOWN", "Gi1/0/5", confirmed=False, ssh_driver=ssh)

    # Confirmed fault injection over SSH shuts down sw1 Gi1/0/5
    inject_lab_fault(settings, "sw1", "ADMIN_SHUTDOWN", "Gi1/0/5", confirmed=True, ssh_driver=ssh)
    # Hybrid read goes over DNAC Command Runner -> sees Gi1/0/5 down
    assert tools.get_interface_counters("sw1")["GigabitEthernet1/0/5"]["admin_status"] == "DOWN"

    # Hybrid write goes over SSH -> backup, apply PB_INTF_NO_SHUT, verify up, and rollback!
    bk = tools.backup_running_config("sw1", incident_id=1)
    tools.apply_playbook("sw1", "PB_INTF_NO_SHUT", backup_id=bk["backup_id"],
                         params={"interface": "Gi1/0/5"}, incident_id=1)
    assert tools.get_interface_counters("sw1")["GigabitEthernet1/0/5"]["oper_status"] == "up"
    rb = tools.rollback_config("sw1", backup_id=bk["backup_id"], incident_id=1)
    assert rb["hash_verified"] is True

    # Read-only DNAC probe verifies inventory, health, topology and show version without writing
    probe = probe_dnac_readonly(Settings(dnac_base_url="http://sim"), client=client)
    assert probe["devices"] == 5 and probe["topology_links"] == 4
    assert "Cisco IOS XE" in probe["sample_show_version"]


def test_private_vpn_dnac_ssl_and_offline_capture(tmp_path):
    from intellinet.lab_faults import capture_dnac_session

    # Private VPN IP (Cisco Catalyst Center Sandbox 10.10.20.85) permits DNAC_VERIFY_SSL=false
    vpn_cfg = Settings(
        target_mode="dnac",
        dashboard_runtime="service",
        dnac_base_url="https://10.10.20.85",
        dnac_username="administrator",
        dnac_password="sandbox-password",
        dnac_verify_ssl=False,
        llm_provider="rules",
        write_allowlist=[],
    )
    vpn_cfg.validate()

    # Public hostname still enforces DNAC_VERIFY_SSL=true
    pub_cfg = Settings(
        target_mode="dnac",
        dashboard_runtime="service",
        dnac_base_url="https://catalyst.example.com",
        dnac_username="administrator",
        dnac_password="sandbox-password",
        dnac_verify_ssl=False,
        llm_provider="rules",
    )
    with pytest.raises(ValueError):
        pub_cfg.validate()

    # Capture real DNAC telemetry over VPN into a standalone SQLite DB for offline inspection
    clock = VirtualClock(1_700_000_000.0)
    net = Network(clock.now)
    client = TestClient(create_app(net, clock))
    cap_db = str(tmp_path / "catalyst_live.db")
    summary = capture_dnac_session(vpn_cfg, db_path=cap_db, client=client)
    assert summary["devices_polled"] == 5
    stored = Database(cap_db)
    assert len(stored.latest_samples()) == 5
    stored.close()

