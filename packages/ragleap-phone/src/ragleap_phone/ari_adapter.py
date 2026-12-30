"""A first adapter core for Asterisk externalMedia over ARI (docs/design/asterisk-externalmedia-adapter.md). Standard library only.

It holds the sequence and the failure rules and nothing else. The HTTP requests and the event stream are handed in (AriRest and an async
iterator of event dicts), so no HTTP or websocket library is needed here and the tests use fakes. For each caller that enters the Stasis
application it starts one RtpMediaEndpoint, creates the externalMedia channel with the endpoint's address, reads the address and port
that Asterisk reports, calls expect_remote() with them and bridges the caller with the media channel. A hang-up event ends the call; the
bridge and the media channel are deleted at the end, and so is the caller's own channel unless the operator passes hangup_caller=False (the caller would otherwise stay on a silent line when our side ends first, which the SIP test showed). One call at a time.
The event shapes (StasisStart, StasisEnd, ChannelDestroyed with a channel id) were taken from memory and secondary sources and are not
verified against Asterisk. Never run against Asterisk. Ids from events are checked against a strict character set before use; errors
become short codes and counters, never the text of an exception, a URL or a credential. close() only marks the adapter closed: the
owner of the event source ends it. Not exported.
"""

import abc
import asyncio
import ipaddress
import re

from .adapter import DTMF_DIGITS, Adapter, Capabilities
from .endpoint import EndpointConfig
from .udp import RtpMediaEndpoint

_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
_APP = re.compile(r"[A-Za-z0-9_-]{1,64}")
_END_EVENTS = ("StasisEnd", "ChannelDestroyed")
COUNTERS = ("calls_started", "setup_failed", "ignored_while_busy", "bad_channel_id", "bad_event", "remote_ended", "cleanup_errors",
            "stream_ended", "dtmf_ignored")


def _valid_id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


class AriRest(abc.ABC):
    """The requests the adapter needs. An implementation must never log credentials or request URLs, and must return plain values."""

    @abc.abstractmethod
    async def create_external_media(self, app, external_host, fmt):
        """Create the externalMedia channel; return a dict with its "id"."""

    @abc.abstractmethod
    async def get_channel_variable(self, channel_id, name):
        """Return the value of a channel variable as a string, or None."""

    @abc.abstractmethod
    async def create_bridge(self):
        """Create a mixing bridge; return its id."""

    @abc.abstractmethod
    async def add_to_bridge(self, bridge_id, channel_id):
        """Add a channel to a bridge."""

    @abc.abstractmethod
    async def delete_bridge(self, bridge_id):
        """Delete a bridge."""

    @abc.abstractmethod
    async def delete_channel(self, channel_id):
        """Hang up a channel."""


class _SetupError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _Session:
    def __init__(self, caller_id, endpoint):
        self.caller_id = caller_id
        self.endpoint = endpoint
        self.ext_id = None
        self.bridge_id = None
        self.remote_ended = False
        self.gone = set()
        self.task = None


def _parse_media_address(addr, port):
    try:
        if not isinstance(addr, str) or not isinstance(port, str):
            raise ValueError
        ip = ipaddress.ip_address(addr)
        if not (port.isascii() and port.isdigit()) or not 1 <= int(port) <= 65535:
            raise ValueError
    except ValueError:
        raise _SetupError("bad_media_address") from None
    return str(ip), int(port)


