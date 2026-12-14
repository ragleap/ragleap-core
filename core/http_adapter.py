"""
A `requests` transport adapter that sends every request through the shared HTTP client (core/http_client.py).

WHY: vendor libraries (simple-salesforce, gspread, google-auth) make their own HTTP calls with a `requests.Session`. Those calls were outside
the client's address checks (core/integrations/outside_client.py says which). Where a library accepts a session, mounting this adapter on it
makes the client decide the destination. This module only PROVIDES the adapter; which connector uses it is decided and reviewed per connector.

THE RULE (Boardy): the adapter REFUSES what it cannot honour and never ignores it. A setting that would silently change what the client
does is raised as AdapterUnsupported, naming the feature, before anything is sent: stream=True, a non-empty proxies map, verify other than
True, a client certificate, a timeout beyond MAX_SECONDS, a streamed or chunked request body. What it does honour is stated here:

- trust is "owner" and enforce is True, written literally in the one call below: the vendor hosts are chosen by the operator's connector
  (a vendor may also hand the library a host, for example a Salesforce instance URL); private addresses therefore need HTTP_PRIVATE_ALLOW,
  the blocked classes (metadata, link-local ...) are always refused, https only, no proxy, TLS verified against the name.
- redirects: the client hands a 3xx answer back (return_redirects) and `requests` follows it itself, so EVERY hop goes through the client.
- errors: Refused and Failed of the client propagate unchanged (their fixed texts); nothing is translated into a requests exception, so a
  refusal is never mistaken for a transient network error and retried by the library.
- the request headers Content-Length, Connection and Accept-Encoding are dropped (the client sets its own); anything else the library set is
  passed on and the client may refuse it.
- the answer is read into memory up to max_bytes (default MAX_BYTES, larger than the client default because a query answer can be big).

Limits, stated: the Response has no `raw` and no cookie handling (a library that needs either would fail loudly, and the attribute test walks the
vendor sources at the pinned versions for that); the answer is not streamed; the vendor library may still open other connections that do not use
a session (this adapter does not make a library safe, it routes the calls that use the session it is mounted on).
"""
import datetime
import http
import time
from typing import Optional

import requests
from requests.adapters import BaseAdapter
from requests.structures import CaseInsensitiveDict
from requests.utils import get_encoding_from_headers

from core import http_client

MAX_SECONDS = 60          # the largest timeout (seconds, connect plus read) a library may ask for
MAX_BYTES = 20 * 1024 * 1024
_DROPPED_HEADERS = ("content-length", "connection", "accept-encoding")
_GOOGLE_DEFAULT_TIMEOUT = 120      # google-auth's own default for a request; a test pins it against the installed library


class AdapterUnsupported(RuntimeError):
    """The library asked for something the shared client cannot do. Raised BEFORE anything is sent; the text names the feature."""

    def __init__(self, feature: str):
        super().__init__("the shared HTTP client cannot honour %s; the request was not sent (it is refused, not ignored)" % feature)
        self.feature = feature


def _seconds(timeout) -> Optional[float]:
    """None for no timeout asked (the client's own limits apply); a number of seconds otherwise; AdapterUnsupported for what cannot be honoured."""
    if timeout is None:
        return None
    parts = timeout if isinstance(timeout, tuple) else (timeout,)
    if not 1 <= len(parts) <= 2 or any(isinstance(p, bool) or not isinstance(p, (int, float)) or p <= 0 for p in parts):
        raise AdapterUnsupported("this timeout value (%r)" % (timeout,))
    total = float(sum(parts))
    if total > MAX_SECONDS:
        raise AdapterUnsupported("a timeout of %.0f s (the most it allows is %d s)" % (total, MAX_SECONDS))
    return total


