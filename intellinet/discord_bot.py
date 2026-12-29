"""Discord Bot & Outbox Dispatcher (Slide 8: Alerts, One-Tap Approve, Escalations).

Reads pending notifications from the SQLite `outbox` table and posts them to
Discord:
  - Interactive `discord.py` bot (`DISCORD_BOT_TOKEN` + `DISCORD_CHANNEL_ID`)
    attaches one-tap **Approve Fix** / **Reject & Escalate** buttons to
    `APPROVAL_REQUEST` messages and writes operator decisions back to `approvals`.
  - Optional webhook fallback (`DISCORD_WEBHOOK_URL`) delivers rich embeds when
    no bot token is configured (operators can still approve from the NOC dashboard).

Run standalone:  python -m intellinet.discord_bot
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import discord
import httpx

from .config import Settings
from .db import Database

COLORS = {
    "ALERT": 0xF39C12,
    "APPROVAL_REQUEST": 0xE67E22,
    "RESOLVED": 0x2ECC71,
    "ROLLBACK": 0xE74C3C,
    "ESCALATION": 0xC0392B,
}


def format_outbox_embed(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Build a Discord-compatible embed dictionary from an outbox row."""
    iid = payload.get("incident_id", "?")
    dev = payload.get("device", "unknown")
    iface = payload.get("interface") or "device-wide"
    color = COLORS.get(kind, 0x58A6FF)

    if kind == "APPROVAL_REQUEST":
        reasons = "\n".join(f"• {r}" for r in payload.get("risk_reasons", []))
        return {
            "title": f"⚠️ One-Tap Approval Required — Incident #{iid}",
            "color": color,
            "description": payload.get("root_cause", ""),
            "fields": [
                {"name": "Device / Target", "value": f"`{dev}` (`{iface}`)", "inline": True},
                {"name": "Issue / Cause", "value": f"`{payload.get('issue_type')}` / `{payload.get('root_cause_category')}`", "inline": True},
                {"name": "Proposed Playbook", "value": f"`{payload.get('playbook_id')}`", "inline": True},
                {"name": "Why High Risk", "value": reasons or "High-risk tier", "inline": False},
            ],
        }

    if kind == "RESOLVED":
        return {
            "title": f"✅ Incident #{iid} Resolved ({payload.get('resolution', 'AUTO')})",
            "color": color,
            "description": payload.get("verify_reason", "Verified with fresh telemetry."),
            "fields": [
                {"name": "Device / Target", "value": f"`{dev}` (`{iface}`)", "inline": True},
                {"name": "Playbook", "value": f"`{payload.get('playbook_id')}`", "inline": True},
                {"name": "MTTR", "value": f"{payload.get('mttr_s', 0)} s", "inline": True},
            ],
        }

    if kind == "ROLLBACK":
        rb = payload.get("rollback") or {}
        return {
            "title": f"Rollback {'verified' if rb.get('hash_verified') else 'unconfirmed'} — Incident #{iid}",
            "color": color,
            "description": f"Verification failed: {payload.get('verify_reason')}",
            "fields": [
                {"name": "Device", "value": f"`{dev}`", "inline": True},
                {"name": "Attempted playbook", "value": f"`{payload.get('playbook_id')}`", "inline": True},
                {"name": "Config SHA-256 Verified", "value": str(rb.get("hash_verified", False)), "inline": True},
            ],
        }

    if kind == "ESCALATION":
        return {
            "title": f"🚨 Escalated to Network Operator — Incident #{iid}",
            "color": color,
            "description": payload.get("reason", "Manual intervention required."),
            "fields": [
                {"name": "Device / Target", "value": f"`{dev}` (`{iface}`)", "inline": True},
                {"name": "Diagnosed Cause", "value": f"`{payload.get('root_cause_category')}`", "inline": True},
                {"name": "Evidence Attached", "value": f"{payload.get('evidence_count', 0)} artifact(s) in NOC dashboard", "inline": True},
            ],
        }

    # ALERT (baseline or general alert)
    return {
        "title": f"🔔 Network Incident #{iid} — {dev}",
        "color": color,
        "description": payload.get("root_cause") or payload.get("summary") or "Anomaly detected.",
        "fields": [
            {"name": "Device / Target", "value": f"`{dev}` (`{iface}`)", "inline": True},
            {"name": "Issue Type", "value": f"`{payload.get('issue_type')}`", "inline": True},
        ],
    }


