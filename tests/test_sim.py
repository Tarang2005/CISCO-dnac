import json
from fastapi.testclient import TestClient

from intellinet.clock import VirtualClock
from intellinet.sim.model import Network
from intellinet.sim.server import create_app


def make_client():
    clock = VirtualClock(1_700_000_000.0)
    net = Network(clock.now)
    app = create_app(net, clock)
    return TestClient(app), net, clock


def auth_headers(client: TestClient) -> dict:
    r = client.post("/dna/system/api/v1/auth/token")
    assert r.status_code == 200
    return {"X-Auth-Token": r.json()["Token"]}


def run_cmd_runner(client: TestClient, headers: dict, uuid: str, commands: list[str]) -> dict:
    r = client.post(
        "/dna/intent/api/v1/network-device-poller/cli/read-request",
        headers=headers,
        json={"commands": commands, "deviceUuids": [uuid]},
    )
    assert r.status_code == 200
    task_id = r.json()["response"]["taskId"]
    t = client.get(f"/dna/intent/api/v1/task/{task_id}", headers=headers).json()["response"]
    file_id = json.loads(t["progress"])["fileId"]
    f = client.get(f"/dna/intent/api/v1/file/{file_id}", headers=headers).json()
    return f[0]["commandResponses"]


def test_dnac_endpoints_and_read_only_command_runner():
    client, net, clock = make_client()
    # Unauthenticated call fails
    assert client.get("/dna/intent/api/v1/device-health").status_code == 401

    headers = auth_headers(client)
    devs = client.get("/dna/intent/api/v1/network-device", headers=headers).json()["response"]
    assert len(devs) == 5
    sw1 = next(d for d in devs if d["hostname"] == "sw1")

    health = client.get("/dna/intent/api/v1/device-health", headers=headers).json()["response"]
    assert all(h["overallHealth"] == 100 for h in health)

    ifaces = client.get(
        f"/dna/intent/api/v1/interface/network-device/{sw1['id']}", headers=headers
    ).json()["response"]
    gi1 = next(i for i in ifaces if i["portName"] == "GigabitEthernet1/0/1")
    assert gi1["status"] == "up" and gi1["portMode"] == "trunk"

    topo = client.get("/dna/intent/api/v1/topology/physical-topology", headers=headers).json()["response"]
    assert len(topo["nodes"]) == 5 and len(topo["links"]) == 4

    # Command Runner permits show commands and blacklists write commands
    res = run_cmd_runner(
        client, headers, sw1["id"], ["show processes cpu sorted", "configure terminal", "undebug all"]
    )
    assert "show processes cpu sorted" in res["SUCCESS"]
    assert "configure terminal" in res["BLACKLISTED"]
    assert "undebug all" in res["BLACKLISTED"]


def test_all_four_fault_physics_and_remediation_via_ssh():
    client, net, clock = make_client()
    headers = auth_headers(client)
    sw2_uuid = net.devices["sw2"].uuid

    # 1. HIGH_CPU (DEBUG_ENABLED) -> fixed by undebug all
    client.post("/sim/faults", json={"device": "sw2", "issue_type": "HIGH_CPU", "cause": "DEBUG_ENABLED"})
    h = next(d for d in client.get("/dna/intent/api/v1/device-health", headers=headers).json()["response"]
             if d["name"] == "sw2")
    assert h["cpuUtilization"] > 80.0
    r = client.post("/sim/ssh/sw2", json={"mode": "exec", "commands": ["undebug all"]})
    assert r.json()["ok"] is True
    h2 = next(d for d in client.get("/dna/intent/api/v1/device-health", headers=headers).json()["response"]
              if d["name"] == "sw2")
    assert h2["cpuUtilization"] < 30.0

    # 2. PACKET_LOSS (DUPLEX_MISMATCH) -> counters accumulate errors, fixed by duplex/speed auto
    client.post("/sim/faults", json={
        "device": "sw2", "issue_type": "PACKET_LOSS", "cause": "DUPLEX_MISMATCH",
        "interface": "GigabitEthernet1/0/6",
    })
    client.post("/sim/clock/advance", json={"seconds": 10})
    out = run_cmd_runner(client, headers, sw2_uuid, ["show interfaces GigabitEthernet1/0/6"])["SUCCESS"]
    assert "Half-duplex" in out["show interfaces GigabitEthernet1/0/6"]
    assert "late collision" in out["show interfaces GigabitEthernet1/0/6"]
    client.post("/sim/ssh/sw2", json={
        "mode": "config",
        "commands": ["interface GigabitEthernet1/0/6", "duplex auto", "speed auto", "end"],
    })
    before_err = net.devices["sw2"].ifaces["GigabitEthernet1/0/6"].counters["in_errors"]
    client.post("/sim/clock/advance", json={"seconds": 10})
    after_err = net.devices["sw2"].ifaces["GigabitEthernet1/0/6"].counters["in_errors"]
    assert after_err == before_err

    # 3. INTERFACE_FAILURE (ERR_DISABLED persistent) -> bounce temporarily clears, then re-arms after 3s
    client.post("/sim/faults", json={
        "device": "sw3", "issue_type": "INTERFACE_FAILURE", "cause": "ERR_DISABLED",
        "interface": "GigabitEthernet1/0/7", "params": {"persistent": True},
    })
    assert not net.devices["sw3"].ifaces["GigabitEthernet1/0/7"].oper_up
    client.post("/sim/ssh/sw3", json={
        "mode": "config",
        "commands": ["interface GigabitEthernet1/0/7", "shutdown", "no shutdown", "end"],
    })
    assert net.devices["sw3"].ifaces["GigabitEthernet1/0/7"].oper_up
    client.post("/sim/clock/advance", json={"seconds": 5})
    assert net.devices["sw3"].ifaces["GigabitEthernet1/0/7"].err_disabled == "bpduguard"

    # 4. CONGESTION + flash backup & configure replace rollback
    client.post("/sim/ssh/sw1", json={"mode": "exec", "commands": ["copy running-config flash:pre.cfg"]})
    client.post("/sim/faults", json={
        "device": "sw1", "issue_type": "CONGESTION", "cause": "BULK_TRAFFIC_UNSHAPED",
        "interface": "GigabitEthernet1/0/1",
    })
    assert net.devices["sw1"].ifaces["GigabitEthernet1/0/1"].rates()["out_drops"] > 0
    client.post("/sim/ssh/sw1", json={
        "mode": "config",
        "commands": ["interface GigabitEthernet1/0/1", "service-policy output INTELLINET-SHAPE-BULK", "end"],
    })
    assert net.devices["sw1"].ifaces["GigabitEthernet1/0/1"].rates()["out_drops"] == 0
    # Rollback via configure replace removes the service-policy
    rb = client.post("/sim/ssh/sw1", json={
        "mode": "exec", "commands": ["configure replace flash:pre.cfg force"]
    })
    assert rb.json()["ok"] is True
    assert net.devices["sw1"].ifaces["GigabitEthernet1/0/1"].policy_out is None
