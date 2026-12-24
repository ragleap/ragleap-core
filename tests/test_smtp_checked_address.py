"""SMTP_HOST is checked before the mail connection, which goes to a checked address and verifies TLS against the name."""
import io
import os
import smtplib
from unittest.mock import patch

import pytest

from core import action_senders, http_client, smtp_transport

PUBLIC, PUBLIC_2, METADATA, PRIVATE = "93.184.216.34", "93.184.216.35", "169.254.169.254", "10.0.0.5"


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.delenv("HTTP_PRIVATE_POLICY", raising=False)
    monkeypatch.delenv("HTTP_PRIVATE_ALLOW", raising=False)
    http_client._reset_warnings()


def _dns(monkeypatch, *ips):
    asked = []

    def resolve(host, port):
        asked.append(host)
        return [(2, 1, 6, "", (ip, port)) for ip in ips]

    monkeypatch.setattr(http_client, "_resolve", resolve)
    return asked


class _Sock:
    def __init__(self, replies):
        self.replies, self.sent = replies, []

    def makefile(self, mode):
        return io.BytesIO(self.replies)

    def sendall(self, data):
        self.sent.append(data)

    def close(self):
        pass


def _opened(monkeypatch, replies=b"220 ready\r\n", fail=()):
    opened = []

    def open_(ip, port, timeout):
        opened.append(ip)
        if ip in fail:
            raise OSError("down")
        return _Sock(replies)

    monkeypatch.setattr(http_client, "_open", open_)
    return opened


def test_one_bad_address_among_good_ones_refuses_the_whole_name(monkeypatch):
    _dns(monkeypatch, PUBLIC, METADATA)
    with pytest.raises(http_client.Refused):
        smtp_transport.checked_addresses("mail.example.com", 587)


def test_a_private_relay_follows_the_policy_and_the_allow_list(monkeypatch):
    _dns(monkeypatch, PRIVATE)
    assert smtp_transport.checked_addresses("relay.example.com", 25) == [PRIVATE]
    monkeypatch.setenv("HTTP_PRIVATE_POLICY", "enforce")
    with pytest.raises(http_client.Refused):
        smtp_transport.checked_addresses("relay.example.com", 25)
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "relay.example.com")
    assert smtp_transport.checked_addresses("relay.example.com", 25) == [PRIVATE]


@pytest.mark.parametrize("host", ["mail.example.com/x", "user@mail.example.com", "mail.example.com:25", "a b"])
def test_a_host_that_is_not_a_plain_name_is_refused_without_a_lookup(monkeypatch, host):
    asked = _dns(monkeypatch, PUBLIC)
    with pytest.raises(http_client.Refused):
        smtp_transport.checked_addresses(host, 587)
    assert asked == []


class _Stop(Exception):
    pass


class _Context:
    def __init__(self):
        self.names = []

    def wrap_socket(self, sock, server_hostname=None):
        self.names.append(server_hostname)
        raise _Stop()


def test_starttls_dials_the_checked_address_and_verifies_the_name(monkeypatch):
    opened = _opened(monkeypatch, b"220 ready\r\n250-x\r\n250 STARTTLS\r\n220 go\r\n")
    context = _Context()
    smtp = smtp_transport.CheckedSMTP("mail.example.com", 587, [PUBLIC], timeout=5)
    with pytest.raises(_Stop):
        smtp.starttls(context=context)
    assert opened == [PUBLIC] and context.names == ["mail.example.com"]


def test_port_465_dials_the_checked_address_and_verifies_the_name(monkeypatch):
    opened = _opened(monkeypatch)
    context = _Context()
    context.verify_mode = None
    with pytest.raises(_Stop):
        smtp_transport.CheckedSMTPSSL("mail.example.com", 465, [PUBLIC], timeout=5, context=context)
    assert opened == [PUBLIC] and context.names == ["mail.example.com"]


def test_the_next_checked_address_is_tried_when_one_is_down(monkeypatch):
    opened = _opened(monkeypatch, fail=(PUBLIC,))
    smtp_transport.CheckedSMTP("mail.example.com", 587, [PUBLIC, PUBLIC_2], timeout=5)
    assert opened == [PUBLIC, PUBLIC_2]


def test_a_refused_mail_host_opens_no_connection(monkeypatch, caplog):
    _dns(monkeypatch, METADATA)
    opened = _opened(monkeypatch)
    env = {"SMTP_HOST": "mail.example.com", "SMTP_FROM": "bot@example.com", "EMAIL_ALLOWED_RECIPIENTS": "a@example.com"}
    with patch.dict(os.environ, env):
        assert action_senders.send_email("a@example.com", "hi") is False
    assert opened == [] and http_client.REASONS["blocked_metadata"] in caplog.text
