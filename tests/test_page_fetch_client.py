"""
page_fetch on the shared HTTP client (trust "untrusted"). The REAL client runs with DNS and the connection faked (no network). What these pin:
the address matrix (the old is_global check let NAT64 and ::a.b.c.d through), the seam between the two policies (hostname allow list, run by
page_fetch before anything is dialed on EVERY hop; address class, run by the client), one deadline and one byte budget for the whole fetch,
the redirect cap as a setting, and the wildcard rules.
"""
import logging
import os
import socket
from types import SimpleNamespace

import pytest

from core import http_client as hc
from core import page_fetch as pf

PUBLIC = "93.184.216.34"
NON_PUBLIC_WORDING = "Page fetch: refused (host resolves to a non-public address)"
ALLOWLIST_WORDING = "Page fetch: refused (host not on the allowlist)"


def _addr(ip):
    return [(10 if ":" in ip else 2, 1, 6, "", (ip, 443) if ":" not in ip else (ip, 443, 0, 0))]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("BROWSER_FETCH_ENABLED", "true")
    monkeypatch.setenv("BROWSER_ALLOWED_DOMAINS", "docs.example.com, *.wiki.example.org")
    monkeypatch.setenv("BROWSER_ALLOW_WILDCARDS", "true")
    for k in ("HTTP_PRIVATE_POLICY", "HTTP_PRIVATE_ALLOW", "BROWSER_MAX_REDIRECTS", "BROWSER_FETCH_SECONDS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc, "_store_rows", lambda: [])
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)
    hc._reset_warnings()
    pf._warned_entries.clear()


class Net:
    """Fake DNS and a fake _send with a script: one (status, headers, body) per request, or an exception to raise."""

    def __init__(self, monkeypatch, dns=None, advance=None, clock=None):
        self.script, self.sends, self.lookups = [], [], []
        self.dns = dns or {}
        self.advance, self.clock = advance, clock

        def getaddrinfo(host, port, *a, **k):
            self.lookups.append(host)
            ip = self.dns.get(host, PUBLIC)
            if isinstance(ip, Exception):
                raise ip
            return _addr(ip)

        def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
            self.sends.append({"host": dest.host, "ips": dest.ips, "headers": dict(headers), "timeout": timeout, "deadline": deadline,
                               "max_bytes": max_bytes, "port": dest.port, "scheme": dest.scheme, "path": dest.path})
            if self.advance and self.clock is not None:
                self.clock[0] += self.advance[min(len(self.sends) - 1, len(self.advance) - 1)]
            r = self.script.pop(0)
            if isinstance(r, Exception):
                raise r
            status, hdrs, data = r
            return status, hdrs, data, dest.ips[0]
        monkeypatch.setattr(hc.socket, "getaddrinfo", getaddrinfo)
        monkeypatch.setattr(hc, "_send", send)


def _ok(body=b"hello", ctype="text/plain"):
    return (200, {"content-type": ctype}, body)


def _redirect(to, body=b""):
    return (302, {"location": to}, body)


# ---- address policy: the client's ----

SAMPLE = ["0.0.0.0", "10.1.1.1", "100.64.0.1", "127.0.0.1", "169.254.169.254", "172.16.0.1", "192.168.0.1", "198.18.0.1", "203.0.113.1",
          "224.0.0.1", "240.0.0.1", "::1", "fc00::1", "fe80::1", "ff02::1", "::ffff:10.0.0.1", "2002:0a00:0001::1", "2001::1",
          "64:ff9b::a00:1", "64:ff9b::7f00:1", "::7f00:1", "::a00:1"]


@pytest.mark.parametrize("ip", SAMPLE)
def test_a_listed_host_that_resolves_to_a_non_public_address_is_refused_and_nothing_connects(monkeypatch, ip):
    net = Net(monkeypatch, dns={"docs.example.com": ip})
    pf.validate_url("https://docs.example.com/x")                       # the hostname policy passes: it is the ADDRESS that fails
    assert pf.fetch_page("https://docs.example.com/x") == NON_PUBLIC_WORDING and net.sends == []


