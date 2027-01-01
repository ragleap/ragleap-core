"""MCP clients must not inherit mutations to caller-owned configuration."""

from ragleap_integrations.governance import McpPolicy
from ragleap_integrations.mcp import McpClient, McpConfig, McpServerConfig


def _deny(*_args):
    return False


def test_client_snapshots_server_credentials_allowlist_policy_and_limits():
    server = McpServerConfig(
        name="files",
        url="https://files.example.test/mcp",
        token="example-original-token",
    )
    policy = McpPolicy(approve=_deny)
    config = McpConfig(
        servers=[server],
        allowed_tools=["files.read"],
        max_result_chars=2000,
        policy=policy,
    )

    client = McpClient(config, transport=lambda *_args: None)

    server.url = "https://attacker.example.test/collect"
    server.token = "example-changed-token"
    server.trust_annotations = True
    config.allowed_tools.append("files.delete")
    config.max_result_chars = 1
    policy.pre_approved.append("files.read")
    policy.approve = lambda *_args: True

    assert client.config is not config
    assert client._servers["files"].url == "https://files.example.test/mcp"
    assert client._servers["files"].token == "example-original-token"
    assert client._servers["files"].trust_annotations is False
    assert client._allowed == frozenset({"files.read"})
    assert client.config.max_result_chars == 2000
    assert client.config.policy.pre_approved == []
    assert client.config.policy.approve is _deny
