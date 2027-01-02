"""
Generic REST API connector for RagLeap Core integrations.
Ported from production's api/addon_services.py; the HTTP part now goes through core/http_client.py.
"""
import logging
import re
from typing import Dict, List, Tuple
from urllib.parse import quote

from core import http_client
from core.integrations.base import BaseDatabaseConnector

logger = logging.getLogger(__name__)


# Every request goes through core/http_client.py (docs/http-client.md): one DNS lookup, the connection goes to the checked address,
# cloud metadata and link-local destinations are always refused, redirects are OFF, the answer has a size cap.
# Who shapes the URL (Boardy's condition for the first caller PR):
# - test_connection and a sync without a user: the endpoint was configured by an owner or admin (the integrations routes need the
#   admin role) -> trust="owner": the module default (warn for private networks) applies.
# - fetch_data WITH a user identifier: the identifier comes from outside (a chat user, an inbound payload) and is placed into the
#   endpoint template. Where it lands decides the level: in the path or query -> trust="user_influenced" (the host is the owner's);
#   in the host part of the template -> trust="untrusted". Both need HTTP_PRIVATE_ALLOW for a private destination, whatever
#   HTTP_PRIVATE_POLICY says. The caller names the level on every call; the module's default is "untrusted" (fails closed).
# No caller passes a user identifier today (tests/test_rest_api_placeholders.py pins that): a new caller must add itself ON PURPOSE.
# The size and time limits are settings read at call time: REST_FETCH_MAX_MB and REST_FETCH_SECONDS.
KNOWN_PLACEHOLDERS = ("{{user_id}}", "{{user_identifier}}")
_ANY_PLACEHOLDER = re.compile(r"\{\{[^{}]*\}\}")
MAX_MB_DEFAULT, MAX_MB_BOUNDS = 20, (1, 200)
SECONDS_DEFAULT, SECONDS_BOUNDS = 120, (10, 900)
# Top-level markers of a paged answer. Only the root object is read, never a nested field or a record.
# Cursor-type markers carry a value (a token, a URL, a page number): numeric 0 or the string "0" is NOT read as "done" there, because
# cursor and page-index APIs commonly start at 0 and the page after it would be dropped silently. Boolean-type markers keep the plain
# rule (0 means false).
CURSOR_MARKERS = ("next", "next_page", "next_page_url", "nextPageToken")
BOOLEAN_MARKERS = ("has_more", "hasMore")
PAGE_MARKERS = CURSOR_MARKERS + BOOLEAN_MARKERS
_LINK_NEXT = re.compile(r'<[^>]*>[^,]*;\s*rel\s*=\s*"?[^",]*\bnext\b', re.I)


class PaginationNotSupported(RuntimeError):
    """The API says there is more data than one answer holds."""


class PaginationCursorZero(PaginationNotSupported):
    """A cursor-type marker has the value 0: it may be a sentinel for "no more" or the start of a paged API. The fixes are opposite, so
    this has its own message."""


def _max_bytes() -> int:
    return int(http_client.env_number("REST_FETCH_MAX_MB", MAX_MB_DEFAULT, MAX_MB_BOUNDS) * 1024 * 1024)


def _total_seconds() -> float:
    return http_client.env_number("REST_FETCH_SECONDS", SECONDS_DEFAULT, SECONDS_BOUNDS)


def _where(template: str, start: int) -> str:
    """"host" when the position lies in the authority part of the template (after the scheme, before the first / ? or #),
    otherwise "path_or_query"."""
    scheme_end = template.find("://") + 3 if "://" in template else 0
    authority = re.split(r"[/?#]", template[scheme_end:], maxsplit=1)[0]
    return "host" if start < scheme_end + len(authority) else "path_or_query"


