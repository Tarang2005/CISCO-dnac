# Intelli-Net panel walkthrough

Allow about four minutes after startup. Run from the project root with the [dependencies installed](README.md#start-the-demo-in-powershell).

```powershell
python -m intellinet.demo
```

Wait for the four-incident check and open [the local dashboard](http://127.0.0.1:8501). Leave the simulator running. Each launch uses a new temporary database. The initial four tickets are a recorded showcase with one scripted approval. The next two actions demonstrate interactive operation.

## 1. Establish the boundary

Point to **Simulated DNA Center**, **Closed loop**, the virtual-time note and component health. Say “This is a deterministic, stateful simulation. A change updates the switch model. We poll again to find out whether the fault actually cleared. Today’s diagnosis comes from rules.”

## 2. Approve an uplink repair

1. Choose **sw1** and **Interface Down — Uplink Trunk Shut Gi1/0/1**. Select **Pause at VERIFYING step**. Click **Inject Fault & Run Loop**.
2. Show the active ticket. Open **Incidents & RCA** and select the newest sw1 interface failure. Show the trigger, CLI evidence, interface configuration and topology neighbor. The prewritten `PB_INTF_NO_SHUT` matches an administratively down interface.
3. Explain why the uplink promotes a normally low-risk action to high risk. The incident is waiting for a decision. Verify there is no backup or write yet.
4. Click **Approve Fix**. Point to the operator record, backup SHA-256 and **VERIFYING** state. Click **Verify Fresh Telemetry Now**. Show the resolved ticket, connected interface and approval in its timeline. An approval alone does not prove recovery.

## 3. Show failure and recovery of the configuration

1. Choose **sw4** and **Congestion — Priority Overload Gi1/0/1**. Keep the pause enabled. Inject the fault. Show output drops and the selected `PB_APPLY_QOS_SHAPE`.
2. Click **Verify Fresh Telemetry Now**. Priority traffic alone exceeds the model’s capacity. Limiting bulk traffic cannot clear the drops.
3. Select the latest sw4 incident. Show failed verification, rollback hash comparison and **ESCALATED**. The configuration was restored. The congestion remains for a human to investigate. Use **Guardrail Audit Log** to show the order of events.
4. If the UI says rollback is unconfirmed, report that outcome and require manual inspection. Never describe the network as recovered on the basis of a backup or an attempted change.

## 4. Compare the two modes

Open **Baseline vs Intelli-Net Evaluation**. The supplied rules run detects 3/12 in monitoring-only mode and 12/12 in closed loop. The latter has four unattended repairs, four approved repairs, two verified rollbacks and two manual-only cases. The baseline’s 480 s is a modeling assumption. The closed-loop mean of 27.5 virtual seconds includes resolved trials only. Neither figure measures real operator or hardware performance.

**Optional challenge** — Inject **High CPU — ARP Punt Flood** on sw2 and choose **Reject & Escalate**. Show the operator decision and absence of a backup or write.

**Repeatability** — Ctrl+C stops Streamlit. Run the launcher again for an independent session. The four-fault button resets the virtual network while keeping prior closed tickets. The separate reset control deletes simulation history only after confirmation. For a terminal check, use `python -m intellinet.demo --check`.

**Compose variant** — Use `docker compose up --build` with Docker running. The service engine uses wall time. Inject a preset, use **Refresh service data** after two polls, approve the uplink, then refresh after verification. The manual time controls are embedded-only. Run the benchmark from the sidebar if its tab is empty.