def test_every_address_of_a_host_must_be_public(monkeypatch):
    Net(monkeypatch)
    monkeypatch.setattr(hc.socket, "getaddrinfo", lambda *a, **k: _addr(PUBLIC) + _addr("10.0.0.5"))
    monkeypatch.setattr(hc, "_send", lambda *a, **k: (_ for _ in ()).throw(AssertionError("connected")))
    assert pf.fetch_page("https://docs.example.com/x") == NON_PUBLIC_WORDING


def test_the_allow_list_alone_opens_nothing_private_but_the_owners_address_list_does(monkeypatch):
    net = Net(monkeypatch, dns={"docs.example.com": "10.0.0.5"})
    net.script = [_ok()]
    assert pf.fetch_page("https://docs.example.com/x") == NON_PUBLIC_WORDING
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.5")
    assert "hello" in pf.fetch_page("https://docs.example.com/x") and len(net.sends) == 1
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "169.254.169.254")
    net2 = Net(monkeypatch, dns={"docs.example.com": "169.254.169.254"})
    assert pf.fetch_page("https://docs.example.com/x") == NON_PUBLIC_WORDING and net2.sends == []


# ---- the seam: hostname policy first, on every hop, with its own reason ----

def test_an_unlisted_host_is_refused_before_any_dns_lookup_or_connection(monkeypatch):
    net = Net(monkeypatch)
    assert pf.fetch_page("https://evil.example.net/x") == ALLOWLIST_WORDING
    assert net.lookups == [] and net.sends == []


def test_a_global_address_on_an_unlisted_hostname_is_still_refused(monkeypatch):
    net = Net(monkeypatch, dns={"evil.example.net": PUBLIC})
    assert pf.fetch_page("https://evil.example.net/x") == ALLOWLIST_WORDING and net.sends == []


def test_a_listed_host_that_redirects_to_an_unlisted_public_host_is_refused_on_that_hop(monkeypatch):
    net = Net(monkeypatch)
    net.script = [_redirect("https://evil.example.net/x"), _ok()]
    assert pf.fetch_page("https://docs.example.com/x") == ALLOWLIST_WORDING
    assert len(net.sends) == 1 and net.lookups == ["docs.example.com"]        # the second host was never resolved, let alone dialed


def test_a_redirect_to_another_listed_host_is_followed_and_each_hop_is_checked(monkeypatch):
    net = Net(monkeypatch)
    net.script = [_redirect("https://a.wiki.example.org/y"), _ok(b"done")]
    assert "done" in pf.fetch_page("https://docs.example.com/x")
    assert [s["host"] for s in net.sends] == ["docs.example.com", "a.wiki.example.org"] and net.lookups == ["docs.example.com", "a.wiki.example.org"]


@pytest.mark.parametrize("target", ["http://docs.example.com/x", "https://docs.example.com:8443/x", "https://127.0.0.1/x",
                                    "https://user:pw@docs.example.com/x", "https://docs.example.com.evil.net/x", "ftp://docs.example.com/"])
def test_every_hop_gets_the_full_hostname_policy(monkeypatch, target):
    net = Net(monkeypatch)
    net.script = [_redirect(target), _ok()]
    assert "refused" in pf.fetch_page("https://docs.example.com/x") and len(net.sends) == 1


def test_the_two_policies_have_different_wording():
    assert ALLOWLIST_WORDING != NON_PUBLIC_WORDING


# ---- one deadline and one byte budget for the whole fetch ----

