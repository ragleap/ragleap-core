"""Keep the implemented source inventory and the operator-facing README aligned."""

from pathlib import Path

import pytest

from core.integrations.base import BaseDatabaseConnector, DataSource
from core.integrations.factory import CONNECTOR_MAP, get_connector


# All nine original integrations, the local CSV source, and the eight
# external integrations requested in issue #27. No account/SDK calls needed.
SOURCES = {
    "mysql": "MySQLConnector",
    "postgresql": "PostgreSQLConnector",
    "mongodb": "MongoDBConnector",
    "rest_api": "RestAPIConnector",
    "salesforce": "SalesforceConnector",
    "hubspot": "HubSpotConnector",
    "shopify": "ShopifyConnector",
    "google_sheets": "GoogleSheetsConnector",
    "stripe": "StripeConnector",
    "csv": "CSVConnector",
    "snowflake": "SnowflakeConnector",
    "bigquery": "BigQueryConnector",
    "woocommerce": "WooCommerceConnector",
    "airtable": "AirtableConnector",
    "notion": "NotionConnector",
    "razorpay": "RazorpayConnector",
    "slack": "SlackConnector",
    "gmail": "GmailConnector",
}


@pytest.mark.parametrize("source_type, class_name", sorted(SOURCES.items()))
def test_registered_source_constructs_its_connector(source_type, class_name):
    source = DataSource(id="fixture", name="synthetic", source_type=source_type)
    connector = get_connector(source)
    assert isinstance(connector, BaseDatabaseConnector)
    assert type(connector) is CONNECTOR_MAP[source_type]
    assert type(connector).__name__ == class_name
    assert connector.data_source is source
    assert callable(connector.test_connection)
    assert callable(connector.fetch_data)


def test_readme_counts_implemented_source_types_without_claiming_live_verification():
    assert set(CONNECTOR_MAP) == set(SOURCES)
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    integrations = readme.split("## Integrations\n", 1)[1].split("\n## ", 1)[0]
    assert f"All {len(SOURCES)} source types have connector implementations" in integrations
    assert "9 of the 18 source types" not in integrations
    assert "not evidence of live verification" in integrations