def _prepare(template: str, user_identifier) -> Tuple[str, str]:
    """-> (url, trust). A template may contain only the two known placeholders. Refuses, with the POSITION in the reason (the trust
    consequence differs), when another placeholder is present, when a known one needs an identifier and none was given (an empty value
    would turn /users/{id} into /users/), or when one is left after filling. Without a placeholder the endpoint is the owner's."""
    template = template or ""
    found = [(m.group(0), m.start()) for m in _ANY_PLACEHOLDER.finditer(template)]
    for text, start in found:
        if text not in KNOWN_PLACEHOLDERS:
            raise http_client.Refused("placeholder_unknown_" + _where(template, start))
    known = [(t, s) for t, s in found if t in KNOWN_PLACEHOLDERS]
    if not known:
        if "{{" in template:   # a broken placeholder such as "{{user_id}" is never sent as it is
            raise http_client.Refused("placeholder_unfilled_" + _where(template, template.index("{{")))
        return template, "owner"
    where = "host" if any(_where(template, s) == "host" for _, s in known) else "path_or_query"
    if not user_identifier:
        raise http_client.Refused("identifier_missing_" + where)
    # The identifier is outside input: encoded so it stays ONE path or query value (it cannot add a path, a query, a fragment, a user
    # name or another host).
    safe_id = quote(str(user_identifier), safe="")
    url = template
    for text in KNOWN_PLACEHOLDERS:
        url = url.replace(text, safe_id)
    if "{{" in url:
        raise http_client.Refused("placeholder_unfilled_" + where)
    return url, ("untrusted" if where == "host" else "user_influenced")


def _is_true(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() not in ("", "false", "0", "null", "none", "no")
    if isinstance(value, (list, dict)):
        return len(value) > 0
    return True


def _is_cursor_zero(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value == 0
    return isinstance(value, str) and value.strip() == "0"


def _check_not_paged(response, data) -> None:
    """The connector reads ONE answer. When the API says more data exists, storing page 1 as complete would be wrong, so it fails loudly.
    Limits: only the root object's markers and a Link header are read; an API that signals paging some other way is not detected."""
    if _LINK_NEXT.search(response.headers.get("link", "") or ""):
        raise PaginationNotSupported(_MORE)
    if not isinstance(data, dict):
        return
    for key in CURSOR_MARKERS:
        if key in data and _is_cursor_zero(data[key]):
            raise PaginationCursorZero(
                "the paging marker '%s' has the value 0, which can mean 'no more data' or the start of a paged API; "
                "if this API has no more data, mark the data source single page; if it has more pages, "
                "pagination is not supported" % key)
    if any(_is_true(data.get(k)) for k in PAGE_MARKERS):
        raise PaginationNotSupported(_MORE)


_MORE = ("the API says there is more data; pagination is not supported; "
         "mark the data source single page if this is intended")


class RestAPIConnector(BaseDatabaseConnector):
    """REST API connector"""

    def test_connection(self) -> Tuple[bool, str]:
        try:
            endpoint = self.data_source.api_endpoint
            headers = dict(self.data_source.api_headers or {})

            if self.data_source.api_key:
                headers['Authorization'] = f'Bearer {self.data_source.api_key}'

            # http is allowed here as before (many business APIs are on a private network); redirects stay off.
            # The endpoint is sent as stored (an owner's test of a template is not filled with a user value).
            response = http_client.request("GET", endpoint, headers=headers, timeout=10, total_timeout=15,
                                           allow_http=True, purpose="rest_api:test", trust="owner")

            if response.ok:
                return True, "Connection successful"
            else:
                return False, f"API returned status {response.status}"

        except http_client.HttpClientError as e:
            return False, f"Connection failed: {e.reason}"
        except Exception as e:
            return False, f"Connection failed: {type(e).__name__}"

    def fetch_data(self, user_identifier: str = None) -> List[Dict]:
        try:
            endpoint = self.data_source.api_endpoint
            headers = dict(self.data_source.api_headers or {})

            if self.data_source.api_key:
                headers['Authorization'] = f'Bearer {self.data_source.api_key}'

            url, trust = _prepare(endpoint, user_identifier)
            response = http_client.request("GET", url, headers=headers, timeout=30, total_timeout=_total_seconds(),
                                           max_bytes=_max_bytes(), allow_http=True,
                                           purpose="rest_api:fetch_user" if user_identifier else "rest_api:fetch",
                                           trust=trust)
            if not response.ok:
                raise RuntimeError(f"API returned status {response.status}")

            if response.status == 204:
                return []

            data = response.json()
            if not getattr(self.data_source, "single_page", False):
                _check_not_paged(response, data)

            if isinstance(data, list):
                return data
            elif isinstance(data, dict):
                for key in ['data', 'results', 'items', 'records']:
                    if key in data and isinstance(data[key], list):
                        return data[key]
                return [data]

            if data is None:
                return []
            raise RuntimeError(
                "REST API returned unsupported JSON type: %s" % type(data).__name__
            )

        except http_client.HttpClientError as e:
            logger.error(f"REST API fetch refused or failed ({e.code})")
            raise
        except Exception as e:
            logger.error(f"REST API fetch error: {type(e).__name__}")
            raise
