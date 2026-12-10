"""The REST half of an ARI client for the externalMedia adapter (docs/design/asterisk-externalmedia-adapter.md). Standard library only.

It implements AriRest from ari_adapter.py with urllib: one blocking request at a time, run in a worker thread. Rules: a non-loopback
address needs an explicit opt-in and then warns that nothing is encrypted; credentials never appear in the base URL; basic authentication
is used (whether ARI accepts it is not verified; some clients pass the credentials as a query parameter, which ends up in logs); redirects
are refused, because the standard library would follow them and could send the credentials elsewhere; proxy environment variables are
ignored; responses are capped at 64 KiB; every id, name and parameter is checked before it goes into a path or a query. Errors are short
codes only (http_NNN, network, timeout, redirect, bad_response), never a URL, a header or the text of a response. The request timeout
applies to each socket operation, not to the whole request. The requests follow the Asterisk reference pages for channels and bridges
(read 2026-12-09); the field names of the Variable and Bridge models (value, id) were not read. Never run against Asterisk. Not exported.
"""

import asyncio
import base64
import http.client
import ipaddress
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import warnings

from .ari_adapter import AriRest

MAX_RESPONSE = 65536
_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
_APP = re.compile(r"[A-Za-z0-9_-]{1,64}")
_FORMAT = re.compile(r"[a-z0-9_]{1,32}")
_HOST = re.compile(r"[0-9A-Za-z.:\[\]-]{3,100}")
_VAR = re.compile(r"[A-Za-z0-9_]{1,64}")


class AriRequestError(Exception):
    """A failed request. The only content is a short code in .code; never a URL, a header or response text."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AriRequestError("redirect")


def _check(pattern, value, what):
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise ValueError("invalid %s" % what)
    return value


class AriHttpClient(AriRest):
    def __init__(self, base_url="http://127.0.0.1:8088/ari", user=None, password=None, timeout=5.0, allow_non_loopback=False):
        for name, value in (("user", user), ("password", password)):
            if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
                raise ValueError("%s must be a non-empty string without control characters" % name)
        if ":" in user:
            raise ValueError("user must not contain ':'")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout must be a positive number of seconds")
        if not isinstance(base_url, str):
            raise ValueError("base_url must be a string")
        parts = urllib.parse.urlsplit(base_url)
        try:
            parts.port
        except ValueError:
            raise ValueError("base_url has an invalid port") from None
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("base_url must be http or https with a host, and without credentials, query or fragment")
        host = parts.hostname
        loopback = host == "localhost"
        if not loopback:
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = False
        if not loopback:
            if not allow_non_loopback:
                raise ValueError("refusing a non-loopback ARI address without allow_non_loopback=True")
            warnings.warn("ARI credentials and call control over a non-loopback address are not protected unless the network path is; "
                          "use https or a private network", RuntimeWarning, stacklevel=2)
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._auth = "Basic " + base64.b64encode((user + ":" + password).encode("utf-8")).decode("ascii")
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    def __repr__(self):
        return "<AriHttpClient %s>" % self._base

    def _blocking(self, method, path, query, allow_404):
        url = self._base + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        req = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None)
        req.add_header("Authorization", self._auth)
        req.add_header("Accept", "application/json")
        try:
            with self._opener.open(req, timeout=self._timeout) as resp:
                raw = resp.read(MAX_RESPONSE + 1)
        except AriRequestError:
            raise
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            if code == 404 and allow_404:
                return None
            raise AriRequestError("http_%d" % code) from None
        except urllib.error.URLError as exc:
            raise AriRequestError("timeout" if isinstance(exc.reason, TimeoutError) else "network") from None
        except TimeoutError:
            raise AriRequestError("timeout") from None
        except http.client.HTTPException:
            raise AriRequestError("bad_response") from None
        except OSError:
            raise AriRequestError("network") from None
        if not raw:
            return None
        if len(raw) > MAX_RESPONSE:
            raise AriRequestError("bad_response")
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise AriRequestError("bad_response") from None

    async def _call(self, method, path, query=None, allow_404=False):
        return await asyncio.to_thread(self._blocking, method, path, query, allow_404)

    async def create_external_media(self, app, external_host, fmt):
        _check(_APP, app, "app")
        _check(_HOST, external_host, "external_host")
        _check(_FORMAT, fmt, "format")
        res = await self._call("POST", "/channels/externalMedia", {"app": app, "external_host": external_host, "format": fmt})
        if not isinstance(res, dict):
            raise AriRequestError("bad_response")
        return res

    async def get_channel_variable(self, channel_id, name):
        _check(_ID, channel_id, "channel id")
        _check(_VAR, name, "variable name")
        res = await self._call("GET", "/channels/%s/variable" % channel_id, {"variable": name}, allow_404=True)
        if res is None:
            return None
        if not isinstance(res, dict) or not isinstance(res.get("value"), str):
            raise AriRequestError("bad_response")
        return res["value"]

    async def create_bridge(self):
        res = await self._call("POST", "/bridges", {"type": "mixing"})
        if not isinstance(res, dict) or not isinstance(res.get("id"), str):
            raise AriRequestError("bad_response")
        return res["id"]

    async def add_to_bridge(self, bridge_id, channel_id):
        _check(_ID, bridge_id, "bridge id")
        _check(_ID, channel_id, "channel id")
        await self._call("POST", "/bridges/%s/addChannel" % bridge_id, {"channel": channel_id})

    async def delete_bridge(self, bridge_id):
        _check(_ID, bridge_id, "bridge id")
        await self._call("DELETE", "/bridges/%s" % bridge_id, allow_404=True)

    async def delete_channel(self, channel_id):
        _check(_ID, channel_id, "channel id")
        await self._call("DELETE", "/channels/%s" % channel_id, allow_404=True)
