"""
Shared outbound HTTP client (Boardy Phase 1; Aleksei CS-008, F-CON-001, CS-014, F-207).

One place that decides WHERE an outbound request may go, and that makes the connection to exactly the address it decided on.
v1 of this module has no callers: nothing in the product uses it yet, so it changes no behaviour. Callers move onto it in
later, separate pull requests.

What every request does:
- the URL is checked (http or https, no credentials, no control characters, bounded length); a literal IP is fine
- DNS is resolved ONCE per hop; every returned address is classified; the TCP connection is then made to one of those exact
  addresses, and TLS is verified against the hostname (so DNS rebinding cannot swap in another address after the check)
- redirects are off unless the caller asks for them; when on, they are followed by hand (the caller sets the maximum) and every
  hop is checked again; an https -> http redirect is refused; a cross-origin redirect drops the caller's headers except a short
  safe list and is refused if the request has a body
- no proxy environment variables, no cookies, no automatic decompression, a size cap and a total time limit

Address classes (see classify):
- blocked, ALWAYS, whatever the settings: cloud metadata addresses, link-local (169.254.0.0/16, fe80::/10), the unspecified
  address, multicast, reserved ranges. Each has its own refusal reason. An IPv4 address hidden inside an IPv6 address
  (::ffff:a.b.c.d, 64:ff9b::/96, 6to4) is judged as that IPv4 address.
- private: loopback, RFC 1918, carrier-grade NAT, unique-local IPv6 and other non-global addresses.
- public: everything else.

Private destinations follow HTTP_PRIVATE_POLICY:
- unset or "warn" (the default): allowed, counted (see counters) and logged (http_private_destination, rate limited). This is the
  rollout mode: many small businesses run servers on a private network. WARN IS ONLY SAFE FOR URLS THAT AN OWNER CONFIGURED. A
  caller whose URL can be shaped by model output, a fetched page or an inbound payload passes untrusted=True: for that call the
  policy is enforce whatever the setting says, because warn would be a live SSRF window, not an observation.
- "enforce", or ANY other value (a typo must not open anything): refused with the reason private_refused, unless the destination
  is on HTTP_PRIVATE_ALLOW (comma separated: host names, IP addresses, CIDR ranges). A host name entry matches that name; an IP or
  CIDR entry must cover every private address the name resolves to.

Counters (not only log lines): every private destination and every refusal is counted per caller (the purpose), host and reason,
with first and last time, in memory (counters()). The log lines are rate limited, the counters are not. An owner or admin reads
them at GET /http-client/counters; the deploy dumps them before the app restarts, because they reset at a restart. Reasons are one
enum: the REASONS codes plus private_warn (allowed because the policy is warn) and private_allowed (on the allow list).

Limits, stated out loud:
- Only calls made through this module are covered. Code that still calls requests or urllib directly is not (the boundary scan
  will list such sites in a later change).
- A proxy that a business needs for outbound traffic is not supported: this client never reads proxy settings.
- A private certificate authority works only if the operating system trusts it (the default TLS context is used).
- A response body is returned as received (no gzip handling); the request asks for identity encoding.
- Only the first resolution of a hop is trusted. A name that resolves to several addresses is tried in the order returned; every
  one of them has already passed the checks.
- The counters live in one process and reset at a restart; they hold at most COUNT_MAX_KEYS distinct keys (the rest is counted
  under the host "(other)").
- This does not decide whether a tool may be called at all: that stays with the approval gate and the connector host.

request() raises Refused (a decision: nothing was sent) or Failed (the call could not complete). The message of both comes only
from the constant table REASONS, never from a library exception, so no internal detail reaches a result.
"""
import http.client
import ipaddress
import json as _json
import logging
import os
import socket
import ssl
import threading
import time
from datetime import datetime, timezone
from collections import namedtuple
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlsplit

from core import audit

logger = logging.getLogger(__name__)

POLICY_ENV = "HTTP_PRIVATE_POLICY"
ALLOW_ENV = "HTTP_PRIVATE_ALLOW"

MAX_URL_CHARS = 2000
DEFAULT_TIMEOUT = 15
DEFAULT_TOTAL_TIMEOUT = 30
DEFAULT_MAX_BYTES = 1024 * 1024
USER_AGENT = "RagLeap/1.0 (+https://github.com/ragleap/ragleap-core)"
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")
REDIRECT_STATUSES = (301, 302, 303, 307, 308)
# The only caller headers that survive a redirect to another origin (scheme, host or port changed).
SAFE_ON_CROSS_ORIGIN = ("accept", "accept-language", "content-type", "user-agent")
# Headers the client sets itself; a caller may not.
RESERVED_HEADERS = ("host", "connection", "accept-encoding", "content-length", "transfer-encoding", "proxy-authorization")
WARN_EVERY_SECONDS = 600
WARN_MAX_KEYS = 256
COUNT_MAX_KEYS = 500
# Reasons that are counted but are not refusals.
COUNT_ONLY_REASONS = {
    "private_warn": "a private destination was allowed because the policy is warn",
    "private_allowed": "a private destination was allowed because it is on the allow list",
}

