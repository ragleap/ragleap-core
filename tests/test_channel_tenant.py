"""Multi-tenant: an incoming chat message is handled as the tenant of the active person linked to the chat (never read from the message);
an unlinked chat stays with the default tenant; if the lookup fails the message is ignored. Real database (db/schema.sql applied)."""
import random

import pytest

from core import channel_tenant, document_store, tenant, users

MARK = "pytest-chtn-"


def _sql(sql, args=(), fetch=False):
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        rows = cur.fetchall() if fetch else None
        conn.commit()
        return rows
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


def _chat(who, name="p"):
    """A person in tenant `who` with a Telegram chat linked, made the way the app makes them. Returns (chat id, person)."""
    chat = random.randint(9_000_000, 9_999_999)
    with tenant.use_tenant(who):
        u = users.create_user(MARK + name, "owner")
        users.link_channel(u["id"], "telegram", chat)
    return chat, u


def _update(chat):
    return {"message": {"chat": {"id": chat, "type": "private"}, "from": {"id": chat}, "text": "hello"}}


# ---- the database function and users.channel_tenant ----

def test_the_function_finds_the_tenant_of_an_active_linked_person_only():
    chat, u = _chat("acme")
    rows = _sql("SELECT user_name, user_role, user_tenant FROM ragleap_channel_sender('telegram', %s)", (str(chat),), fetch=True)
    assert rows == [(MARK + "p", "owner", "acme")]
    assert _sql("SELECT count(*) FROM ragleap_channel_sender('telegram', %s)", ("1",), fetch=True) == [(0,)]
    assert _sql("SELECT count(*) FROM ragleap_channel_sender('whatsapp', %s)", (str(chat),), fetch=True) == [(0,)]
    _sql("UPDATE users SET status = 'disabled' WHERE id = %s", (u["id"],))
    assert _sql("SELECT count(*) FROM ragleap_channel_sender('telegram', %s)", (str(chat),), fetch=True) == [(0,)]


def test_channel_tenant_answers_for_any_tenant_and_none_for_nobody():
    c1, _ = _chat("acme", "a")
    c2, _ = _chat("beta", "b")
    assert users.channel_tenant("telegram", c1) == "acme" and users.channel_tenant("telegram", str(c2)) == "beta"
    assert users.channel_tenant("telegram", 1) is None and users.channel_tenant("telegram", "") is None


# ---- the scope ----

def test_flag_off_nothing_is_looked_up(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    monkeypatch.setattr(users, "channel_tenant", lambda *a: (_ for _ in ()).throw(AssertionError("looked up")))
    with channel_tenant.for_sender("telegram", 5):
        assert tenant.current_tenant() == "default"


def test_a_linked_chat_runs_as_its_tenant_and_the_scope_ends():
    chat, _ = _chat("acme")
    with channel_tenant.for_sender("telegram", chat):
        assert tenant.current_tenant() == "acme"
    assert tenant.current_tenant() == "default"


def test_an_unlinked_chat_stays_with_the_default_tenant():
    with channel_tenant.for_sender("telegram", 1):
        assert tenant.current_tenant() == "default"


def test_a_failed_lookup_ignores_the_message(monkeypatch):
    def boom(*a):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(users, "channel_tenant", boom)
    ran = []
    with pytest.raises(channel_tenant.LookupFailed) as e:
        with channel_tenant.for_sender("telegram", 5):
            ran.append(1)
    assert ran == [] and "secret" not in repr(e.value)


def test_a_bad_tenant_from_the_database_is_refused(monkeypatch):
    monkeypatch.setattr(users, "channel_tenant", lambda *a: "Bad Tenant!")
    with pytest.raises(channel_tenant.LookupFailed):
        with channel_tenant.for_sender("telegram", 5):
            pass


def test_an_outer_scope_is_kept_and_not_looked_up_again(monkeypatch):
    monkeypatch.setattr(users, "channel_tenant", lambda *a: (_ for _ in ()).throw(AssertionError("looked up")))
    with tenant.use_tenant("beta"):
        with channel_tenant.for_sender("telegram", 5):
            assert tenant.current_tenant() == "beta"


def test_an_error_in_the_body_is_not_hidden():
    with pytest.raises(ZeroDivisionError):
        with channel_tenant.for_sender("telegram", 1):
            1 / 0


# ---- Telegram ----

@pytest.fixture
def seen(monkeypatch):
    from channels.telegram import router
    log = []
    monkeypatch.setattr(router, "handle_incoming_message", lambda chat, text, private=True: log.append((chat, tenant.current_tenant())))
    return log


def test_handle_update_runs_as_the_tenant_of_the_linked_chat(seen):
    from channels.telegram import router
    c1, _ = _chat("acme", "a")
    c2, _ = _chat("beta", "b")
    assert router.handle_update(_update(c1)) and router.handle_update(_update(c2)) and router.handle_update(_update(1))
    assert seen == [(c1, "acme"), (c2, "beta"), (1, "default")]


def test_handle_update_ignores_a_message_when_the_lookup_fails(seen, monkeypatch):
    from channels.telegram import router
    monkeypatch.setattr(users, "channel_tenant", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    assert router.handle_update(_update(5)) is False and seen == []


def test_handle_update_flag_off_is_as_before(seen, monkeypatch):
    from channels.telegram import router
    chat, _ = _chat("acme")
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert router.handle_update(_update(chat)) and seen == [(chat, "default")]


def test_the_owner_check_runs_inside_the_tenant_of_the_chat(monkeypatch):
    from channels.telegram import poller
    from core import autonomy
    checked, handled = [], []
    monkeypatch.setattr(autonomy, "is_owner_sender", lambda ch, sender: checked.append(tenant.current_tenant()) or True)
    handler = poller.owner_only(lambda update: handled.append(tenant.current_tenant()) or True)
    chat, _ = _chat("acme")
    assert handler(_update(chat)) is True
    assert checked == ["acme"] and handled == ["acme"]
    assert handler(_update(1)) is True and checked[-1] == "default" and handled[-1] == "default"


def test_the_polled_bot_ignores_a_message_when_the_lookup_fails(monkeypatch):
    from channels.telegram import poller
    from core import autonomy
    monkeypatch.setattr(users, "channel_tenant", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(autonomy, "is_owner_sender", lambda *a: (_ for _ in ()).throw(AssertionError("owner check ran")))
    assert poller.owner_only(lambda u: True)(_update(5)) is False