def _clock(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(pf, "time", SimpleNamespace(monotonic=lambda: now[0]))
    return now


def test_the_deadline_is_one_for_all_hops_and_each_hop_gets_only_what_is_left(monkeypatch):
    now = _clock(monkeypatch)
    net = Net(monkeypatch, advance=[14.0], clock=now)
    net.script = [_redirect("/a"), _redirect("/b"), _redirect("/c"), _ok()]
    base = hc.time.monotonic()
    out = pf.fetch_page("https://docs.example.com/x")
    assert out == "Page fetch: refused (time budget used up)" and len(net.sends) == 3          # 14 s each: the fourth hop has nothing left
    for s, left in zip(net.sends, (30.0, 16.0, 2.0)):
        assert abs((s["deadline"] - base) - left) < 1.5, (s["deadline"] - base, left)
    assert [round(s["timeout"], 1) for s in net.sends] == [15.0, 15.0, 2.0]       # the per-operation timeout shrinks with what is left


@pytest.mark.parametrize("first_hop_takes, runs", [(29.0, True), (29.5, False), (30.0, False), (45.0, False)])
def test_a_hop_with_less_than_the_minimum_left_does_not_start(monkeypatch, first_hop_takes, runs):
    now = _clock(monkeypatch)
    net = Net(monkeypatch, advance=[first_hop_takes, 0.0], clock=now)
    net.script = [_redirect("/a"), _ok(b"fine")]
    out = pf.fetch_page("https://docs.example.com/x")
    if runs:
        assert "fine" in out and len(net.sends) == 2          # exactly 1.0 s left is enough
    else:
        assert out == "Page fetch: refused (time budget used up)" and len(net.sends) == 1 and net.lookups == ["docs.example.com"]


def test_the_total_time_is_a_setting_with_bounds(monkeypatch):
    for raw, want in (("", 30.0), ("abc", 30.0), ("1", 5.0), ("600", 120.0), ("45", 45.0)):
        monkeypatch.setenv("BROWSER_FETCH_SECONDS", raw)
        assert pf._total_seconds() == want


def test_the_byte_budget_is_shared_a_redirect_answers_body_counts(monkeypatch):
    net = Net(monkeypatch)
    net.script = [_redirect("/a", body=b"x" * 600_000), _ok(b"y")]
    pf.fetch_page("https://docs.example.com/x")
    assert net.sends[0]["max_bytes"] == pf.MAX_BYTES and net.sends[1]["max_bytes"] == pf.MAX_BYTES - 600_000


def test_a_chain_of_big_redirect_bodies_runs_out_of_bytes_with_the_clients_own_reason(monkeypatch):
    net = Net(monkeypatch)
    net.script = [hc.Failed("too_large")]
    assert pf.fetch_page("https://docs.example.com/x") == "Page fetch: refused (response too large)"


# ---- the redirect cap is a setting ----

def _chain(net, n, final=True):
    net.script = [_redirect("/r%d" % i) for i in range(n)] + ([_ok(b"end")] if final else [])


@pytest.mark.parametrize("setting, redirects, ok", [(None, 3, True), (None, 4, False), ("1", 1, True), ("1", 2, False), ("0", 0, True),
                                                    ("0", 1, False), ("5", 5, True), ("5", 6, False), ("99", 10, True), ("99", 11, False),
                                                    ("abc", 3, True), ("abc", 4, False), ("-2", 0, True), ("-2", 1, False)])
def test_the_redirect_cap_is_a_setting_with_a_low_default_and_bounds(monkeypatch, setting, redirects, ok):
    if setting is not None:
        monkeypatch.setenv("BROWSER_MAX_REDIRECTS", setting)
    net = Net(monkeypatch)
    _chain(net, redirects)
    out = pf.fetch_page("https://docs.example.com/x")
    if ok:
        assert "end" in out and len(net.sends) == redirects + 1
    else:
        assert out == "Page fetch: refused (too many redirects)"


def test_the_redirect_limit_has_its_own_code_and_a_missing_location_another(monkeypatch):
    assert pf._REASONS["redirect_limit"] == "too many redirects" and pf._REASONS["redirect"] == "redirect without a location"
    net = Net(monkeypatch)
    net.script = [(302, {}, b"")]
    assert pf.fetch_page("https://docs.example.com/x") == "Page fetch: refused (redirect without a location)"


# ---- failures keep fixed wording ----

@pytest.mark.parametrize("exc, wording", [(hc.Failed("timeout"), "Page fetch: refused (response too slow)"),
                                          (hc.Failed("too_large"), "Page fetch: refused (response too large)"),
                                          (hc.Failed("connect"), "Page fetch: failed; see server logs."),
                                          (hc.Failed("tls"), "Page fetch: failed; see server logs."),
                                          (hc.Failed("protocol"), "Page fetch: failed; see server logs.")])
def test_client_failures_map_to_fixed_wording_and_no_library_text(monkeypatch, exc, wording):
    net = Net(monkeypatch)
    net.script = [exc]
    assert pf.fetch_page("https://docs.example.com/x") == wording


def test_a_host_that_does_not_resolve_says_so(monkeypatch):
    net = Net(monkeypatch, dns={"docs.example.com": socket.gaierror("x")})
    assert pf.fetch_page("https://docs.example.com/x") == "Page fetch: refused (host did not resolve)" and net.sends == []


def test_what_is_sent_is_clean(monkeypatch):
    net = Net(monkeypatch)
    net.script = [_ok(b"<p>x</p>", "text/html; charset=utf-8")]
    pf.fetch_page("https://docs.example.com/x?y=1")
    s = net.sends[0]
    assert s["scheme"] == "https" and s["port"] == 443 and s["host"] == "docs.example.com" and s["ips"] == [PUBLIC] and s["path"] == "/x?y=1"
    assert s["headers"]["User-Agent"] == pf.USER_AGENT and s["headers"]["Accept-Encoding"] == "identity" and s["headers"]["Connection"] == "close"
    assert s["headers"]["Accept"].startswith("text/html") and not ({"Cookie", "Authorization", "Referer"} & set(s["headers"]))


def test_the_old_address_check_and_transport_are_gone():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "core", "page_fetch.py"), encoding="utf-8").read()
    assert not hasattr(pf, "resolve_public") and not hasattr(pf, "_request")
    for needle in ("is_global", "import socket", "import ssl", "http.client", "getaddrinfo", "create_connection"):
        assert needle not in src, needle


