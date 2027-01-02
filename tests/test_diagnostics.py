"""The diagnostic bundle contains only allow-listed values."""

import json

from core import diagnostics, permissions


def test_bundle_omits_configuration_details_hosts_and_paths(monkeypatch):
    setup_secret = "-".join(["setup", "canary", "value"])
    host_canary = "private-host-canary"
    path_canary = "/private/host/path-canary"
    monkeypatch.setattr(
        diagnostics.setup_status,
        "build",
        lambda api_key_set: {
            "ready": True,
            "summary": setup_secret,
            "items": [{
                "id": "api_key",
                "state": "ok",
                "required": True,
                "detail": setup_secret,
                "action": path_canary,
            }],
        },
    )
    monkeypatch.setattr(
        diagnostics.http_client,
        "counters",
        lambda: [{
            "caller": "rest_api:fetch",
            "host": host_canary,
            "reason": "private_warn",
            "trust": "owner",
            "count": 3,
            "first": setup_secret,
        }],
    )
    monkeypatch.setattr(diagnostics.metadata, "version", lambda distribution: "1.2.3")

    bundle = diagnostics.build(core_version="0.14.8", api_key_set=True)
    encoded = json.dumps(bundle)

    assert bundle["versions"]["ragleap-core"] == "0.14.8"
    assert bundle["versions"]["ragleap-rag"] == "1.2.3"
    assert bundle["health"] == {"status": "ok"}
    assert bundle["setup"] == {
        "available": True,
        "ready": True,
        "components": [{"id": "api_key", "state": "ok", "required": True}],
    }
    assert bundle["http_client"] == {
        "available": True,
        "groups": 1,
        "events": 3,
    }
    assert all(value not in encoded for value in (setup_secret, host_canary, path_canary))


def test_bundle_caps_counter_totals_and_reports_component_errors(monkeypatch):
    def fail_setup(api_key_set):
        raise RuntimeError("secret text")

    monkeypatch.setattr(
        diagnostics.setup_status,
        "build",
        fail_setup,
    )
    monkeypatch.setattr(
        diagnostics.http_client,
        "counters",
        lambda: [{"count": 1} for _ in range(diagnostics.MAX_COUNTER_GROUPS + 10)],
    )
    monkeypatch.setattr(diagnostics.metadata, "version", lambda distribution: "1.2.3")

    bundle = diagnostics.build(core_version="0.14.8", api_key_set=False)

    assert bundle["setup"] == {
        "available": False,
        "ready": False,
        "components": [],
    }
    assert bundle["http_client"] == {
        "available": True,
        "groups": diagnostics.MAX_COUNTER_GROUPS,
        "events": diagnostics.MAX_COUNTER_GROUPS + 10,
    }
    assert "secret text" not in json.dumps(bundle)


def test_export_requires_explicit_opt_in_and_admin_role(monkeypatch):
    monkeypatch.delenv("DIAGNOSTICS_ENABLED", raising=False)
    assert diagnostics.enabled() is False
    monkeypatch.setenv("DIAGNOSTICS_ENABLED", "true")
    assert diagnostics.enabled() is True
    assert permissions.required_role("GET", "/diagnostics") == "admin"
