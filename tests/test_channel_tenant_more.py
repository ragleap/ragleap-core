"""Multi-tenant: WhatsApp and Discord messages are handled as the tenant of the active person whose number or channel is linked, the same
way as Telegram (tests/test_channel_tenant.py): an unlinked sender stays with the default tenant, a failed lookup or a suspended tenant
means the message is ignored, flag off nothing changes. Real database (db/schema.sql applied)."""
import importlib
import random

import pytest

from core import channel_tenant, document_store, tenant, users

MARK = "pytest-chtm-"
# (channel, router module, the value linked, other spellings the provider sends for the same sender)
CASES = {
    "whatsapp": ("channels.whatsapp.router", "+1555{n}", ["+1555{n}", "1555{n}"]),
    "discord": ("channels.discord.router", "77{n}", ["77{n}", None]),
}


def _sql(sql, args=()):
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        conn.commit()
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    users._clear_cache()
    yield
    users._clear_cache()
    _sql("DELETE FROM user_channels WHERE user_id IN (SELECT id FROM users WHERE name LIKE %s)", (MARK + "%",))
    _sql("DELETE FROM users WHERE name LIKE %s", (MARK + "%",))


def _setup(channel, who, monkeypatch):
    mod_name, link, spellings = CASES[channel]
    n = random.randint(1_000_000, 9_999_999)
    link = link.format(n=n)
    with tenant.use_tenant(who):
        u = users.create_user(MARK + who + str(n), "owner")
        users.link_channel(u["id"], channel, link)
    mod = importlib.import_module(mod_name)
    seen = []
    monkeypatch.setattr(mod, "_handle_incoming_message", lambda *a, **k: seen.append((a[0], tenant.current_tenant())) or "answer")
    return mod, [s.format(n=n) if s else None for s in spellings], seen, n


@pytest.mark.parametrize("channel", sorted(CASES))
def test_a_linked_sender_is_handled_as_its_tenant_whatever_the_spelling(channel, monkeypatch):
    mod, spellings, seen, _ = _setup(channel, "acme", monkeypatch)
    sent = [s for s in spellings if s]
    if channel == "discord":
        sent.append(int(sent[0]))                                   # Discord ids arrive as numbers too
    for value in sent:
        assert mod.handle_incoming_message(value, "hello") == "answer"
    assert [t for _, t in seen] == ["acme"] * len(sent)
    assert tenant.current_tenant() == "default"                       # the scope ended


@pytest.mark.parametrize("channel", sorted(CASES))
def test_an_unlinked_sender_stays_with_the_default_tenant(channel, monkeypatch):
    mod, _, seen, _ = _setup(channel, "acme", monkeypatch)
    assert mod.handle_incoming_message("12345", "hello") == "answer"
    assert seen == [("12345", "default")]


@pytest.mark.parametrize("channel", sorted(CASES))
def test_a_failed_lookup_ignores_the_message(channel, monkeypatch):
    mod, spellings, seen, _ = _setup(channel, "acme", monkeypatch)
    monkeypatch.setattr(users, "channel_tenant", lambda *a: (_ for _ in ()).throw(RuntimeError("db down")))
    assert mod.handle_incoming_message(spellings[0], "hello") == "" and seen == []


@pytest.mark.parametrize("channel", sorted(CASES))
def test_a_suspended_tenants_message_is_ignored(channel, monkeypatch):
    mod, spellings, seen, _ = _setup(channel, "acme", monkeypatch)
    monkeypatch.setattr(tenant, "is_active", lambda t: t != "acme")
    assert mod.handle_incoming_message(spellings[0], "hello") == "" and seen == []
    assert mod.handle_incoming_message("12345", "hello") == "answer"       # others are served


@pytest.mark.parametrize("channel", sorted(CASES))
def test_flag_off_nothing_is_looked_up(channel, monkeypatch):
    mod, spellings, seen, _ = _setup(channel, "acme", monkeypatch)
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    monkeypatch.setattr(users, "channel_tenant", lambda *a: (_ for _ in ()).throw(AssertionError("looked up")))
    assert mod.handle_incoming_message(spellings[0], "hello") == "answer" and seen == [(spellings[0], "default")]


@pytest.mark.parametrize("channel", sorted(CASES))
def test_the_unsafe_database_refuses_another_tenants_message(channel, monkeypatch):
    from core import tenant_guard
    mod, spellings, seen, _ = _setup(channel, "acme", monkeypatch)
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "on")
    tenant_guard.reset()
    assert mod.handle_incoming_message(spellings[0], "hello") == "" and seen == []
    assert mod.handle_incoming_message("12345", "hello") == "answer"
    tenant_guard.reset()


def test_the_real_handler_runs_inside_the_tenant_end_to_end(monkeypatch):
    """Not a stand-in for the inner function: the real Discord handler asks and sends, and `ask` sees the tenant."""
    from channels.discord import router
    with tenant.use_tenant("acme"):
        u = users.create_user(MARK + "e2e", "owner")
        users.link_channel(u["id"], "discord", "88000111")
    seen, sent = [], []
    monkeypatch.setattr(router, "ask", lambda text, role=None: seen.append(tenant.current_tenant()) or {"answer": "hi"})
    monkeypatch.setattr(router, "send_discord_message", lambda cid, text: sent.append((str(cid), text)) or True)
    monkeypatch.setattr(router, "process_approval_from", lambda *a, **k: None)
    monkeypatch.setattr(router, "call_n8n_workflows", lambda **k: None)
    from core import autonomy
    monkeypatch.setitem(router.TOOL_REGISTRY, "escalate_to_owner", type("T", (), {"handler": staticmethod(lambda **k: None)})())
    assert router.handle_incoming_message("88000111", "what is up") == "hi"
    assert seen == ["acme"] and sent == [("88000111", "hi")]


def test_discord_keeps_the_private_flag(monkeypatch):
    from channels.discord import router
    got = []
    monkeypatch.setattr(router, "process_approval_from", lambda ch, cid, text, private=True: got.append(private) or "ok")
    monkeypatch.setattr(router, "send_discord_message", lambda *a: True)
    router.handle_incoming_message("12345", "yes 1", private=False)
    router.handle_incoming_message("12345", "yes 1")
    assert got == [False, True]