# ---- wildcards ----

def test_a_plain_entry_is_an_exact_host_and_does_not_admit_subdomains():
    assert pf.host_allowed("docs.example.com") and not pf.host_allowed("sub.docs.example.com") and not pf.host_allowed("xdocs.example.com")


def test_a_wildcard_is_ignored_without_its_own_setting_and_says_so_once(monkeypatch, caplog):
    monkeypatch.delenv("BROWSER_ALLOW_WILDCARDS")
    with caplog.at_level(logging.WARNING, logger=pf.logger.name):
        for _ in range(3):
            assert pf.allowed_domains() == ["docs.example.com"]
            assert not pf.host_allowed("a.wiki.example.org")
    lines = [r.getMessage() for r in caplog.records if "ignored" in r.getMessage()]
    assert len(lines) == 1 and "BROWSER_ALLOW_WILDCARDS=true" in lines[0] and "*.wiki.example.org" in lines[0]


def test_only_wildcards_and_no_setting_means_the_tool_is_not_enabled(monkeypatch):
    monkeypatch.setenv("BROWSER_ALLOWED_DOMAINS", "*.wiki.example.org")
    assert pf.enabled()
    monkeypatch.delenv("BROWSER_ALLOW_WILDCARDS")
    assert not pf.enabled() and pf.fetch_page("https://a.wiki.example.org/") == "Page fetch: refused (not enabled)"


def test_with_the_setting_a_wildcard_matches_subdomains_at_any_depth_but_not_the_bare_domain():
    assert pf.host_allowed("a.wiki.example.org") and pf.host_allowed("a.b.wiki.example.org")
    assert not pf.host_allowed("wiki.example.org") and not pf.host_allowed("evilwiki.example.org") and not pf.host_allowed("wiki.example.org.evil.net")


@pytest.mark.parametrize("entry", ["*.github.io", "*.pages.dev", "*.s3.amazonaws.com", "*.eu-west-1.amazonaws.com", "*.foo.herokuapp.com",
                                   "*.workers.dev", "*.vercel.app", "*.blogspot.com"])
