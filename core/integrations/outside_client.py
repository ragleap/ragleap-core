"""
Connector types whose network calls are made INSIDE a vendor library, outside the shared HTTP client (core/http_client.py) and outside the
egress baseline (that one lists direct `requests` callers only). This module is DATA ONLY and says out loud where the hole is, so it is
visible in one place, in the startup log (core/egress_scope.log_outside_client_sources) and in tests/data/integration_egress_baseline.json
(key outside_shared_client: library, version pinned in requirements.lock, route status). A test keeps this list and that file in step.

KIND_HTTP: the library speaks HTTP(S) itself; a route through the shared client is possible, planned or not, per connector.
KIND_DRIVER: a database driver; it opens its own connection to the owner-configured host (not HTTP; the real answer is the isolated host).
A connector that has moved onto the requests adapter (core/http_adapter.py) leaves this list and is recorded under through_adapter in the
baseline file (Salesforce first). Limit, stated: this lists what a data source of that TYPE does; it says nothing about where the owner pointed it.
"""
KIND_HTTP = "own HTTP(S) calls inside the vendor library"
KIND_DRIVER = "database driver, own connection to the configured host"

OUTSIDE_SHARED_CLIENT = {
    "shopify": KIND_HTTP, "hubspot": KIND_HTTP, "google_sheets": KIND_HTTP, "stripe": KIND_HTTP,
    "bigquery": KIND_HTTP, "gmail": KIND_HTTP, "snowflake": KIND_HTTP,
    "mysql": KIND_DRIVER, "postgresql": KIND_DRIVER, "mongodb": KIND_DRIVER,
}