class SharedClientAdapter(BaseAdapter):
    def __init__(self, purpose: str, max_bytes: int = MAX_BYTES, default_seconds: Optional[float] = None):
        """default_seconds is the timeout used when the library asks for none (most do not: requests then waits for ever). None leaves the
        client's own limits (15 s per step, 30 s in all); a number is the most one request may take, at most MAX_SECONDS."""
        super().__init__()
        if default_seconds is not None and (isinstance(default_seconds, bool) or not isinstance(default_seconds, (int, float))
                                            or not 0 < default_seconds <= MAX_SECONDS):
            raise ValueError("default_seconds must be a number above 0 and at most %d" % MAX_SECONDS)
        self.purpose = purpose
        self.max_bytes = max_bytes
        self.default_seconds = default_seconds

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        if stream:
            raise AdapterUnsupported("stream=True")
        if proxies:
            raise AdapterUnsupported("a proxies setting")
        if verify is not True:
            raise AdapterUnsupported("verify other than True (certificate checking cannot be switched off or pointed elsewhere)")
        if cert:
            raise AdapterUnsupported("a client certificate")
        seconds = _seconds(timeout)
        if seconds is None:
            seconds = self.default_seconds
        body = request.body
        if body is not None and not isinstance(body, (bytes, bytearray, str)):
            raise AdapterUnsupported("a streamed request body")
        headers = {}
        for k, v in request.headers.items():
            low = str(k).lower()
            if low == "transfer-encoding":
                raise AdapterUnsupported("a chunked request body")
            if low not in _DROPPED_HEADERS:
                headers[k] = v
        kw = {}
        if seconds is not None:
            kw = {"timeout": seconds, "total_timeout": seconds}
        started = time.monotonic()
        resp = http_client.request(request.method, request.url, headers=headers, data=body, max_bytes=self.max_bytes, allow_http=False,
                                   purpose=self.purpose, trust="owner", enforce=True, return_redirects=True, **kw)
        return _response(resp, request, time.monotonic() - started)

    def close(self):
        pass


def _response(resp, request, elapsed: float):
    out = requests.Response()
    out.status_code = resp.status
    out.headers = CaseInsensitiveDict(resp.headers)
    out._content = bytes(resp.body)
    out._content_consumed = True
    out.url = request.url
    try:
        out.reason = http.HTTPStatus(resp.status).phrase
    except ValueError:
        out.reason = ""
    out.encoding = get_encoding_from_headers(out.headers)
    out.request = request
    out.elapsed = datetime.timedelta(seconds=elapsed)
    return out


# What a connector must NOT swallow: the client's own refusals and failures and this adapter's refusals. They say what really happened
# (a private address, a plain-http URL, a timeout, an unsupported setting); catching them with a broad `except Exception` turns them into
# a misleading message (Boardy: one reason per cause).
REFUSALS = (http_client.HttpClientError, AdapterUnsupported)


def new_session(purpose: str, max_bytes: int = MAX_BYTES, default_seconds: Optional[float] = None):
    """A new requests.Session that already sends through the shared client. Connector code under core/integrations uses this instead of
    importing `requests` itself (the egress baseline and the boundary scan keep requests out of those files)."""
    return mount(requests.Session(), purpose, max_bytes, default_seconds)


def google_session(credentials, purpose: str, max_bytes: int = MAX_BYTES, default_seconds: Optional[float] = None):
    """A google-auth AuthorizedSession whose API calls AND token refresh both go through the shared client (for gspread: pass it as
    `session=` with `None` credentials). google-auth refreshes a token with a second, private request object; without this, the refresh (which
    sends the signed assertion to the token endpoint named in the credentials) would bypass the client. google-auth asks for its own default
    of 120 s on that request, which is above MAX_SECONDS, so ONLY that default is applied as default_seconds (or MAX_SECONDS); any other value
    the library passes explicitly is judged by the adapter like everywhere else (above MAX_SECONDS it is refused)."""
    from google.auth.transport.requests import AuthorizedSession, Request

    limit = default_seconds or MAX_SECONDS

    class _Request(Request):
        def __call__(self, url, method="GET", body=None, headers=None, timeout=_GOOGLE_DEFAULT_TIMEOUT, **kwargs):
            return super().__call__(url, method, body, headers, timeout=limit if timeout == _GOOGLE_DEFAULT_TIMEOUT else timeout, **kwargs)

    token_session = new_session(purpose, max_bytes, default_seconds)
    return mount(AuthorizedSession(credentials, auth_request=_Request(token_session)), purpose, max_bytes, default_seconds)


def mount(session, purpose: str, max_bytes: int = MAX_BYTES, default_seconds: Optional[float] = None):
    """Make `session` send everything through the shared client: both prefixes get the adapter and no default adapter is left, and the
    environment (proxy variables, netrc, CA bundle variables) is not consulted, since the client has its own rules. Returns the session."""
    adapter = SharedClientAdapter(purpose, max_bytes, default_seconds)
    session.adapters.clear()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.trust_env = False
    return session
