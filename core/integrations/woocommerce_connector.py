"""
WooCommerce connector for RagLeap Core integrations.

Uses the WooCommerce REST API (v3) directly over HTTP, through the shared client core/http_client.py (docs/http-client.md): one DNS lookup, the
connection goes to the checked address, cloud metadata and link-local addresses are always refused, and a store on a private network follows the
LAN policy of the client (warn first, refused under HTTP_PRIVATE_POLICY=enforce, opened by HTTP_PRIVATE_ALLOW). The store URL is written by the
operator, so the trust level is "owner" and enforcement is NOT forced (the warn default of the LAN decision, as for the REST connector).
No woocommerce SDK dependency. Auth is HTTP Basic (consumer_key:consumer_secret), built by hand into one header; the credentials are never put in
the URL and never logged. Behaviour changes from the `requests` version, on purpose: only https is accepted (Basic credentials must not travel in
plain text), redirects are not followed (use the final store address), proxy environment variables are not used, one page may take at most 30 s
and answer with at most 20 MiB.

Field usage:
    api_endpoint    -> store base URL (e.g. https://mystore.com,
                       no trailing slash, no /wp-json suffix)
    api_key         -> Consumer Key (ck_...)
    connection_string -> Consumer Secret (cs_...)
    query_template  -> resource type: 'orders' (default), 'products',
                       'customers', 'coupons', or 'refunds'
"""
import base64
import logging
from typing import Dict, List, Tuple
from urllib.parse import urlencode

from core import http_client
from core.integrations.base import BaseDatabaseConnector

logger = logging.getLogger(__name__)

WC_API_VERSION = "wc/v3"
TEST_SECONDS = 15
PAGE_SECONDS = 30
MAX_PAGE_BYTES = 20 * 1024 * 1024

RESOURCE_ENDPOINTS = {
    'orders': 'orders',
    'products': 'products',
    'customers': 'customers',
    'coupons': 'coupons',
    'refunds': 'products/refunds',
}


def _http_get(url: str, headers: Dict[str, str], *, purpose: str, seconds: float):
    """The one place this connector sends. The store URL is operator-configured, hence trust="owner"; `enforce` is left out on purpose (warn default)."""
    return http_client.request("GET", url, headers=headers, timeout=seconds, total_timeout=seconds, max_bytes=MAX_PAGE_BYTES,
                               purpose=purpose, trust="owner")


def _error_text(resp) -> str:
    try:
        err = resp.json().get("message")
    except Exception:
        err = None
    return str(err if err else resp.text())[:300]


class WooCommerceConnector(BaseDatabaseConnector):
    """Connector for WooCommerce stores using the REST API v3 (Consumer Key/Secret)."""

    def _base_url(self) -> str:
        store_url = (self.data_source.api_endpoint or '').strip().rstrip('/')
        if not store_url:
            raise ValueError("WooCommerce connector requires api_endpoint (store base URL)")
        return f"{store_url}/wp-json/{WC_API_VERSION}"

    def _auth(self) -> Tuple[str, str]:
        consumer_key = (self.data_source.api_key or '').strip()
        consumer_secret = (self.data_source.connection_string or '').strip()
        if not consumer_key or not consumer_secret:
            raise ValueError(
                "WooCommerce connector requires api_key (Consumer Key) and "
                "connection_string (Consumer Secret)"
            )
        return consumer_key, consumer_secret

    def _headers(self) -> Dict[str, str]:
        key, secret = self._auth()
        token = base64.b64encode(f"{key}:{secret}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {token}", "Accept": "application/json"}

    def test_connection(self) -> Tuple[bool, str]:
        try:
            base_url = self._base_url()
            headers = self._headers()
            resp = _http_get(f"{base_url}/orders?{urlencode({'per_page': 1})}", headers, purpose="woocommerce:test", seconds=TEST_SECONDS)
            if resp.status == 200:
                return True, "WooCommerce connection successful"
            return False, f"WooCommerce API error ({resp.status}): {_error_text(resp)}"
        except http_client.HttpClientError as e:
            return False, f"WooCommerce connection failed: {e.reason}"
        except ValueError as e:
            return False, str(e)
        except Exception as e:
            return False, f"WooCommerce connection failed: {type(e).__name__}"

    def fetch_data(self, user_identifier: str = None) -> List[Dict]:
        base_url = self._base_url()
        headers = self._headers()
        resource = (self.data_source.query_template or 'orders').strip().lower() or 'orders'
        path = RESOURCE_ENDPOINTS.get(resource)
        if not path:
            raise ValueError(
                f"Unsupported WooCommerce query_template: {resource}. "
                f"Use one of: {', '.join(sorted(RESOURCE_ENDPOINTS.keys()))}."
            )

        items = []
        page = 1
        try:
            while True:
                resp = _http_get(f"{base_url}/{path}?{urlencode({'per_page': 100, 'page': page})}", headers,
                                 purpose="woocommerce:fetch", seconds=PAGE_SECONDS)
                if resp.status != 200:
                    raise ValueError(f"WooCommerce API error ({resp.status}): {_error_text(resp)}")
                batch = resp.json()
                if not isinstance(batch, list) or not batch:
                    break
                items.extend(batch)
                if len(batch) < 100:
                    break
                page += 1
            if user_identifier:
                items = [
                    i for i in items
                    if str(i.get("customer_id", "")) == str(user_identifier)
                    or str(i.get("id", "")) == str(user_identifier)
                ]
            return items
        except ValueError:
            raise
        except http_client.HttpClientError as e:
            logger.error(f"WooCommerceConnector.fetch_data refused or failed ({e.code})")
            raise
        except Exception as e:
            logger.error(f"WooCommerceConnector.fetch_data error: {type(e).__name__}")
            raise
