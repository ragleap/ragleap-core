"""
Generic REST API connector for RagLeap Core integrations.
Ported from production's api/addon_services.py — logic unchanged.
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
FETCH_MAX_BYTES = 20 * 1024 * 1024
FETCH_TOTAL_SECONDS = 120


def _trust_level(template: str, user_identifier) -> str:
    """"owner" without a user identifier; with one, "untrusted" when a placeholder sits in the host part (before the first / ? or #
    after the scheme), otherwise "user_influenced"."""
    if not user_identifier:
        return "owner"
    rest = template.split("://", 1)[1] if "://" in template else template
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    return "untrusted" if ("{{user_id}}" in authority or "{{user_identifier}}" in authority) else "user_influenced"


class RestAPIConnector(BaseDatabaseConnector):
    """REST API connector"""

    def test_connection(self) -> Tuple[bool, str]:
        try:
            endpoint = self.data_source.api_endpoint
            headers = self.data_source.api_headers or {}

            if self.data_source.api_key:
                headers['Authorization'] = f'Bearer {self.data_source.api_key}'

            # http is allowed here as before (many business APIs are on a private network); redirects stay off.
            response = http_client.request("GET", endpoint, headers=headers, timeout=10, total_timeout=15,
                                           allow_http=True, purpose="rest_api:test", trust="owner")

            if response.status == 200:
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
            headers = self.data_source.api_headers or {}

            if self.data_source.api_key:
                headers['Authorization'] = f'Bearer {self.data_source.api_key}'

            trust = _trust_level(endpoint, user_identifier)
            if user_identifier:
                # The identifier is outside input: encode it so it stays ONE path or query value (it cannot add a path, a query,
                # a fragment, a user name or another host), and give the call its trust level (see the note at the top).
                safe_id = quote(str(user_identifier), safe="")
                endpoint = endpoint.replace('{{user_id}}', safe_id)
                endpoint = endpoint.replace('{{user_identifier}}', safe_id)

            response = http_client.request("GET", endpoint, headers=headers, timeout=30, total_timeout=FETCH_TOTAL_SECONDS,
                                           max_bytes=FETCH_MAX_BYTES, allow_http=True,
                                           purpose="rest_api:fetch_user" if user_identifier else "rest_api:fetch",
                                           trust=trust)
            if not response.ok:
                raise RuntimeError(f"API returned status {response.status}")

            data = response.json()

            if isinstance(data, list):
                return data
            elif isinstance(data, dict):
                for key in ['data', 'results', 'items', 'records']:
                    if key in data and isinstance(data[key], list):
                        return data[key]
                return [data]

            return []

        except http_client.HttpClientError as e:
            logger.error(f"REST API fetch refused or failed ({e.code})")
            raise
        except Exception as e:
            logger.error(f"REST API fetch error: {type(e).__name__}")
            raise