# One short reason per cause. A reason is never reused for a second cause.
REASONS = {
    "purpose": "the caller did not say what the request is for",
    "url": "the address is not a valid web address",
    "scheme": "only https is allowed here (http only where the caller allows it)",
    "creds": "credentials inside the address are not allowed",
    "host": "the host or port is not valid",
    "method": "the request method is not allowed",
    "header": "a request header is not allowed",
    "blocked_metadata": "the destination is a cloud metadata address",
    "blocked_link_local": "the destination is a link-local address",
    "blocked_other": "the destination is an unspecified, multicast or reserved address",
    "private_refused": "the destination is on a private network and is not on the allow list",
    "redirect_limit": "too many redirects",
    "redirect_missing": "a redirect without a location",
    "redirect_downgrade": "a redirect from https to http",
    "redirect_body": "a redirect to another origin for a request with a body",
    "no_resolve": "the host did not resolve",
    "connect": "could not connect",
    "tls": "the secure connection could not be set up or verified",
    "timeout": "the destination was too slow",
    "too_large": "the response is too large",
    "protocol": "the destination did not answer correctly",
}


class HttpClientError(Exception):
    def __init__(self, code: str):
        super().__init__(REASONS.get(code, code))
        self.code = code
        self.reason = REASONS.get(code, code)


class Refused(HttpClientError):
    """A decision of this module: nothing was sent to the destination."""


class Failed(HttpClientError):
    """The destination was acceptable but the call could not be completed."""


Destination = namedtuple("Destination", "scheme host port path ips klass")


class Response:
    def __init__(self, status: int, headers: Dict[str, str], body: bytes, url: str, address: str):
        self.status = status
        self.headers = headers
        self.body = body
        self.url = url
        self.address = address

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self):
        return _json.loads(self.body.decode("utf-8"))


# ---- address classes ----

_METADATA = frozenset(ipaddress.ip_address(a) for a in (
    "169.254.169.254", "fd00:ec2::254", "100.100.100.200", "168.63.129.16"))
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_TEREDO = ipaddress.ip_network("2001::/32")
_BROADCAST = ipaddress.ip_address("255.255.255.255")


def _embedded_v4(a):
    """The IPv4 address hidden inside an IPv6 address, or None."""
    if a.version != 6:
        return None
    m = a.ipv4_mapped
    if m is not None:
        return m
    s = a.sixtofour
    if s is not None:
        return s
    if a in _NAT64:
        return ipaddress.IPv4Address(int(a) & 0xFFFFFFFF)
    if 1 < int(a) < 2 ** 32:  # the deprecated ::a.b.c.d form
        return ipaddress.IPv4Address(int(a))
    return None


def classify(ip: str) -> Tuple[str, str]:
    """Returns ("public" | "private" | "blocked", reason code or "")."""
    a = ipaddress.ip_address(ip.split("%")[0])
    teredo = a.version == 6 and a in _TEREDO
    e = _embedded_v4(a)
    if e is not None:
        a = e
    if a in _METADATA:
        return "blocked", "blocked_metadata"
    if a.is_link_local:
        return "blocked", "blocked_link_local"
    if a.is_loopback:
        return "private", ""
    if teredo or a.is_unspecified or a.is_multicast or a.is_reserved or a == _BROADCAST:
        return "blocked", "blocked_other"
    return ("public" if a.is_global else "private"), ""


# ---- settings ----

def private_policy() -> str:
    """"warn" only when unset or exactly "warn"; every other value means "enforce" (fail closed)."""
    raw = os.environ.get(POLICY_ENV, "").strip().lower()
    return "warn" if raw in ("", "warn") else "enforce"


def private_allow() -> Tuple[frozenset, tuple]:
    hosts, nets = set(), []
    for item in os.environ.get(ALLOW_ENV, "").split(","):
        item = item.strip().lower().rstrip(".")
        if not item:
            continue
        try:
            nets.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            hosts.add(item)
    return frozenset(hosts), tuple(nets)


def _private_allowed(host: str, private_ips: List[str]) -> bool:
    hosts, nets = private_allow()
    if host in hosts:
        return True
    if not nets or not private_ips:
        return False
    return all(any(ipaddress.ip_address(ip.split("%")[0]) in n for n in nets) for ip in private_ips)


# ---- audit (never raises; one line per cause) ----

_warned: Dict[Tuple[str, str], float] = {}
_warn_lock = threading.Lock()


