import httpx

from intellinet.clock import VirtualClock
from intellinet.config import Settings
from intellinet.db import Database
from intellinet.discord_bot import (
    flush_outbox_via_webhook,
    format_outbox_embed,
    handle_button_decision,
)


def test_embed_formatting_and_approver_authorization():
    clock = VirtualClock(1_700_000_000.0)
    db = Database(":memory:", clock)
    settings = Settings(discord_approver_ids=["11111", "22222"])

    db.request_approval(42)
    embed = format_outbox_embed("APPROVAL_REQUEST", {
        "incident_id": 42,
        "device": "sw1",
        "interface": "GigabitEthernet1/0/1",
        "issue_type": "INTERFACE_FAILURE",
        "root_cause_category": "ADMIN_SHUTDOWN",
        "root_cause": "Uplink administratively shut down.",
        "playbook_id": "PB_INTF_NO_SHUT",
        "risk_reasons": ["Target port is an inter-switch trunk/uplink"],
    })
    assert "Incident #42" in embed["title"]
    assert any("PB_INTF_NO_SHUT" in f["value"] for f in embed["fields"])

    # Unauthorized Discord user is blocked and audited
    ok, msg = handle_button_decision(db, settings, 42, "APPROVED", "99999", "intruder")
    assert ok is False and "not in" in msg
    assert db.pending_approval(42) is not None

    # Authorized operator approves -> updates DB; second click cannot double-decide
    ok2, msg2 = handle_button_decision(db, settings, 42, "APPROVED", "11111", "tarang")
    assert ok2 is True and "Approved" in msg2
    assert db.latest_approval(42)["decision"] == "APPROVED"

    ok3, _ = handle_button_decision(db, settings, 42, "REJECTED", "22222", "pranav")
    assert ok3 is False


def test_webhook_outbox_delivery():
    clock = VirtualClock(1_700_000_000.0)
    db = Database(":memory:", clock)
    db.enqueue("RESOLVED", 1, {
        "incident_id": 1, "device": "sw2", "interface": "Gi1/0/6",
        "playbook_id": "PB_INTF_AUTONEG", "resolution": "AUTO", "mttr_s": 20.0,
    })
    delivered = []

    def handler(request: httpx.Request) -> httpx.Response:
        delivered.append(request.read().decode())
        return httpx.Response(204)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    count = flush_outbox_via_webhook(db, "https://discord.example/webhook", client=client)
    assert count == 1
    assert db.unsent() == []
    assert "PB_INTF_AUTONEG" in delivered[0]


def test_simultaneous_discord_interactions_defer_immediately_and_resolve_both():
    import asyncio
    from types import SimpleNamespace
    import discord
    from intellinet.discord_bot import IntelliNetDiscordBot

    clock = VirtualClock(1_700_000_000.0)
    db = Database(":memory:", clock)
    settings = Settings(discord_approver_ids=["11111"])
    db.request_approval(101)
    db.request_approval(102)
    bot = IntelliNetDiscordBot(settings, db)

    def fake_interaction(custom_id: str, user_id: str = "11111"):
        calls = []

        async def defer():
            calls.append("defer")

        async def edit_original_response(**kwargs):
            calls.append(("edit", kwargs))

        async def followup_send(msg, ephemeral=False):
            calls.append(("followup", msg, ephemeral))

        inter = SimpleNamespace(
            type=discord.InteractionType.component,
            data={"custom_id": custom_id},
            user=SimpleNamespace(id=user_id, display_name="Mambo"),
            response=SimpleNamespace(defer=defer),
            edit_original_response=edit_original_response,
            followup=SimpleNamespace(send=followup_send),
        )
        return inter, calls

    async def run_both():
        i1, c1 = fake_interaction("intellinet:approve:101")
        i2, c2 = fake_interaction("intellinet:approve:102")
        await asyncio.gather(bot.on_interaction(i1), bot.on_interaction(i2))
        # Second click on already-decided 101 disables stale buttons and sends ephemeral warning
        i1_dup, c1_dup = fake_interaction("intellinet:approve:101")
        await bot.on_interaction(i1_dup)
        return c1, c2, c1_dup

    c1, c2, c1_dup = asyncio.run(run_both())
    assert c1[0] == "defer" and c1[1][0] == "edit"
    assert c2[0] == "defer" and c2[1][0] == "edit"
    assert db.latest_approval(101)["decision"] == "APPROVED"
    assert db.latest_approval(102)["decision"] == "APPROVED"
    assert c1_dup[0] == "defer" and any(x[0] == "followup" for x in c1_dup[1:])

