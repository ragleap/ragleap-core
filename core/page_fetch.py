"""
Read-only web page fetching for AI Employees (the fetch_page action tool).

Owner-configured only:
  BROWSER_FETCH_ENABLED=true
  BROWSER_ALLOWED_DOMAINS=docs.example.com,*.wiki.example.org
    A plain entry is an EXACT host: it does not admit subdomains. A "*." entry matches subdomains only (any depth), never the bare
    domain or a TLD, and is ignored unless BROWSER_ALLOW_WILDCARDS=true is also set; even then it is ignored when its suffix is a known
    shared-hosting suffix (github.io, pages.dev, amazonaws.com ...: anyone can serve a page there). That list is a tripwire for an owner
    who did not think about it, not a boundary, and it is not complete: name an exact host when in doubt.
  BROWSER_MAX_REDIRECTS (default 3, 0 to 10), BROWSER_FETCH_SECONDS (default 30, 5 to 120: ONE deadline for the whole fetch)
The model supplies only a URL, and it must pass every check below, on EVERY hop:
- hostname policy (this module, before anything is dialed): https only, port 443, no credentials, no IP literals, host on the allow list
- address policy (core/http_client.py, trust "untrusted"): DNS is resolved ONCE, the address class is checked (metadata, link-local,
  private, reserved, embedded-IPv4 forms), and the connection goes to that exact address with TLS verified against the hostname, so DNS
  rebinding cannot swap in an internal address. A private address is refused unless the owner lists it in HTTP_PRIVATE_ALLOW.
  The two policies fail with different reasons ("host not on the allowlist" / "host resolves to a non-public address").
- redirects are followed manually and every hop is re-validated; the time budget and the byte budget are shared by all hops
- no cookies, no auth headers, fixed User-Agent, identity encoding; text/html, text/plain and application/json only; HTML is reduced
  to visible text (stdlib parser)
fetch_page never raises: each answer is an ActionResult, which says whether the page came back (done), nothing was sent (not_run),
or a request went out, or may have, and no page came back (unknown). v1: the text goes back to the owner only; it is not fed back
to the model.
"""
import html.parser
import ipaddress
import logging
import os
import re
import time
from typing import List, Tuple
from urllib.parse import urljoin, urlsplit

from core import egress_scope
from core import http_client
from core.action_result import ActionResult, done, not_run, unknown

logger = logging.getLogger(__name__)

# Refusals carry a short code; the wording shown to callers comes only from this
# constant table, so no exception text from libraries ever reaches a result.
_REASONS = {
    "length": "bad url length", "chars": "invalid characters in url", "scheme": "https only",
    "creds": "credentials not allowed", "port": "port not allowed", "host": "bad host",
    "ip": "ip addresses not allowed", "allowlist": "host not on the allowlist",
    "non_public": "host resolves to a non-public address", "no_resolve": "host did not resolve",
    "redirect": "redirect without a location", "too_large": "response too large",
    "too_slow": "response too slow", "redirect_limit": "too many redirects",
    "budget": "time budget used up", "tenant": egress_scope.NOT_FOR_THIS_TENANT, "not_allowed": "request not allowed",
}