def handle_button_decision(
    db: Database,
    settings: Settings,
    incident_id: int,
    decision: str,
    user_id: str,
    user_name: str,
) -> tuple[bool, str]:
    """Process an operator's Approve / Reject button click with authorization checks."""
    allowed = set(settings.discord_approver_ids)
    if str(user_id) not in allowed or decision not in {"APPROVED", "REJECTED"}:
        db.audit(
            "approval", "OPERATOR", "unauthorized_click", incident_id=incident_id, ok=False,
            detail={"user_id": str(user_id), "user_name": user_name, "attempted": decision},
        )
        return False, "⛔ You are not in `DISCORD_APPROVER_IDS` for high-risk network changes."

    ok = db.decide_approval(incident_id, decision, f"{user_name} ({user_id})", "discord")
    if not ok:
        return False, f"⚠️ Incident #{incident_id} approval was already decided or expired."
    verb = "Approved" if decision == "APPROVED" else "Rejected (escalating to human)"
    return True, f"{'✅' if decision == 'APPROVED' else '🛑'} {verb} by **{user_name}**."


def flush_outbox_via_webhook(
    db: Database,
    webhook_url: str,
    client: httpx.Client | None = None,
) -> int:
    """Deliver unsent outbox rows to a Discord webhook URL (alert/fallback mode)."""
    if not webhook_url:
        return 0
    own_client = client is None
    http = client or httpx.Client(timeout=10.0)
    sent = 0
    try:
        for row in db.unsent():
            payload = json.loads(row["payload"])
            embed = format_outbox_embed(row["kind"], payload)
            if row["kind"] == "APPROVAL_REQUEST":
                embed["footer"] = {"text": "Approve or reject this fix in the Streamlit NOC Dashboard."}
            for attempt in range(2):
                try:
                    response = http.post(webhook_url, json={"embeds": [embed]}, timeout=10)
                    if response.status_code < 300:
                        db.mark_sent(row["id"], f"webhook:{response.status_code}")
                        sent += 1
                        break
                    if response.status_code not in (429, 502, 503, 504):
                        break
                except httpx.TransportError:
                    pass
                if attempt == 0:
                    time.sleep(0.2)
    finally:
        if own_client:
            http.close()
    return sent


class ApprovalView(discord.ui.View):
    """Interactive Discord buttons for one-tap operator approval.

    Interaction handling is dispatched centrally in `IntelliNetDiscordBot.on_interaction`
    so concurrent multi-fault approvals and buttons sent before a bot restart never
    lose their listener or miss Discord's 3-second acknowledgement deadline.
    """

    def __init__(
        self,
        db: Database | None = None,
        settings: Settings | None = None,
        incident_id: int = 0,
        *,
        disabled: bool = False,
    ):
        super().__init__(timeout=None)
        self.db = db
        self.settings = settings
        self.incident_id = incident_id

        self.add_item(
            discord.ui.Button(
                label="Approve Fix",
                style=discord.ButtonStyle.success,
                custom_id=f"intellinet:approve:{incident_id}",
                disabled=disabled,
            )
        )
        self.add_item(
            discord.ui.Button(
                label="Reject & Escalate",
                style=discord.ButtonStyle.danger,
                custom_id=f"intellinet:reject:{incident_id}",
                disabled=disabled,
            )
        )


class EscalationView(discord.ui.View):
    """One-tap button allowing the operator to clear & verify an escalated fault in simulator mode."""

    def __init__(self, incident_id: int, *, disabled: bool = False):
        super().__init__(timeout=None)
        self.add_item(
            discord.ui.Button(
                label="Resolve Escalation (Sim Fix)",
                style=discord.ButtonStyle.primary,
                custom_id=f"intellinet:resolve:{incident_id}",
                disabled=disabled,
            )
        )


def resolve_escalated_via_sim(db: Database, settings: Settings, incident_id: int, user_id: str, user_name: str) -> tuple[bool, str]:
    allowed = set(settings.discord_approver_ids)
    if str(user_id) not in allowed:
        db.audit("approval", "OPERATOR", "unauthorized_click", incident_id=incident_id, ok=False,
                 detail={"user_id": str(user_id), "user_name": user_name, "attempted": "RESOLVE_ESCALATION"})
        return False, "⛔ You are not in `DISCORD_APPROVER_IDS`."
    if settings.target_mode != "sim":
        return False, "⚠️ One-tap fault clearing is only available in simulator mode."
    inc = db.get_incident(incident_id)
    if not inc or inc["status"] != "ESCALATED":
        return False, f"⚠️ Incident #{incident_id} is already resolved or not escalated."

    from .collector import TelemetryCollector
    from .drivers import SimDriver
    from .mcp_server import NetworkTools
    from .safety import SafetyCoordinator

    auth = (settings.sim_username, settings.sim_password) if settings.sim_username else None
    r = httpx.post(
        settings.sim_base_url.rstrip("/") + "/sim/faults/clear",
        json={"device": inc["device"], "issue_type": inc["issue_type"], "interface": inc["interface"]},
        timeout=settings.http_timeout_s,
        auth=auth,
    )
    r.raise_for_status()
    drv = SimDriver(
        base_url=settings.sim_base_url,
        username=settings.sim_username,
        password=settings.sim_password,
        write_allowlist=settings.write_allowlist,
    )
    try:
        tools = NetworkTools(drv, db)
        collector = TelemetryCollector(tools, db, db.clock)
        safety = SafetyCoordinator(settings, db, tools, collector)
        ok, res = safety.resolve_escalated(incident_id, f"{user_name} ({user_id})", "discord")
    finally:
        drv.close()
    if not ok:
        return False, f"❌ Fresh telemetry check still failed: {res.get('reason')}"
    return True, f"🛠️ Escalation resolved & verified with fresh telemetry by **{user_name}**."