def test_a_wildcard_on_a_shared_hosting_suffix_is_refused_even_with_the_setting(monkeypatch, caplog, entry):
    monkeypatch.setenv("BROWSER_ALLOWED_DOMAINS", "docs.example.com, " + entry)
    with caplog.at_level(logging.WARNING, logger=pf.logger.name):
        assert pf.allowed_domains() == ["docs.example.com"]
    assert any("shared-hosting" in r.getMessage() and entry in r.getMessage() for r in caplog.records)


def test_an_exact_host_on_a_shared_suffix_and_a_lookalike_wildcard_are_fine(monkeypatch):
    monkeypatch.setenv("BROWSER_ALLOWED_DOMAINS", "user.github.io, *.notgithub.io, *.github.io.example.com")
    assert pf.allowed_domains() == ["user.github.io", "*.notgithub.io", "*.github.io.example.com"]
    assert pf.host_allowed("user.github.io") and not pf.host_allowed("other.github.io")


def test_tld_wildcards_and_bare_names_are_still_dropped(monkeypatch):
    monkeypatch.setenv("BROWSER_ALLOWED_DOMAINS", "com, *.com, *.org, localhost, docs.example.com")
    assert pf.allowed_domains() == ["docs.example.com"]


# ---- the client option page_fetch uses ----

def test_return_redirects_hands_the_redirect_back_only_when_asked():
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/r":
                self.send_response(302)
                self.send_header("Location", "/ok")
                self.send_header("Content-Length", "0")
            else:
                self.send_response(200)
                self.send_header("Content-Length", "2")
            self.end_headers()
            if self.path != "/r":
                self.wfile.write(b"ok")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/r" % srv.server_address[1]
    try:
        kw = dict(allow_http=True, purpose="t", trust="owner")
        with pytest.raises(hc.Failed) as e:
            hc.request("GET", url, **kw)
        assert e.value.code == "redirect_not_followed"
        r = hc.request("GET", url, return_redirects=True, **kw)
        assert r.status == 302 and r.headers["location"] == "/ok"
        r = hc.request("GET", url, return_redirects=True, max_redirects=2, **kw)      # with redirects on, the client follows as before
        assert r.status == 200 and r.body == b"ok"
    finally:
        srv.shutdown()
        srv.server_close()


# ---- reason fidelity (Boardy, after #1865) ----

def _sleepy(monkeypatch, exc, delay):
    import time as _t

    def send(dest, method, headers, body, timeout, deadline, max_bytes, truncate=False):
        _t.sleep(delay)
        raise exc
    monkeypatch.setattr(hc.socket, "getaddrinfo", lambda *a, **k: _addr(PUBLIC))
    monkeypatch.setattr(hc, "_send", send)


def test_a_read_cut_short_by_the_shared_budget_says_the_budget_ran_out(monkeypatch):
    monkeypatch.setattr(pf, "_total_seconds", lambda: 0.3)
    monkeypatch.setattr(pf, "MIN_HOP_SECONDS", 0.05)
    _sleepy(monkeypatch, hc.Failed("timeout"), 0.35)
    assert pf.fetch_page("https://docs.example.com/x") == "Page fetch: refused (time budget used up)"


def test_a_timeout_with_budget_left_says_the_response_was_too_slow(monkeypatch):
    _sleepy(monkeypatch, hc.Failed("timeout"), 0.0)
    assert pf.fetch_page("https://docs.example.com/x") == "Page fetch: refused (response too slow)"


def test_the_hop_is_told_the_fetch_deadline(monkeypatch):
    seen = []
    real = hc.request

    def spy(*a, **k):
        seen.append(k.get("budget_deadline"))
        return real(*a, **k)
    net = Net(monkeypatch)
    net.script = [_redirect("/a"), _ok(b"x")]
    monkeypatch.setattr(pf.http_client, "request", spy)
    pf.fetch_page("https://docs.example.com/x")
    assert len(seen) == 2 and seen[0] == seen[1] and seen[0] is not None
