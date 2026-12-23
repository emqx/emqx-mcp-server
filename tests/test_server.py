"""Use the MCP SDK's in-process and subprocess clients, including the wire error flag."""

import json
import sys
from pathlib import Path

import httpx
import pytest
from mcp import Client, StdioServerParameters

from emqx_mcp_server import EMQXMCPServer
from .conftest import URL

READ = {
    "list_mqtt_clients",
    "get_mqtt_client",
    "get_mqtt_broker_health",
    "list_mqtt_subscriptions",
    "diagnose_mqtt_delivery",
}


@pytest.mark.parametrize(
    "flag,extra",
    [
        (None, None),
        ("--allow-sampling", "subscribe_mqtt_topic"),
        ("--allow-writes", "publish_mqtt_message"),
        ("--allow-destructive", "kick_mqtt_client"),
    ],
)
async def test_stdio_discovery_without_credentials(flag, extra):
    executable = str(Path(sys.executable).with_name("emqx-mcp-server"))
    transport = StdioServerParameters(
        command=executable, args=[flag] if flag else [], env={}
    )
    async with Client(transport) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools) == READ | ({extra} if extra else set())
        assert tools["diagnose_mqtt_delivery"].input_schema["required"] == [
            "clientid",
            "topic",
        ]
        for name, tool in tools.items():
            assert tool.input_schema["additionalProperties"] is False
            assert "request" not in tool.input_schema["properties"]
            assert tool.annotations.read_only_hint == (
                name in READ or name == "subscribe_mqtt_topic"
            )
            assert tool.annotations.destructive_hint != tool.annotations.read_only_hint
        result = await client.call_tool("get_mqtt_client", {"clientid": "a"})
        assert result.is_error and "EMQX_API_URL" in result.content[0].text


@pytest.mark.parametrize(
    "name", ["subscribe_mqtt_topic", "publish_mqtt_message", "kick_mqtt_client"]
)
async def test_unregistered_direct_call_fails(client, respx_mock, name):
    result = await client.call_tool(
        name, {"clientid": "a", "topic": "a", "payload": "hi"}
    )
    assert result.is_error and "unavailable" in result.content[0].text
    assert not respx_mock.calls


async def test_lifespan_and_redaction(test_config, respx_mock):
    server = EMQXMCPServer(test_config)
    respx_mock.get(URL + "/clients/a").respond(
        json={
            "clientid": "a",
            "connected": True,
            "username": "test-secret/test-key",
            "auth_payload": "private",
            "password": "private",
        }
    )
    async with Client(server.mcp) as session:
        result = await session.call_tool("get_mqtt_client", {"clientid": "a"})
        assert result.structured_content == json.loads(result.content[0].text)
        assert result.structured_content == {
            "clientid": "a",
            "connected": True,
            "username": "[redacted]/[redacted]",
        }
        connection = server.broker.api._client
        assert not connection.is_closed
    assert connection.is_closed


async def test_missing_permission_is_mcp_error(client, respx_mock, caplog):
    respx_mock.get(URL + "/clients/a").mock(
        return_value=httpx.Response(403, text="proxy leaked test-secret")
    )
    result = await client.call_tool("get_mqtt_client", {"clientid": "a"})
    assert result.is_error
    assert "403" in result.content[0].text
    assert "test-secret" not in str(result) + caplog.text