class _Refused(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


MAX_URL_CHARS = 300
MAX_REDIRECTS = 3                 # default of BROWSER_MAX_REDIRECTS
MAX_REDIRECTS_BOUNDS = (0, 10)
TIMEOUT = 15
TOTAL_TIMEOUT = 30                # default of BROWSER_FETCH_SECONDS: ONE deadline for the whole fetch, all hops together
TOTAL_TIMEOUT_BOUNDS = (5, 120)
MIN_HOP_SECONDS = 1.0             # a hop that would get less than this of the budget does not start
MAX_BYTES = 1024 * 1024
MAX_RESULT_CHARS = 4000
ALLOWED_TYPES = ("text/html", "text/plain", "application/json")
USER_AGENT = "Mozilla/5.0 (compatible; RagLeapBot/1.0; +https://github.com/ragleap/ragleap-core)"


# Suffixes under which anyone can publish a page: a "*." entry on one of these (or below it) would admit hosts the owner never meant.
SHARED_HOSTING_SUFFIXES = (
    "github.io", "githubusercontent.com", "gitlab.io", "pages.dev", "workers.dev", "r2.dev", "amazonaws.com", "cloudfront.net",
    "herokuapp.com", "vercel.app", "netlify.app", "web.app", "firebaseapp.com", "appspot.com", "blogspot.com", "onrender.com",
    "azurewebsites.net", "azureedge.net", "cloudapp.azure.com", "fly.dev", "glitch.me", "surge.sh", "repl.co", "replit.app",
    "ngrok.io", "ngrok-free.app", "trycloudflare.com", "myshopify.com", "wordpress.com", "wixsite.com", "weebly.com", "notion.site",
)
_warned_entries = set()


def wildcards_enabled() -> bool:
    return os.environ.get("BROWSER_ALLOW_WILDCARDS", "").strip().lower() == "true"


def _warn_once(entry: str, why: str) -> None:
    if entry not in _warned_entries:
        _warned_entries.add(entry)
        logger.warning("BROWSER_ALLOWED_DOMAINS entry %r is ignored: %s", entry[:100], why)


def allowed_domains() -> List[str]:
    out = []
    for item in os.environ.get("BROWSER_ALLOWED_DOMAINS", "").split(","):
        item = item.strip().lower().rstrip(".")
        if not (item and re.fullmatch(r"(\*\.)?[a-z0-9-]+(\.[a-z0-9-]+)+", item)) or item in out:
            continue
        if item.startswith("*."):
            suffix = item[2:]
            if not wildcards_enabled():
                _warn_once(item, "a wildcard needs BROWSER_ALLOW_WILDCARDS=true; list the exact hosts instead")
                continue
            if any(suffix == h or suffix.endswith("." + h) for h in SHARED_HOSTING_SUFFIXES):
                _warn_once(item, "its suffix is a shared-hosting suffix where anyone can publish a page; list an exact host instead")
                continue
        out.append(item)
    return out


def enabled() -> bool:
    return (os.environ.get("BROWSER_FETCH_ENABLED", "").strip().lower() == "true"
            and bool(allowed_domains()))


def host_allowed(host: str) -> bool:
    host = (host or "").lower().rstrip(".")
    for pat in allowed_domains():
        if pat.startswith("*."):
            if host.endswith(pat[1:]):
                return True
        elif host == pat:
            return True
    return False


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def validate_url(url: str) -> Tuple[str, str]:
    """Return (host, path_with_query) or raise ValueError."""
    url = (url or "").strip()
    if not url or len(url) > MAX_URL_CHARS:
        raise _Refused("length")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise _Refused("chars")
    try:
        p = urlsplit(url)
    except ValueError:                  # a bracketed host that is not an IP address, or an unbalanced bracket
        raise _Refused("host")
    if p.scheme != "https":
        raise _Refused("scheme")
    if p.username or p.password or "@" in p.netloc:
        raise _Refused("creds")
    try:
        port = p.port
    except ValueError:
        raise _Refused("port")
    if port not in (None, 443):
        raise _Refused("port")
    host = (p.hostname or "").lower().rstrip(".")
    if not host or not host.isascii():
        raise _Refused("host")
    if _is_ip(host):
        raise _Refused("ip")
    if not host_allowed(host):
        raise _Refused("allowlist")
    path = p.path or "/"
    if p.query:
        path += "?" + p.query
    return host, path


# Address policy is NOT here any more: core/http_client.py classifies the resolved address on every hop (docs/http-client.md).

_SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "object", "head"}
_VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed",
         "source", "track", "wbr"}