_counts: Dict[Tuple[str, str, str], list] = {}
_count_lock = threading.Lock()


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _count(caller: str, host: str, reason: str) -> None:
    """Never raises. Not rate limited."""
    try:
        with _count_lock:
            key = (caller, host, reason)
            if key not in _counts and len(_counts) >= COUNT_MAX_KEYS:
                key = (caller, "(other)", reason)
            row = _counts.get(key)
            now = _stamp()
            if row is None:
                _counts[key] = [1, now, now]
            else:
                row[0] += 1
                row[2] = now
    except Exception:
        logger.warning("http client counter failed", exc_info=True)


def counters() -> List[Dict]:
    """One row per caller, host and reason, most frequent first. No URLs, paths, queries or headers."""
    with _count_lock:
        rows = [{"caller": k[0], "host": k[1], "reason": k[2], "count": v[0], "first": v[1], "last": v[2]} for k, v in _counts.items()]
    return sorted(rows, key=lambda r: (-r["count"], r["caller"], r["host"], r["reason"]))


def reset_counters() -> None:
    with _count_lock:
        _counts.clear()


def _audit_blocked(code: str, host: str, purpose: str) -> None:
    _count(purpose, host, code)
    audit.emit("http_destination_blocked", reason=code, host=host, purpose=purpose)


def _audit_private(host: str, purpose: str, policy: str, reason: str, untrusted: bool) -> None:
    _count(purpose, host, reason)
    now = time.monotonic()
    key = (purpose, host, reason)
    with _warn_lock:
        last = _warned.get(key)
        if last is not None and now - last < WARN_EVERY_SECONDS:
            return
        if len(_warned) >= WARN_MAX_KEYS:
            _warned.clear()
        _warned[key] = now
    audit.emit("http_private_destination", reason=reason, host=host, purpose=purpose, policy=policy,
               untrusted="yes" if untrusted else "no")


def _reset_warnings() -> None:
    with _warn_lock:
        _warned.clear()
    reset_counters()


# ---- seams for tests (the only places that touch the network) ----

def _resolve(host: str, port: int):
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)


def _open(ip: str, port: int, timeout: float):
    return socket.create_connection((ip, port), timeout=timeout)


def _tls_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


# ---- the destination check ----

def check_url(url: str, purpose: str = "", allow_http: bool = False, untrusted: bool = False) -> Destination:
    """Checks the URL and resolves it once. Raises Refused or Failed("no_resolve"). Sends nothing.

    purpose names the caller (it is the key of the counters). untrusted=True means the URL can be shaped by model output, a
    fetched page or an inbound payload: private destinations then need the allow list whatever HTTP_PRIVATE_POLICY says."""
    if not (isinstance(purpose, str) and purpose.strip()):
        raise Refused("purpose")
    if not isinstance(url, str) or not url or len(url) > MAX_URL_CHARS or any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise Refused("url")
    try:
        p = urlsplit(url)
        port = p.port
        raw_host = p.hostname
    except ValueError:
        raise Refused("url")
    scheme = (p.scheme or "").lower()
    if scheme not in ("http", "https") or (scheme == "http" and not allow_http):
        raise Refused("scheme")
    if p.username is not None or p.password is not None:
        raise Refused("creds")
    if not raw_host:
        raise Refused("host")
    host = raw_host.rstrip(".").lower()
    try:
        host = host.encode("idna").decode("ascii") if not host.isascii() else host
    except UnicodeError:
        raise Refused("host")
    if not host or port == 0:
        raise Refused("host")
    port = port or (443 if scheme == "https" else 80)
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        try:
            infos = _resolve(host, port)
        except (socket.gaierror, UnicodeError, OSError):
            raise Failed("no_resolve")
        ips = []
        for info in infos:
            ip = info[4][0].split("%")[0]
            if ip not in ips:
                ips.append(ip)
        if not ips:
            raise Failed("no_resolve")
    policy = "enforce" if untrusted else private_policy()
    private = []
    for ip in ips:
        klass, code = classify(ip)
        if klass == "blocked":
            _audit_blocked(code, host, purpose)
            raise Refused(code)
        if klass == "private":
            private.append(ip)
    klass = "private" if private else "public"
    if private:
        listed = _private_allowed(host, private)
        if listed or policy == "warn":
            _audit_private(host, purpose, policy, "private_allowed" if listed else "private_warn", untrusted)
        else:
            _audit_blocked("private_refused", host, purpose)
            raise Refused("private_refused")
    path = p.path or "/"
    if p.query:
        path += "?" + p.query
    return Destination(scheme, host, port, path, ips, klass)


# ---- sending ----

def _clean_headers(headers) -> Dict[str, str]:
    out = {}
    for k, v in (headers or {}).items():
        k, v = str(k), str(v)
        if (not k or any(c in k for c in ":\r\n \t\x00") or any(c in v for c in "\r\n\x00")
                or k.lower() in RESERVED_HEADERS):
            raise Refused("header")
        out[k] = v
    return out


