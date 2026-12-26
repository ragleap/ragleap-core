"""The mail connection of core/action_senders.send_email: SMTP_HOST is checked like any other outbound destination, and the
connection goes to a checked address while TLS is still verified against the configured name. There is no MX lookup; if one
is ever added, every hop needs the same check."""
import ipaddress
import re
import smtplib

from core import http_client

_SMTP_HOST_FORM = re.compile(r"[A-Za-z0-9._-]{1,253}")


def checked_addresses(host: str, port: int) -> list:
    """The addresses the mail connection may use. SMTP_HOST is checked by the shared client's rules (owner setting): every
    address the name resolves to is checked before any of them is tried; metadata and link-local are always refused; a
    private address follows HTTP_PRIVATE_POLICY and HTTP_PRIVATE_ALLOW."""
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
        if not _SMTP_HOST_FORM.fullmatch(host):
            raise http_client.Refused("host")
    name = "[%s]" % host if literal is not None and literal.version == 6 else host
    return http_client.check_url("https://%s:%d/" % (name, port), purpose="smtp send", trust="owner").ips


def _connect_checked(addresses: list, port: int, timeout: float):
    """Opens a socket to a CHECKED address; the name is not resolved again."""
    last = OSError("no address")
    for ip in addresses:
        try:
            return http_client._open(ip, port, timeout)
        except OSError as e:
            last = e
    raise last


class CheckedSMTP(smtplib.SMTP):
    """smtplib keeps the configured name for TLS verification (starttls), but dials only the checked addresses."""

    def __init__(self, host, port, addresses, **kwargs):
        self._addresses = addresses
        super().__init__(host, port, **kwargs)

    def _get_socket(self, host, port, timeout):
        return _connect_checked(self._addresses, port, timeout)


class CheckedSMTPSSL(smtplib.SMTP_SSL):
    def __init__(self, host, port, addresses, **kwargs):
        self._addresses = addresses
        self._name = host
        super().__init__(host, port, **kwargs)

    def _get_socket(self, host, port, timeout):
        return self.context.wrap_socket(_connect_checked(self._addresses, port, timeout), server_hostname=self._name)