_BLOCK = {"p", "div", "br", "li", "tr", "ul", "ol", "table", "section", "article", "header",
          "footer", "pre", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"}


class _Text(html.parser.HTMLParser):
    """Visible text only: drops script/style/head and elements hidden by attribute."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.stack, self.hidden = [], [], 0

    @staticmethod
    def _is_hidden(tag, attrs):
        if tag in _SKIP:
            return True
        a = {k: (v or "") for k, v in attrs}
        style = a.get("style", "").replace(" ", "").lower()
        return ("hidden" in a or a.get("aria-hidden", "").lower() == "true"
                or "display:none" in style or "visibility:hidden" in style)

    def handle_starttag(self, tag, attrs):
        if tag in _BLOCK:
            self.out.append("\n")
        if tag in _VOID:
            return
        h = self._is_hidden(tag, attrs)
        self.stack.append(h)
        self.hidden += 1 if h else 0

    def handle_startendtag(self, tag, attrs):
        if tag in _BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in _BLOCK:
            self.out.append("\n")
        if tag in _VOID:
            return
        if self.stack and self.stack.pop():
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.out.append(data)


def html_to_text(markup: str) -> str:
    p = _Text()
    try:
        p.feed(markup)
        p.close()
    except Exception:
        pass
    s = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.out))
    s = "\n".join(line.strip() for line in s.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def _max_redirects() -> int:
    return int(http_client.env_number("BROWSER_MAX_REDIRECTS", MAX_REDIRECTS, MAX_REDIRECTS_BOUNDS))


def _total_seconds() -> float:
    return http_client.env_number("BROWSER_FETCH_SECONDS", TOTAL_TIMEOUT, TOTAL_TIMEOUT_BOUNDS)


# What the client refuses or fails with -> the code whose fixed wording is shown. Anything not listed is "failed; see server logs".
_REFUSAL_CODES = {"private_refused": "non_public", "blocked_metadata": "non_public", "blocked_link_local": "non_public",
                  "blocked_other": "non_public", "scheme": "scheme", "creds": "creds", "host": "host", "url": "host"}
_FAILURE_CODES = {"no_resolve": "no_resolve", "timeout": "too_slow", "too_large": "too_large", "budget": "budget"}
# A refusal that comes before its request is sent -> its reason code (not run on the first hop, unknown after a redirect).
# Any other refusal comes after a request went out, or may have.
_NOT_RUN_REASONS = {"length": "refused_input", "chars": "refused_input", "tenant": "not_for_tenant", "no_resolve": "host_unreachable",
                    "scheme": "refused_target", "creds": "refused_target", "port": "refused_target", "host": "refused_target",
                    "ip": "refused_target", "allowlist": "refused_target", "non_public": "refused_target", "not_allowed": "refused_target"}
_NEVER_WRITTEN = ("connect", "tls")       # client failures before the request was written


def _hop(current: str, left: float, bytes_left: int, deadline: float, hop: int = 0, total: float = 0.0):
    """One request through the shared client. The hostname policy has already run for this URL."""
    try:
        return http_client.request(
            "GET", current, headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain,application/json;q=0.9"},
            timeout=min(TIMEOUT, left), total_timeout=left, max_bytes=bytes_left, allow_http=False,
            purpose="page_fetch", trust="untrusted", enforce=True, return_redirects=True, budget_deadline=deadline)
    except http_client.Refused as e:
        raise _Refused(_REFUSAL_CODES.get(e.code, "not_allowed"))
    except http_client.Failed as e:
        if e.code in _FAILURE_CODES:
            if e.code in ("timeout", "budget"):     # numbers only: what was spent so far and which hop this was
                logger.warning("Page fetch hop %d: %s (spent %.2f s of %.0f s; %s)", hop + 1, e.code,
                               total - (deadline - time.monotonic()), total, e.detail or "no detail")
            raise _Refused(_FAILURE_CODES[e.code])
        raise


def fetch_page(url: str) -> ActionResult:
    """Fetch one page for the owner. Never raises; the result says what became of the fetch (see the top of this file)."""
    sent = False                                            # a hop was answered: no later failure can say that nothing was sent
    try:
        if not enabled():
            return not_run("Page fetch: refused (not enabled)", "not_enabled")
        if egress_scope.not_default_tenant():
            raise _Refused("tenant")
        deadline = time.monotonic() + _total_seconds()      # ONE deadline: DNS, connect, TLS and read of every hop count against it
        bytes_left = MAX_BYTES                              # and one byte budget (a redirect answer's body counts too)
        max_redirects = _max_redirects()
        current = (url or "").strip()
        total = deadline - time.monotonic()
        for hop in range(max_redirects + 1):
            host, path = validate_url(current)              # hostname policy first, before anything is dialed
            left = deadline - time.monotonic()
            if left < MIN_HOP_SECONDS:
                logger.warning("Page fetch hop %d: budget (spent %.2f s of %.0f s; %.2f s left, a hop needs %.1f s)", hop + 1,
                               total - left, total, max(0.0, left), MIN_HOP_SECONDS)
                raise _Refused("budget")
            resp = _hop(current, left, bytes_left, deadline, hop, total)
            sent = True
            bytes_left -= len(resp.body)
            if 300 <= resp.status < 400:
                location = resp.headers.get("location", "").strip()
                if not location:
                    raise _Refused("redirect")
                current = urljoin(current, location)
                continue
            if resp.status != 200:
                return unknown(f"Page fetch: HTTP {resp.status} from {host}", "outcome_unknown")
            ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            if ctype not in ALLOWED_TYPES:
                return unknown(f"Page fetch: refused (content type {ctype or 'unknown'} not allowed)", "outcome_unknown")
            text = resp.body.decode("utf-8", "replace")
            if ctype == "text/html":
                text = html_to_text(text)
            head = f"Page fetch: https://{host}{path[:120]} (HTTP 200)\n"
            return done((head + text.strip())[:MAX_RESULT_CHARS])
        raise _Refused("redirect_limit")
    except _Refused as e:
        text = "Page fetch: refused (" + _REASONS.get(e.code, "not allowed") + ")"
        if not sent and e.code in _NOT_RUN_REASONS:
            return not_run(text, _NOT_RUN_REASONS[e.code])
        return unknown(text, _NOT_RUN_REASONS.get(e.code, "outcome_unknown"))      # a request went out; a refusal keeps its reason
    except Exception as e:
        logger.error("Page fetch failed: %s", e)
        if not sent and isinstance(e, http_client.Failed) and e.code in _NEVER_WRITTEN:
            return not_run("Page fetch: failed; see server logs.", "host_unreachable")
        return unknown("Page fetch: failed; see server logs.", "outcome_unknown")
