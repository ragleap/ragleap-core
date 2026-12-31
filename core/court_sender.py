"""The one place where a court role reaches a model. It is outside core/court, which has no network calls.

The operator writes a JSON file and gives its path to load(). Nothing in the app writes that file.
  {"router": <core/model_router.py config>,
   "endpoints": {"<provider>": {"base_url": "https://host/v1", "local": false, "keys": {"<key name>": "COURT_KEY_..."}}}}
Key values are never in the file: each key name points to an environment variable that must start with COURT_KEY_.
"""
import ipaddress
import json
import os
import re
from urllib.parse import urlsplit

from core import http_client, model_router

PURPOSE = "court_sender"
MAX_FILE = 100_000
MAX_REPLY_BYTES = 1024 * 1024
MAX_REQUEST_CHARS = 200_000
MAX_TOKENS = 3000
TIMEOUT = 120
_ENV = re.compile(r"COURT_KEY_[A-Z0-9_]{1,40}")
_ENDPOINT_KEYS = {"base_url", "local", "keys"}


def _fail(code, **more):
    return dict({"ok": False, "error": code}, **more)


def _on_this_network(host):
    """True only for localhost or a written-out private address. A name is not accepted: it could resolve elsewhere later."""
    if host == "localhost":
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return http_client.classify(host)[0] == "private"


def _endpoint(row):
    """The checked endpoint, or None."""
    if not isinstance(row, dict) or set(row) - _ENDPOINT_KEYS or not isinstance(row.get("base_url"), str) or type(row.get("local")) is not bool:
        return None
    keys = row.get("keys", {})
    if not isinstance(keys, dict) or not all(isinstance(v, str) and _ENV.fullmatch(v) for v in keys.values()):
        return None
    url = row["base_url"].rstrip("/")
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname, parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or "@" in parts.netloc or parts.query or parts.fragment:
        return None
    near = _on_this_network(host)
    if (parts.scheme == "http" or row["local"]) and not near:
        return None                                      # plain http, or "local", only on this machine or a private network
    return {"url": url + "/chat/completions", "http": parts.scheme == "http", "local": row["local"], "near": near, "keys": dict(keys)}


def load(path, environ=None):
    """{"ok": True, "config", "tenant", "send"} for core/court/roles.build, or a refusal that shows no value from the file."""
    environ = os.environ if environ is None else environ
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_FILE + 1)
        data = json.loads(raw.decode("utf-8")) if len(raw) <= MAX_FILE else None
    except (OSError, ValueError, TypeError, RecursionError):
        return _fail("unreadable_file")
    if not isinstance(data, dict) or set(data) != {"router", "endpoints"} or not isinstance(data["endpoints"], dict):
        return _fail("bad_file")
    config = data["router"]
    checked = model_router.validate_config(config)
    if not checked["ok"]:
        return checked
    endpoints, owner = {}, {}
    for provider, row in data["endpoints"].items():
        endpoint = _endpoint(row)
        if endpoint is None:
            return _fail("bad_endpoint", where=str(provider)[:100])
        for env in endpoint["keys"].values():
            if owner.setdefault(env, endpoint["url"]) != endpoint["url"]:
                return _fail("key_used_for_two_addresses")
        endpoints[provider] = endpoint
    for mid, model in config["models"].items():
        endpoint = endpoints.get(model["provider"])
        if endpoint is None or (model["local"] and not endpoint["local"]):
            return _fail("bad_endpoint", where=str(mid)[:100])
    keys = {p: [name for name, env in e["keys"].items() if environ.get(env)] for p, e in endpoints.items()}

    def send(choice, messages):
        """One call. {"ok": True, "text"} or {"ok": False, "error"}; never a key, an address or an exception text."""
        try:
            model = config["models"][choice["model_id"]]
            endpoint = endpoints[model["provider"]]
            key_name = choice.get("key_ref")
            if model["needs_key"] != (key_name is not None):
                return _fail("auth")
            headers = {}
            if key_name is not None:
                value = environ.get(endpoint["keys"][key_name])
                if not value:
                    return _fail("auth")
                headers["Authorization"] = "Bearer " + value
            body = {"model": model["model"], "messages": messages, "temperature": 0, "max_tokens": MAX_TOKENS, "stream": False}
            if len(json.dumps(body)) > MAX_REQUEST_CHARS:
                return _fail("outage")
            response = http_client.request("POST", endpoint["url"], headers=headers, json=body, timeout=TIMEOUT, total_timeout=TIMEOUT,
                                           max_bytes=MAX_REPLY_BYTES, max_redirects=0, allow_http=endpoint["http"], purpose=PURPOSE,
                                           trust="owner", enforce=not endpoint["near"])      # a NAME must not lead to a private address
        except http_client.HttpClientError as exc:
            return _fail("timeout" if exc.code in ("timeout", "budget") else "outage")
        except Exception:
            return _fail("outage")
        if not response.ok:
            return _fail({401: "auth", 403: "auth", 429: "rate_limit", 408: "timeout", 504: "timeout"}.get(response.status, "outage"))
        try:
            choice0 = response.json()["choices"][0]
            if choice0.get("finish_reason") == "content_filter":
                return _fail("refusal")
            text = choice0["message"]["content"]
        except Exception:
            return _fail("bad_output")
        return {"ok": True, "text": text} if isinstance(text, str) and text else _fail("bad_output")

    return {"ok": True, "config": config, "tenant": {"models": list(config["models"]), "keys": keys}, "send": send}
