# Panel FAQ

### Is this just mock data?

The network is simulated. Its state changes over time. A mismatched interface accumulates errors, a down trunk affects its peer, and persistent overload continues after an ineffective policy change. The detector, database, decision logic and verifier process those observations. The simulation is deterministic for a fixed input sequence and clock. It does not reproduce every IOS or physical behavior.

### How is this different from Cisco DNA Center?

The controller is a possible source of telemetry and read-only evidence. Intelli-Net implements a research workflow around that information. It selects a bounded response, requires approval where appropriate, checks fresh observations and records the outcome. Device changes in an authorized hybrid lab would travel over SSH.

### Why would anyone use this?

An operator can inspect why a fault triggered, review the proposed action and see whether it helped. A research team can replay identical faults and compare failure handling with an alert-only baseline. Operational savings and reliability at scale remain unmeasured.

### What happens if the AI gives a bad answer?

Invalid JSON, extra commands, unsupported playbooks, mismatched targets and inconsistent causes fail validation. The existing rules can independently diagnose the evidence. A valid low-confidence answer is escalated. Even a plausible, well-formed answer can be wrong, so separate safety checks, approval and fresh verification remain necessary. The model cannot submit executable CLI.

### Can it work without an LLM?

Yes. The one-command demo uses deterministic rules. The compatible chat path is optional and the future model belongs to a separate team. Benchmark results from rules do not validate model accuracy.

### What happens when remediation fails?

A blocked action stops before a change. If a write may have happened, or a fresh poll fails to confirm recovery, the coordinator attempts restoration and compares the running configuration’s SHA-256. It records the outcome and escalates. If the restore fails or the hash differs, a human must check the device. A restored configuration does not fix a physical fault.

### Has it been tested on real hardware?

No physical Cisco devices or live DNA Center were tested in this work. The suite uses a stateful simulator, test HTTP clients and fake SSH sessions. A local integration check also exercised separate HTTP simulator, engine and dashboard processes. A licensed owned lab, authorized access and an independent operator are needed for the next validation stage.

### Why does monitoring-only sometimes detect a fault sooner?

Its single overall-health threshold can alert at the first poll. The closed loop waits for two consecutive observations. Detection latency is averaged over detected cases only. Always compare detection coverage alongside time. The manual closure delay and scripted approval delay are explicit experimental assumptions.
