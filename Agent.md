# Intelli-Net

- Secrets live in .env. Never read, edit or hardcode them.
- LLM picks only from allowlisted playbooks, never writes CLI.
- Back up before changes, verify after, roll back on failure.
- DNA Center Command Runner is read-only; lab fixes go over SSH.
- Never claim a fix worked without fresh telemetry.
- Ask before running anything that changes a device.
- One phase at a time, with tests.