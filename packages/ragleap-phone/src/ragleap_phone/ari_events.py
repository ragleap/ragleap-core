"""The event stream half of an ARI client for the externalMedia adapter (docs/design/asterisk-externalmedia-adapter.md).

An async iterable of event dicts read from the ARI events websocket. Standard library only here: the websockets library (optional extra
ari) is imported when a stream starts, so importing ragleap_phone never needs it. Rules: the URL holds no credentials (basic
authentication in a header; whether ARI accepts it on the upgrade is not verified); proxy=None is passed so that proxy settings from the
environment are not used (taken from the name of the option and from memory, not read); the library's own logger is replaced by a silent
one, because a library may log request headers at debug level; only text messages that are JSON objects of at most 64 KiB are accepted;
errors are short codes only (connect_failed, connect_timeout, closed, bad_message, event_too_large, websockets_missing,
unsupported_websockets), never a URL, a header or message text; the module fails closed when the installed library lacks an option it
needs. A non-loopback address needs an explicit opt-in and warns. One stream at a time; close() ends it. The event shapes are not
verified against Asterisk. Never run against Asterisk. Not exported.
"""

import asyncio
import base64
import inspect
import ipaddress
import json
import logging
import urllib.parse
import warnings

from .ari_client import _APP, _check

MAX_EVENT = 65536
_REQUIRED = ("additional_headers", "proxy", "logger", "open_timeout")
_QUIET = logging.getLogger("ragleap_phone.ari_events.ws")
_QUIET.setLevel(logging.CRITICAL + 1)
_QUIET.propagate = False


class AriEventError(Exception):
    """A failed event stream. The only content is a short code in .code."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _check_signature(connect):
    try:
        names = set(inspect.signature(connect.__init__).parameters)
    except (TypeError, ValueError):
        raise AriEventError("unsupported_websockets") from None
    if not all(name in names for name in _REQUIRED):
        raise AriEventError("unsupported_websockets")
    return connect


def _load_connect():
    try:
        from websockets.asyncio.client import connect
    except ImportError:
        raise AriEventError("websockets_missing") from None
    return _check_signature(connect)


class AriEventSource:
    def __init__(self, base_url="ws://127.0.0.1:8088/ari/events", app=None, user=None, password=None, open_timeout=5.0,
                 allow_non_loopback=False, connect=None):
        _check(_APP, app, "app")
        for name, value in (("user", user), ("password", password)):
            if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
                raise ValueError("%s must be a non-empty string without control characters" % name)
        if ":" in user:
            raise ValueError("user must not contain ':'")
        if isinstance(open_timeout, bool) or not isinstance(open_timeout, (int, float)) or open_timeout <= 0:
            raise ValueError("open_timeout must be a positive number of seconds")
        if not isinstance(base_url, str):
            raise ValueError("base_url must be a string")
        parts = urllib.parse.urlsplit(base_url)
        try:
            parts.port
        except ValueError:
            raise ValueError("base_url has an invalid port") from None
        if (parts.scheme not in ("ws", "wss") or not parts.hostname or parts.username or parts.password or parts.query
                or parts.fragment or parts.path in ("", "/")):
            raise ValueError("base_url must be ws or wss with a host and a path, and without credentials, query or fragment")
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
            warnings.warn("ARI credentials and call events over a non-loopback address are not protected unless the network path is; "
                          "use wss or a private network", RuntimeWarning, stacklevel=2)
        self._shown = "%s://%s%s" % (parts.scheme, parts.netloc, parts.path)
        self._uri = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode({"app": app}), ""))
        self._timeout = open_timeout
        self._auth = "Basic " + base64.b64encode((user + ":" + password).encode("utf-8")).decode("ascii")
        self._connect = connect
        self._ws = None
        self._closing = False

    def __repr__(self):
        return "<AriEventSource %s>" % self._shown

    def __aiter__(self):
        return self._stream()

    @staticmethod
    def _decode(message):
        if not isinstance(message, str):
            raise AriEventError("bad_message")
        if len(message.encode("utf-8")) > MAX_EVENT:
            raise AriEventError("event_too_large")
        try:
            data = json.loads(message)
        except ValueError:
            raise AriEventError("bad_message") from None
        if not isinstance(data, dict):
            raise AriEventError("bad_message")
        return data

    async def _stream(self):
        connect = self._connect or _load_connect()
        opened = False
        try:
            async with connect(self._uri, additional_headers={"Authorization": self._auth}, proxy=None, logger=_QUIET,
                               open_timeout=self._timeout) as ws:
                opened = True
                self._ws = ws
                async for message in ws:
                    yield self._decode(message)
        except AriEventError:
            raise
        except asyncio.CancelledError:
            raise
        except (asyncio.TimeoutError, TimeoutError):
            if self._closing:
                return
            raise AriEventError("closed" if opened else "connect_timeout") from None
        except Exception:
            if self._closing:
                return
            raise AriEventError("closed" if opened else "connect_failed") from None
        finally:
            self._ws = None

    async def close(self):
        """End the stream: the iteration finishes without an error."""
        self._closing = True
        ws = self._ws
        if ws is not None:
            try:
                await ws.close()
            except Exception:
                pass
