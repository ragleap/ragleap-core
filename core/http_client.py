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

Every call names how far its URL can be trusted (trust=, Boardy's review of #1711/#1715). The DEFAULT is "untrusted": a new caller
that forgets to say fails closed, not open.
- "owner": the whole URL was configured by an owner or admin. Only this level follows HTTP_PRIVATE_POLICY.
- "user_influenced": the host comes from the owner but a part of the URL (a path or query value) comes from a user or an inbound
  payload. Private destinations need the allow list, whatever the policy says.
- "untrusted": the host itself can be shaped by model output, a fetched page or an inbound payload. Same rule as user_influenced.
  The two are enforced the same way today; the level is recorded in the counters and the audit lines so that they can be told
  apart and so a later rule can differ. A value that is not one of the three is refused (reason "trust").

Private destinations follow HTTP_PRIVATE_POLICY for trust="owner" only:
- unset or "warn" (the default): allowed, counted (see counters) and logged (http_private_destination, rate limited). This is the
  rollout mode: many small businesses run servers on a private network. WARN IS ONLY SAFE FOR URLS THAT AN OWNER CONFIGURED: for a
  URL a user can shape, warn would be a live SSRF window, not an observation.
- "enforce", or ANY other value (a typo must not open anything): refused with the reason private_refused, unless the destination
  is on HTTP_PRIVATE_ALLOW (comma separated: host names, IP addresses, CIDR ranges). A host name entry matches that name; an IP or
  CIDR entry must cover every private address the name resolves to.

Counters (not only log lines): every private destination and every refusal is counted per tenant, caller (the purpose), host,
reason and trust level, with first and last time, in the table http_destination_counters (counters()). The counters are durable
(they survive a restart and a crash) and tenant-keyed (an owner reads only its own tenant's rows at GET /http-client/counters).
The log lines are rate limited, the counters are not. A counter write that fails never stops a request (one warning per process);
if the table is missing the counters stay empty. Reasons are one enum: the REASONS codes plus private_warn (allowed because the
policy is warn) and private_allowed (on the allow list).

Limits, stated out loud:
- Only calls made through this module are covered. Code that still calls requests or urllib directly is not (the boundary scan
  will list such sites in a later change).
- A proxy that a business needs for outbound traffic is not supported: this client never reads proxy settings.
- A private certificate authority works only if the operating system trusts it (the default TLS context is used).
- A response body is returned as received (no gzip handling); the request asks for identity encoding.
- Only the first resolution of a hop is trusted. A name that resolves to several addresses is tried in the order returned; every
  one of them has already passed the checks.
- Counter rows are reserved per (caller, reason, trust): at most COUNT_PER_KEY_ROWS distinct hosts each, then the host is counted
  under "(other)" for that key, so a host name shaped by an attacker cannot grow the table and cannot crowd out another key. Cloud
  metadata rows have their own reservation per caller (COUNT_METADATA_ROWS). COUNT_MAX_KEYS is a per-tenant backstop.
- A Host header is allowed for trust "owner" only, in a plain form (name or address, optional port). It never changes the destination:
  the address that is checked and connected to is always the one in the URL; for https with an IP in the URL the certificate must name
  that IP, so a Host override does not bypass the certificate check either.
- A proxy is never used. If a proxy variable (HTTP_PROXY, HTTPS_PROXY, ALL_PROXY) is set in the process, ONE warning says so at the
  first request, because a deployment that must go through a proxy will see "could not connect" and nothing else.
- TLS 1.2 is the floor (_tls_context). For an https address that is an IP literal the certificate must name that IP (an IP entry in
  its subject alternative names); a certificate that only names a DNS name fails with the reason "tls".
- Embedded IPv4 is detected for the standard forms only (::ffff:a.b.c.d, 64:ff9b::/96, 6to4, the old ::a.b.c.d). A NAT64 prefix that
  is not the standard 64:ff9b::/96 cannot be detected in general and is NOT covered.
- A 3xx answer that is not followed ends in the failure "redirect_not_followed", never in an empty body.
- This does not decide whether a tool may be called at all: that stays with the approval gate and the connector host.

request() raises Refused (a decision: nothing was sent) or Failed (the call could not complete). The message of both comes only
from the constant table REASONS, never from a library exception, so no internal detail reaches a result.
"""
import http.client
import ipaddress
import json as _json
import logging
import os
import re
import socket
import ssl
import threading
import time
from datetime import datetime, timezone
from collections import namedtuple
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlsplit

from core import audit, tenant

logger = logging.getLogger(__name__)

POLICY_ENV = "HTTP_PRIVATE_POLICY"
ALLOW_ENV = "HTTP_PRIVATE_ALLOW"

MAX_URL_CHARS = 2000
# BUDGET_SLACK is a POLICY CHOICE, not a measurement: nobody measured how late a timeout fires after its deadline. 0.05 s is the margin we
# decided to accept: a timeout that fires this close to (or after) the caller's budget_deadline is called "the budget ran out". The numbers
# in the error detail (budget left, time this request ran) let an operator judge a slow chain without trusting that choice.
BUDGET_SLACK = 0.05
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
# Counter rows are reserved per (caller, reason, trust), so one flood cannot crowd out the others: at most COUNT_PER_KEY_ROWS distinct
# hosts per key, then the host is counted as "(other)" FOR THAT KEY. Rows for cloud metadata have their own fixed reservation per caller
# (they are the ones an operator must always see). COUNT_MAX_KEYS is only a backstop per tenant for everything else.
COUNT_PER_KEY_ROWS = 100
COUNT_METADATA_ROWS = 50
COUNT_MAX_KEYS = 2000
# A host that lands in "(other)" is the novel one, so the first OVERFLOW_SAMPLE distinct ones per key are written to the log (one line
# each, host shortened and stripped of anything that is not printable ASCII) before the row collapses them. Memory is bounded per process.
OVERFLOW_SAMPLE = 20
OVERFLOW_MAX_KEYS = 256
# A Host header may be set by an "owner" caller only, and only in this plain form (a name or an address, with an optional port).
HOST_HEADER_FORM = re.compile(r"[A-Za-z0-9.-]{1,253}(:[0-9]{1,5})?")
TRUST_LEVELS = ("owner", "user_influenced", "untrusted")
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
# Reasons that are counted but are not refusals.
COUNT_ONLY_REASONS = {
    "private_warn": "a private destination was allowed because the policy is warn",
    "private_allowed": "a private destination was allowed because it is on the allow list",
}

# One short reason per cause. A reason is never reused for a second cause.
REASONS = {
    "purpose": "the caller did not say what the request is for",
    "trust": "the caller did not give a valid trust level",
    "url": "the address is not a valid web address",
    "scheme": "only https is allowed here (http only where the caller allows it)",
    "creds": "credentials inside the address are not allowed",
    "host": "the host or port is not valid",
    "method": "the request method is not allowed",
    "header": "a request header is not allowed",
    "placeholder_unknown_host": "the endpoint has an unknown placeholder in its host part",
    "placeholder_unknown_path_or_query": "the endpoint has an unknown placeholder in its path or query",
    "placeholder_unfilled_host": "a placeholder in the host part of the endpoint was not filled",
    "placeholder_unfilled_path_or_query": "a placeholder in the path or query of the endpoint was not filled",
    "identifier_missing_host": "the endpoint needs a user identifier in its host part and none was given",
    "identifier_missing_path_or_query": "the endpoint needs a user identifier in its path or query and none was given",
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
    "budget": "the time budget that the caller shares across several requests ran out",
    "too_large": "the response is too large",
    "protocol": "the destination did not answer correctly",
    "redirect_not_followed": "the destination answered with a redirect, which is not followed (use the final address)",
}


class HttpClientError(Exception):
    """code picks the fixed text in REASONS (that text is what an operator is shown). detail is optional and is built by this module from
    NUMBERS ONLY (seconds), never from library or server text; it only reaches str(error), so logs carry it and fixed result texts do not."""

    def __init__(self, code: str, detail: Optional[str] = None):
        text = REASONS.get(code, code)
        super().__init__(text if not detail else "%s (%s)" % (text, detail))
        self.code = code
        self.reason = text
        self.detail = detail


class Refused(HttpClientError):
    """A decision of this module: nothing was sent to the destination."""


class Failed(HttpClientError):
    """The destination was acceptable but the call could not be completed."""


Destination = namedtuple("Destination", "scheme host port path ips klass")


class _Truncated(bytes):
    """A body that was cut at max_bytes (only produced when the caller asked for truncate=True)."""


class Response:
    def __init__(self, status: int, headers: Dict[str, str], body: bytes, url: str, address: str):
        self.truncated = isinstance(body, _Truncated)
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

_warned: Dict[Tuple[str, str, str, str], float] = {}
_warn_lock = threading.Lock()


_store_warned = [False]
_store_lock = threading.Lock()


def _store_connect():
    from core import document_store
    return document_store._connect()


def _store_increment(caller: str, host: str, reason: str, trust: str) -> None:
    """One more occurrence in the table http_destination_counters (per tenant, caller, host, reason, trust). Raises on a database
    problem; _count() catches that. Rows are reserved per key (caller, reason, trust): beyond COUNT_PER_KEY_ROWS distinct hosts the host
    becomes "(other)" for that key. Cloud metadata rows have their own reservation per caller (COUNT_METADATA_ROWS) and are never
    pushed out by another key. COUNT_MAX_KEYS is a per-tenant backstop for every other key."""
    metadata = reason == "blocked_metadata"
    conn = _store_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT EXISTS (SELECT 1 FROM http_destination_counters WHERE tenant_id = ragleap_tenant() AND caller = %s "
                        "AND host = %s AND reason = %s AND trust = %s), "
                        "(SELECT count(*) FROM http_destination_counters WHERE tenant_id = ragleap_tenant() AND caller = %s "
                        "AND reason = %s AND (%s OR trust = %s)), "
                        "(SELECT count(*) FROM http_destination_counters WHERE tenant_id = ragleap_tenant())",
                        (caller, host, reason, trust, caller, reason, metadata, trust))
            exists, key_rows, total = cur.fetchone()
            collapsed = None
            if not exists:
                if key_rows >= (COUNT_METADATA_ROWS if metadata else COUNT_PER_KEY_ROWS):
                    collapsed, host = host, "(other)"
                elif not metadata and total >= COUNT_MAX_KEYS:
                    collapsed, host = host, "(other)"
            cur.execute("INSERT INTO http_destination_counters (caller, host, reason, trust) VALUES (%s, %s, %s, %s) "
                        "ON CONFLICT (tenant_id, caller, host, reason, trust) "
                        "DO UPDATE SET count = http_destination_counters.count + 1, last_at = now()",
                        (caller, host, reason, trust))
        conn.commit()
    finally:
        conn.close()
    if collapsed is not None and collapsed != "(other)":
        _note_overflow(caller, reason, trust, collapsed)


_overflow_seen: Dict[Tuple[str, str, str], set] = {}


def _note_overflow(caller: str, reason: str, trust: str, host: str) -> None:
    """Log (at most OVERFLOW_SAMPLE distinct hosts per key and process) a host that was counted under "(other)". Best effort."""
    try:
        key = (caller, reason, trust)
        shown = "".join(c for c in host if " " < c < "\x7f")[:100]
        with _store_lock:
            if key not in _overflow_seen and len(_overflow_seen) >= OVERFLOW_MAX_KEYS:
                return
            seen = _overflow_seen.setdefault(key, set())
            if shown in seen or len(seen) >= OVERFLOW_SAMPLE:
                return
            seen.add(shown)
        logger.warning("http client counters: a new host is counted under (other) because the key is full: pid=%d caller=%s reason=%s "
                       "trust=%s host=%s", os.getpid(), caller, reason, trust, shown)
    except Exception:
        pass


def _store_rows() -> List[Dict]:
    conn = _store_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT caller, host, reason, trust, count, first_at, last_at FROM http_destination_counters "
                        "WHERE tenant_id = ragleap_tenant() ORDER BY count DESC, caller, host, reason, trust LIMIT %s",
                        (COUNT_MAX_KEYS + 50,))
            rows = cur.fetchall()
    finally:
        conn.close()
    fmt = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [{"caller": r[0], "host": r[1], "reason": r[2], "trust": r[3], "count": int(r[4]), "first": fmt(r[5]), "last": fmt(r[6])}
            for r in rows]


def _store_clear() -> None:
    conn = _store_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM http_destination_counters WHERE tenant_id = ragleap_tenant()")
        conn.commit()
    finally:
        conn.close()


def _count(caller: str, host: str, reason: str, trust: str) -> None:
    """Never raises, never waits for more than the database call. Not rate limited. A failure is one warning per process."""
    try:
        _store_increment(caller, host, reason, trust)
    except Exception as e:
        with _store_lock:
            first = not _store_warned[0]
            _store_warned[0] = True
        if first:
            logger.warning("http client counter could not be written (%s); counters may be incomplete", type(e).__name__)


def counters() -> List[Dict]:
    """One row per caller, host, reason and trust level of the CURRENT tenant, most frequent first. No URLs, paths, queries or
    headers. If the table is missing or the database is unreachable the answer is an empty list (one warning per process)."""
    try:
        return _store_rows()
    except Exception as e:
        with _store_lock:
            first = not _store_warned[0]
            _store_warned[0] = True
        if first:
            logger.warning("http client counters could not be read (%s)", type(e).__name__)
        return []


def reset_counters() -> None:
    """Test helper: clears the current tenant's counters."""
    try:
        _store_clear()
    except Exception:
        pass


def _audit_blocked(code: str, host: str, purpose: str, trust: str) -> None:
    _count(purpose, host, code, trust)
    audit.emit("http_destination_blocked", reason=code, host=host, purpose=purpose, trust=trust)


def _audit_private(host: str, purpose: str, policy: str, reason: str, trust: str) -> None:
    _count(purpose, host, reason, trust)
    now = time.monotonic()
    key = (purpose, host, reason, trust)
    with _warn_lock:
        last = _warned.get(key)
        if last is not None and now - last < WARN_EVERY_SECONDS:
            return
        if len(_warned) >= WARN_MAX_KEYS:
            _warned.clear()
        _warned[key] = now
    audit.emit("http_private_destination", reason=reason, host=host, purpose=purpose, policy=policy, trust=trust)


def _reset_warnings() -> None:
    _overflow_seen.clear()
    with _warn_lock:
        _warned.clear()
    reset_counters()


_proxy_noted = [False]


def _note_proxy_variables() -> None:
    """The client never uses a proxy. Say so once if one is configured, so a deployment behind a mandatory proxy can read why."""
    if _proxy_noted[0]:
        return
    _proxy_noted[0] = True
    if any(os.environ.get(v) for v in PROXY_VARIABLES):
        logger.warning("a proxy variable is set, but the shared HTTP client never uses a proxy: outbound calls through it will "
                       "fail with 'could not connect' unless the destination is reachable directly")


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

def check_url(url: str, *, purpose: str, allow_http: bool = False, trust: str = "untrusted", enforce: bool = False) -> Destination:
    """Checks the URL and resolves it once. Raises Refused or Failed("no_resolve"). Sends nothing.

    purpose names the caller (it is the key of the counters). trust says how far the URL can be trusted (see the top of this
    file); the default is "untrusted", so a caller that forgets fails closed. Only "owner" follows HTTP_PRIVATE_POLICY, and a caller that was
    public-only before it moved onto this client passes enforce=True so that it is not looser than it was: private addresses are then
    refused whatever the policy says, unless HTTP_PRIVATE_ALLOW lists them."""
    if not (isinstance(purpose, str) and purpose.strip()):
        raise Refused("purpose")
    if trust not in TRUST_LEVELS:
        raise Refused("trust")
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
    # A resolved tenant other than the default one never gets the warn policy or the global HTTP_PRIVATE_ALLOW list: both are the
    # operator's, for the operator's own network (core/egress_scope.py).
    non_default = tenant.current_tenant() != tenant.DEFAULT_TENANT
    policy = private_policy() if (trust == "owner" and not enforce and not non_default) else "enforce"
    private = []
    for ip in ips:
        klass, code = classify(ip)
        if klass == "blocked":
            _audit_blocked(code, host, purpose, trust)
            raise Refused(code)
        if klass == "private":
            private.append(ip)
    klass = "private" if private else "public"
    if private:
        listed = (not non_default) and _private_allowed(host, private)
        if listed or policy == "warn":
            _audit_private(host, purpose, policy, "private_allowed" if listed else "private_warn", trust)
        else:
            _audit_blocked("private_refused", host, purpose, trust)
            raise Refused("private_refused")
    path = p.path or "/"
    if p.query:
        path += "?" + p.query
    return Destination(scheme, host, port, path, ips, klass)


# ---- sending ----

def env_number(name: str, default: float, bounds: Tuple[float, float]) -> float:
    """A numeric setting read at call time: the default when unset or not a number, otherwise moved into the bounds. It lives here, not in
    the connector files, because connector code may not read the environment (tests/test_boundary_scan.py)."""
    raw = (os.environ.get(name) or "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        value = default
    return min(max(value, bounds[0]), bounds[1])


def _clean_headers(headers, trust: str = "untrusted") -> Dict[str, str]:
    """Host is the one reserved header a caller may set, and only with trust "owner" and a plain value (see HOST_HEADER_FORM). A Host
    override never changes the destination: the address that is checked and connected to is always the one in the URL."""
    out = {}
    for k, v in (headers or {}).items():
        k, v = str(k), str(v)
        if (not k or any(c in k for c in ":\r\n \t\x00") or any(c in v for c in "\r\n\x00")):
            raise Refused("header")
        if k.lower() == "host":
            if trust != "owner" or not HOST_HEADER_FORM.fullmatch(v) or any(x.lower() == "host" for x in out):
                raise Refused("header")
        elif k.lower() in RESERVED_HEADERS:
            raise Refused("header")
        out[k] = v
    return out


def _send(dest: Destination, method: str, headers: Dict[str, str], body: Optional[bytes],
          timeout: float, deadline: float, max_bytes: int, truncate: bool = False) -> Tuple[int, Dict[str, str], bytes, str]:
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
        if declared > max_bytes and method != "HEAD" and not truncate:
            raise Failed("too_large")
        data = bytearray()
        cut = False
        if method != "HEAD":
            while True:
                chunk = resp.read(8192)
                if not chunk:
                    break
                data += chunk
                if len(data) > max_bytes:
                    if not truncate:
                        raise Failed("too_large")
                    cut = True
                    break
                if time.monotonic() > deadline:
                    raise Failed("timeout")
            if truncate and not cut and declared > max_bytes:
                cut = True
        if cut:
            return resp.status, out_headers, _Truncated(bytes(data[:max_bytes])), used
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
            max_redirects: int = 0, allow_http: bool = False, purpose: str, trust: str = "untrusted",
            enforce: bool = False, truncate: bool = False, return_redirects: bool = False, budget_deadline: Optional[float] = None) -> Response:
    """One checked HTTP request. Raises Refused or Failed; nothing else.

    truncate=True is for a caller that has ALREADY SENT something that must not be sent twice (a webhook): an answer longer than max_bytes
    is cut there and the status stays known (Response.truncated is True) instead of failing, so a delivered request is not reported as
    failed. The default is off: a too-large answer is Failed("too_large").

    return_redirects=True (only meaningful with max_redirects=0, the default) hands a 3xx answer back to the caller, headers included,
    instead of failing with redirect_not_followed. It is for a caller that follows redirects ITSELF so that it can apply its own policy to
    every hop (page_fetch: a hostname allow list); the client still checks the address of every request it is asked to make.

    budget_deadline (an absolute time.monotonic() value) is for a caller that spends ONE budget over several requests (the MCP call, the
    page fetch): total_timeout is then the time left of that budget for this request. When the request times out at or after the
    budget_deadline the failure is Failed("budget") instead of Failed("timeout"), so the operator and the log describe the failure that
    happened: the shared budget ran out, not a slow destination. A timeout while budget remains stays "timeout" (the single-request cap).

    purpose is a required keyword with no default (a call without it is a TypeError, a blank one is Refused("purpose")): it names the
    caller in the counters and the audit lines. trust: see check_url (default "untrusted"). Redirects are
    off; a caller that needs them opts in with max_redirects and says why in its own PR."""
    method = (method or "").upper()
    if method not in METHODS:
        raise Refused("method")
    hdrs = _clean_headers(headers, trust)
    body = None
    if json is not None:
        body = _json.dumps(json).encode("utf-8")
        if not any(k.lower() == "content-type" for k in hdrs):
            hdrs["Content-Type"] = "application/json"
    elif data is not None:
        body = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    started = time.monotonic()
    deadline = started + total_timeout
    hops = 0
    while True:
        _note_proxy_variables()
        dest = check_url(url, purpose=purpose, allow_http=allow_http, trust=trust, enforce=enforce)
        send = dict(hdrs)
        send.setdefault("User-Agent", USER_AGENT)
        send["Accept-Encoding"] = "identity"
        send["Connection"] = "close"
        try:
            if truncate:
                status, rheaders, rbody, used = _send(dest, method, send, body, timeout, deadline, max_bytes, truncate=True)
            else:
                status, rheaders, rbody, used = _send(dest, method, send, body, timeout, deadline, max_bytes)
        except Failed as e:
            if e.code == "timeout" and budget_deadline is not None:
                now = time.monotonic()
                if now >= budget_deadline - BUDGET_SLACK:
                    raise Failed("budget", "over the budget by %.2f s; this request ran %.2f s" % (max(0.0, now - budget_deadline), now - started)) from None
                raise Failed("timeout", "budget left %.2f s; this request ran %.2f s" % (budget_deadline - now, now - started)) from None
            raise
        if status in REDIRECT_STATUSES and max_redirects <= 0:
            if return_redirects:
                return Response(status, rheaders, rbody, url, used)
            raise Failed("redirect_not_followed")
        if status not in REDIRECT_STATUSES:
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