class IntelliNetDiscordBot(discord.Client):
    def __init__(self, settings: Settings, db: Database):
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.settings = settings
        self.db = db
        self._pump_task: asyncio.Task | None = None

    async def setup_hook(self) -> None:
        self._pump_task = asyncio.create_task(self._outbox_loop())

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        if interaction.type != discord.InteractionType.component:
            return
        data = interaction.data or {}
        custom_id = str(data.get("custom_id") or "")
        parts = custom_id.split(":")
        if len(parts) != 3 or parts[0] != "intellinet" or parts[1] not in ("approve", "reject", "resolve"):
            return
        if not parts[2].isdigit():
            return

        incident_id = int(parts[2])
        try:
            await interaction.response.defer()
        except discord.HTTPException:
            return

        if parts[1] == "resolve":
            ok, msg = await asyncio.to_thread(
                resolve_escalated_via_sim,
                self.db,
                self.settings,
                incident_id,
                str(interaction.user.id),
                interaction.user.display_name,
            )
            try:
                if ok:
                    await interaction.edit_original_response(
                        content=msg,
                        view=EscalationView(incident_id=incident_id, disabled=True),
                    )
                else:
                    await interaction.followup.send(msg, ephemeral=True)
            except discord.HTTPException:
                pass
            return

        decision = "APPROVED" if parts[1] == "approve" else "REJECTED"

        ok, msg = await asyncio.to_thread(
            handle_button_decision,
            self.db,
            self.settings,
            incident_id,
            decision,
            str(interaction.user.id),
            interaction.user.display_name,
        )
        try:
            if ok:
                await interaction.edit_original_response(
                    content=msg,
                    view=ApprovalView(incident_id=incident_id, disabled=True),
                )
            else:
                if "already decided or expired" in msg:
                    await interaction.edit_original_response(
                        view=ApprovalView(incident_id=incident_id, disabled=True),
                    )
                await interaction.followup.send(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    async def _outbox_loop(self) -> None:  # pragma: no cover
        await self.wait_until_ready()
        channel_id = int(self.settings.discord_channel_id)
        while not self.is_closed():
            try:
                channel = self.get_channel(channel_id) or await asyncio.wait_for(self.fetch_channel(channel_id), 10)
                if not isinstance(channel, discord.abc.Messageable):
                    raise ValueError("Discord channel cannot receive alerts")
                unsent_rows = await asyncio.to_thread(self.db.unsent)
                for row in unsent_rows:
                    payload = json.loads(row["payload"])
                    embed = discord.Embed.from_dict(format_outbox_embed(row["kind"], payload))
                    if row["kind"] == "APPROVAL_REQUEST":
                        view: discord.ui.View | None = ApprovalView(self.db, self.settings, int(payload["incident_id"]))
                    elif row["kind"] == "ESCALATION" and self.settings.target_mode == "sim":
                        view = EscalationView(int(payload["incident_id"]))
                    else:
                        view = None
                    send = channel.send(embed=embed, view=view) if view else channel.send(embed=embed)
                    msg = await asyncio.wait_for(send, timeout=10)
                    await asyncio.to_thread(self.db.mark_sent, row["id"], str(msg.id))
            except (discord.HTTPException, OSError, ValueError, TimeoutError):
                await asyncio.to_thread(
                    self.db.audit, "notification", "DISCORD", "delivery_deferred", ok=False
                )
                await asyncio.sleep(8)
            await asyncio.sleep(2)

    async def close(self) -> None:
        if self._pump_task:
            self._pump_task.cancel()
            await asyncio.gather(self._pump_task, return_exceptions=True)
        await super().close()


def main() -> None:  # pragma: no cover
    settings = Settings.from_env()
    db = Database(settings.db_path)
    if not settings.discord_bot_token or not settings.discord_channel_id:
        raise SystemExit(
            "Set DISCORD_BOT_TOKEN and DISCORD_CHANNEL_ID in .env to run the interactive Discord bot."
        )
    bot = IntelliNetDiscordBot(settings, db)
    try:
        bot.run(settings.discord_bot_token, log_handler=None)
    finally:
        db.close()


if __name__ == "__main__":  # pragma: no cover
    main()