def _send(dest: Destination, method: str, headers: Dict[str, str], body: Optional[bytes],
          timeout: float, deadline: float, max_bytes: int) -> Tuple[int, Dict[str, str], bytes, str]:
    raw, used = None, ""
    for ip in dest.ips:
        left = deadline - time.monotonic()
        if left <= 0:
            raise Failed("timeout")
        try:
            raw = _open(ip, dest.port, min(timeout, left))
            used = ip
            break
        except OSError:
            continue
    if raw is None:
        raise Failed("connect")
    sock = raw
    if dest.scheme == "https":
        try:
            sock = _tls_context().wrap_socket(raw, server_hostname=dest.host)
        except (ssl.SSLError, ssl.CertificateError, OSError):
            try:
                raw.close()
            except OSError:
                pass
            raise Failed("tls")
    conn = (http.client.HTTPSConnection if dest.scheme == "https" else http.client.HTTPConnection)(
        dest.host, dest.port, timeout=timeout)
    conn.sock = sock
    try:
        conn.request(method, dest.path, body=body, headers=headers)
        resp = conn.getresponse()
        out_headers: Dict[str, str] = {}
        for k, v in resp.getheaders():
            k = k.lower()
            out_headers[k] = (out_headers[k] + ", " + v) if k in out_headers else v
        try:
            declared = int(out_headers.get("content-length", "0") or 0)
        except ValueError:
            declared = 0
        if declared > max_bytes and method != "HEAD":
            raise Failed("too_large")
        data = bytearray()
        if method != "HEAD":
            while True:
                chunk = resp.read(8192)
                if not chunk:
                    break
                data += chunk
                if len(data) > max_bytes:
                    raise Failed("too_large")
                if time.monotonic() > deadline:
                    raise Failed("timeout")
        return resp.status, out_headers, bytes(data), used
    except HttpClientError:
        raise
    except (socket.timeout, TimeoutError):
        raise Failed("timeout")
    except (http.client.HTTPException, OSError, ValueError):
        raise Failed("protocol")
    finally:
        try:
            conn.close()
        except OSError:
            pass


def request(method: str, url: str, *, headers=None, json=None, data=None, timeout: float = DEFAULT_TIMEOUT,
            total_timeout: float = DEFAULT_TOTAL_TIMEOUT, max_bytes: int = DEFAULT_MAX_BYTES,
            max_redirects: int = 0, allow_http: bool = False, purpose: str = "", untrusted: bool = False) -> Response:
    """One checked HTTP request. Raises Refused or Failed; nothing else.

    purpose is required: it names the caller in the counters and the audit lines. untrusted: see check_url. Redirects are
    off; a caller that needs them opts in with max_redirects and says why in its own PR."""
    method = (method or "").upper()
    if method not in METHODS:
        raise Refused("method")
    hdrs = _clean_headers(headers)
    body = None
    if json is not None:
        body = _json.dumps(json).encode("utf-8")
        if not any(k.lower() == "content-type" for k in hdrs):
            hdrs["Content-Type"] = "application/json"
    elif data is not None:
        body = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    deadline = time.monotonic() + total_timeout
    hops = 0
    while True:
        dest = check_url(url, purpose=purpose, allow_http=allow_http, untrusted=untrusted)
        send = dict(hdrs)
        send.setdefault("User-Agent", USER_AGENT)
        send["Accept-Encoding"] = "identity"
        send["Connection"] = "close"
        status, rheaders, rbody, used = _send(dest, method, send, body, timeout, deadline, max_bytes)
        if status not in REDIRECT_STATUSES or max_redirects <= 0:
            return Response(status, rheaders, rbody, url, used)
        if hops >= max_redirects:
            raise Refused("redirect_limit")
        location = rheaders.get("location", "").strip()
        if not location:
            raise Refused("redirect_missing")
        nxt = urljoin(url, location)
        n = urlsplit(nxt)
        if dest.scheme == "https" and (n.scheme or "").lower() == "http":
            raise Refused("redirect_downgrade")
        try:
            n_port = n.port or (443 if (n.scheme or "").lower() == "https" else 80)
        except ValueError:
            raise Refused("url")
        cross = ((n.scheme or "").lower(), (n.hostname or "").rstrip(".").lower(), n_port) != (dest.scheme, dest.host, dest.port)
        if status == 303 or (status in (301, 302) and method == "POST"):
            method, body = "GET", None
            hdrs = {k: v for k, v in hdrs.items() if k.lower() != "content-type"}
        elif body is not None and cross:
            raise Refused("redirect_body")
        if cross:
            hdrs = {k: v for k, v in hdrs.items() if k.lower() in SAFE_ON_CROSS_ORIGIN}
        url = nxt
        hops += 1
