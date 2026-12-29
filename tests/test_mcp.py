import asyncio
import pytest
from fastapi.testclient import TestClient

from intellinet.clock import VirtualClock
from intellinet.db import Database
from intellinet.drivers import DnacHttpDriver, ReadOnlyDriverError, SimDriver, WriteNotAllowedError
from intellinet.mcp_server import GuardrailError, NetworkTools, create_mcp_server
from intellinet.sim.model import Network
from intellinet.sim.server import create_app


def make_env(allowlist=("sw1", "sw2")):
    clock = VirtualClock(1_700_000_000.0)
    net = Network(clock.now)
    client = TestClient(create_app(net, clock))
    db = Database(":memory:", clock)
    driver = SimDriver(write_allowlist=list(allowlist), client=client)
    tools = NetworkTools(driver, db)
    mcp = create_mcp_server(tools)
    return net, clock, client, db, driver, tools, mcp


def test_mcp_server_registers_all_seven_tools():
    *_, mcp = make_env()
    registered = asyncio.run(mcp.list_tools())
    names = {t.name for t in registered}
    assert names == {
        "get_device_health",
        "get_interface_counters",
        "get_topology",
        "run_show_command",
        "backup_running_config",
        "apply_playbook",
        "rollback_config",
    }


def test_read_only_show_allowlist_and_dnac_read_only_driver():
    net, clock, client, db, driver, tools, mcp = make_env()
    # Allowed show commands work and normalize short interface names
    out = tools.run_show_command("sw1", "show interfaces Gi1/0/1")
    assert "GigabitEthernet1/0/1" in out

    # Disallowed show or write commands are blocked at the MCP boundary
    for bad in [
        "show running-config",                  # full config blocked from LLM read tool
        "configure terminal",
        "undebug all",
        "show interfaces Gi1/0/1 | include CRC",
        "show interfaces Gi1/0/1; reload",
    ]:
        with pytest.raises(GuardrailError):
            tools.run_show_command("sw1", bad)

    # Pure DNAC driver refuses writes even if someone calls it directly
    ro = DnacHttpDriver("http://sim", client=client)
    assert len(ro.get_device_health()) == 5
    with pytest.raises(ReadOnlyDriverError):
        ro.run_write_config("sw1", ["interface GigabitEthernet1/0/5", "no shutdown"])


def test_write_guardrails_allowlist_backup_approval_and_rollback():
    net, clock, client, db, driver, tools, mcp = make_env(allowlist=("sw1",))
    net.inject("sw1", "INTERFACE_FAILURE", "ADMIN_SHUTDOWN", "GigabitEthernet1/0/5")
    iid = db.create_incident(
        device="sw1", ip="10.10.20.175", issue_type="INTERFACE_FAILURE",
        interface="GigabitEthernet1/0/5", status="OPEN", trigger={},
        detected_at=clock.now(), mode="closed_loop",
    )

    # 1. Device not in WRITE_ALLOWLIST -> refused
    with pytest.raises(WriteNotAllowedError):
        tools.backup_running_config("sw3", incident_id=iid)

    # 2. Applying a playbook without a backup -> refused
    with pytest.raises(GuardrailError):
        tools.apply_playbook("sw1", "PB_INTF_NO_SHUT", backup_id=999,
                             params={"interface": "Gi1/0/5"}, incident_id=iid)

    # 3. Valid backup succeeds
    b = tools.backup_running_config("sw1", incident_id=iid)
    assert b["backup_id"] > 0

    # 4. Unknown playbook or injection in interface parameter -> refused
    with pytest.raises(GuardrailError):
        tools.apply_playbook("sw1", "PB_INVENTED_BY_LLM", backup_id=b["backup_id"], incident_id=iid)
    with pytest.raises(GuardrailError):
        tools.apply_playbook("sw1", "PB_INTF_NO_SHUT", backup_id=b["backup_id"],
                             params={"interface": "Gi1/0/5\nreload"}, incident_id=iid)

    # 5. High-risk playbook without operator approval -> refused
    with pytest.raises(GuardrailError):
        tools.apply_playbook("sw1", "PB_APPLY_COPP", backup_id=b["backup_id"], incident_id=iid)

    # 6. Low-risk playbook with valid backup -> executes and brings interface up
    res = tools.apply_playbook("sw1", "PB_INTF_NO_SHUT", backup_id=b["backup_id"],
                               params={"interface": "Gi1/0/5"}, incident_id=iid)
    assert res["ok"] is True
    counters = tools.get_interface_counters("sw1", incident_id=iid)
    assert counters["GigabitEthernet1/0/5"]["oper_status"] == "up"

    # 7. Rollback restores exact pre-change running-config and verifies SHA-256
    rb = tools.rollback_config("sw1", backup_id=b["backup_id"], incident_id=iid)
    assert rb["hash_verified"] is True
    assert tools.get_interface_counters("sw1")["GigabitEthernet1/0/5"]["admin_status"] == "DOWN"

    # 8. Once operator approves, high-risk playbook succeeds
    db.request_approval(iid)
    db.decide_approval(iid, "APPROVED", "tarang", "discord")
    res_hi = tools.apply_playbook("sw1", "PB_APPLY_COPP", backup_id=b["backup_id"], incident_id=iid)
    assert res_hi["ok"] is True