class AriExternalMediaAdapter(Adapter):
    name = "asterisk-externalmedia"
    capabilities = Capabilities("ari-externalmedia", ("ulaw", "alaw"), (16000,), False, True, 1)

    def __init__(self, rest, events, app, law="ulaw", hangup_caller=True, request_timeout=5.0, endpoint_factory=None,
                 accept_dtmf=False):
        if not isinstance(app, str) or _APP.fullmatch(app) is None:
            raise ValueError("app must be 1 to 64 letters, digits, '_' or '-'")
        if law not in ("ulaw", "alaw"):
            raise ValueError("law must be 'ulaw' or 'alaw'")
        if isinstance(request_timeout, bool) or not isinstance(request_timeout, (int, float)) or request_timeout <= 0:
            raise ValueError("request_timeout must be a positive number of seconds")
        if not isinstance(hangup_caller, bool):
            raise ValueError("hangup_caller must be a boolean")
        if not isinstance(accept_dtmf, bool):
            raise ValueError("accept_dtmf must be a boolean")
        self._accept_dtmf = accept_dtmf
        if accept_dtmf:
            self.capabilities = Capabilities("ari-externalmedia", ("ulaw", "alaw"), (16000,), True, True, 1)
        self._rest = rest
        self._events = events
        self._app = app
        self._law = law
        self._hangup_caller = hangup_caller
        self._timeout = request_timeout
        self._factory = endpoint_factory or (lambda: RtpMediaEndpoint(EndpointConfig(law=law)))
        self._counts = {name: 0 for name in COUNTERS}
        self._last_error = None
        self._failure = None
        self._session = None
        self._closing = False
        self._ran = False

    @property
    def counts(self):
        return dict(self._counts)

    @property
    def last_error(self):
        """A short code for the last failed setup, or None. Never any text from a request or an event."""
        return self._last_error

    async def _req(self, awaitable):
        try:
            return await asyncio.wait_for(awaitable, self._timeout)
        except asyncio.TimeoutError:
            raise _SetupError("ari_timeout") from None
        except Exception:
            raise _SetupError("ari_request_failed") from None

    async def _setup(self, sess):
        config = getattr(sess.endpoint, "config", None)
        if self._accept_dtmf and getattr(config, "dtmf_payload_type", None) is not None:
            raise _SetupError("dtmf_two_sources")
        ip, port = sess.endpoint.local_address
        host = "[%s]:%d" % (ip, port) if ":" in ip else "%s:%d" % (ip, port)
        ext = await self._req(self._rest.create_external_media(self._app, host, self._law))
        ext_id = ext.get("id") if isinstance(ext, dict) else None
        if not _valid_id(ext_id):
            raise _SetupError("bad_channel")
        sess.ext_id = ext_id
        addr = await self._req(self._rest.get_channel_variable(ext_id, "UNICASTRTP_LOCAL_ADDRESS"))
        number = await self._req(self._rest.get_channel_variable(ext_id, "UNICASTRTP_LOCAL_PORT"))
        remote = _parse_media_address(addr, number)
        try:
            sess.endpoint.expect_remote(*remote)
        except (ValueError, RuntimeError):
            raise _SetupError("bad_media_address") from None
        if sess.remote_ended:
            return False
        bridge_id = await self._req(self._rest.create_bridge())
        if not _valid_id(bridge_id):
            raise _SetupError("bad_bridge")
        sess.bridge_id = bridge_id
        await self._req(self._rest.add_to_bridge(bridge_id, sess.caller_id))
        await self._req(self._rest.add_to_bridge(bridge_id, ext_id))
        return True

    async def _cleanup(self, sess):
        steps = []
        if sess.bridge_id is not None:
            steps.append((self._rest.delete_bridge, sess.bridge_id))
        if sess.ext_id is not None and sess.ext_id not in sess.gone:
            steps.append((self._rest.delete_channel, sess.ext_id))
        if self._hangup_caller and sess.caller_id not in sess.gone:
            steps.append((self._rest.delete_channel, sess.caller_id))
        for fn, arg in steps:
            try:
                await asyncio.wait_for(fn(arg), self._timeout)
            except Exception:
                self._counts["cleanup_errors"] += 1

    async def _serve(self, sess, on_call):
        async def handle(call):
            if sess.remote_ended:
                return
            try:
                ok = await self._setup(sess)
            except _SetupError as exc:
                self._counts["setup_failed"] += 1
                self._last_error = exc.code
                await call.hangup()
                return
            if not ok:
                return
            self._counts["calls_started"] += 1
            await on_call(call)

        try:
            await sess.endpoint.run(handle)
        except Exception as exc:
            self._failure = exc
        finally:
            await self._cleanup(sess)
            self._session = None

    async def _route(self, ev, on_call):
        if not isinstance(ev, dict):
            self._counts["bad_event"] += 1
            return
        kind = ev.get("type")
        channel = ev.get("channel")
        cid = channel.get("id") if isinstance(channel, dict) else None
        if kind == "StasisStart":
            if not _valid_id(cid):
                self._counts["bad_channel_id"] += 1
                return
            if self._session is not None:
                self._counts["ignored_while_busy"] += 1
                return
            sess = _Session(cid, self._factory())
            self._session = sess
            sess.task = asyncio.create_task(self._serve(sess, on_call))
        elif kind == "ChannelDtmfReceived" and self._accept_dtmf:
            # Only the caller's own channel counts. The digit is never logged or stored in a counter.
            sess = self._session
            digit = ev.get("digit")
            call = getattr(sess.endpoint, "call", None) if sess is not None and cid == sess.caller_id else None
            if call is None or not isinstance(digit, str) or len(digit) != 1 or digit not in DTMF_DIGITS:
                self._counts["dtmf_ignored"] += 1
                return
            call.add_digit(digit)
        elif kind in _END_EVENTS:
            sess = self._session
            if sess is not None and isinstance(cid, str) and cid in (sess.caller_id, sess.ext_id):
                sess.gone.add(cid)
                if not sess.remote_ended:
                    sess.remote_ended = True
                    self._counts["remote_ended"] += 1
                await sess.endpoint.close()

    async def _finish_session(self):
        sess = self._session
        if sess is not None:
            await sess.endpoint.close()
            await sess.task

    async def run(self, on_call):
        """Serve callers from the event stream until it ends or close() was called. An error in on_call is raised here; a stream that
        ends without close() raises ConnectionError after the active call was ended."""
        if self._ran:
            raise RuntimeError("run() was already called")
        self._ran = True
        try:
            async for ev in self._events:
                if self._failure is not None or self._closing:
                    break
                await self._route(ev, on_call)
        finally:
            await self._finish_session()
        if self._failure is not None:
            raise self._failure
        if not self._closing:
            self._counts["stream_ended"] += 1
            raise ConnectionError("the ARI event stream ended")

    async def close(self):
        self._closing = True
        sess = self._session
        if sess is not None:
            await sess.endpoint.close()
