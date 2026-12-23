import json

import pytest
from mcp import Client

from emqx_mcp_server import EMQXMCPServer
from emqx_mcp_server.tools.emqx_client_tools import matches
from .conftest import URL


@pytest.mark.parametrize(
    "filter_,topic,expected",
    [
        ("a/b", "a/b", True),
        ("a/b", "a/b/", False),
        ("a/b", "a/B", False),
        ("a/#", "a", True),
        ("a/+", "a", False),
        ("a/+", "a/", True),
        ("+/+", "/b", True),
        ("#", "$SYS/a", False),
        ("+/a", "$SYS/a", False),
        ("$SYS/#", "$SYS/a", True),
        ("$share/g/#", "$SYS", False),
        ("$share/g/s/+", "s/42", True),
        ("$queue/s/#", "s", True),
        ("a/+/z", "a/b/c/z", False),
        ("a/#/z", "a/b/z", False),
    ],
)
def test_subscription_matching(filter_, topic, expected):
    assert matches(filter_, topic) is expected


@pytest.mark.parametrize(
    "name,args",
    [
        ("get_mqtt_client", {}),
        ("get_mqtt_client", {"clientid": ""}),
        ("get_mqtt_client", {"clientid": ".."}),
        ("kick_mqtt_client", {"clientid": "."}),
        ("kick_mqtt_client", {}),
        ("kick_mqtt_client", {"clientid": ""}),
        ("list_mqtt_clients", {"request": {"username": "ops"}}),
        ("list_mqtt_clients", {"limit": 101}),
        ("list_mqtt_clients", {"page": 0}),
        ("list_mqtt_clients", {"limit": True}),
        ("list_mqtt_clients", {"clean_start": "false"}),
        ("diagnose_mqtt_delivery", {"topic": "a/#", "clientid": "device"}),
        ("publish_mqtt_message", {"topic": "lab/test"}),
        ("publish_mqtt_message", {"topic": "", "payload": "data"}),
        ("publish_mqtt_message", {"topic": "lab/+", "payload": "data"}),
        ("publish_mqtt_message", {"topic": "other/a", "payload": "data"}),
        ("subscribe_mqtt_topic", {}),
        ("subscribe_mqtt_topic", {"topic": ""}),
        ("subscribe_mqtt_topic", {"topic": "#"}),
        ("subscribe_mqtt_topic", {"topic": "lab/x+"}),
        ("subscribe_mqtt_topic", {"topic": "lab/#/x"}),
        *[
            ("publish_mqtt_message", {"topic": "lab/t", "payload": "data", "qos": q})
            for q in (-1, 3, None, "1", False)
        ],
        *[
            ("subscribe_mqtt_topic", {"topic": "lab/a", "duration": d})
            for d in (-1, 0, 301, "10")
        ],
        *[
            ("subscribe_mqtt_topic", {"topic": "lab/a", "max_messages": m})
            for m in (-1, 0, 1001, "1")
        ],
    ],
)
async def test_invalid_args_never_reach_broker(operator, respx_mock, name, args):
    result = await operator.call_tool(name, args)
    assert result.is_error and not respx_mock.calls


async def test_find_sessions(client, respx_mock):
    route = respx_mock.get(URL + "/clients").respond(
        json={
            "data": [{"clientid": "c", "password": "ignore"}],
            "meta": {"hasnext": True},
        }
    )
    result = await client.call_tool(
        "list_mqtt_clients",
        {"like_clientid": "c", "conn_state": "connected", "clean_start": False},
    )
    assert result.structured_content == {
        "data": [{"clientid": "c"}],
        "meta": {"hasnext": True},
        "truncated": False,
    }
    assert dict(route.calls[0].request.url.params) == {
        "page": "1",
        "limit": "20",
        "like_clientid": "c",
        "conn_state": "connected",
        "clean_start": "false",
    }


async def test_list_subscriptions(client, respx_mock):
    route = respx_mock.get(URL + "/subscriptions").respond(
        json={"data": [{"topic": "x/+"}, {"topic": "y"}]}
    )
    result = await client.call_tool(
        "list_mqtt_subscriptions", {"page": 2, "limit": 1, "topic": "x/+"}
    )
    assert result.structured_content["data"] == [{"topic": "x/+"}]
    assert result.structured_content["truncated"]
    assert dict(route.calls[0].request.url.params) == {
        "page": "2",
        "limit": "1",
        "topic": "x/+",
    }


async def test_diagnose_shared_and_drops(client, respx_mock):
    respx_mock.get(URL + "/clients/c").respond(
        json={
            "clientid": "c",
            "connected": True,
            "mqueue_len": 7,
            "mqueue_dropped": 2,
            "inflight_cnt": 1,
            "inflight_max": 1,
        }
    )
    respx_mock.get(URL + "/clients/c/subscriptions").respond(
        json=[{"topic": "$share/g/line/#", "qos": 0, "nl": 1}, {"topic": "line2/+"}]
    )
    alarms = respx_mock.get(URL + "/alarms").respond(
        json={"data": [{"name": "busy", "details": {"secret": "private"}}]}
    )
    result = await client.call_tool(
        "diagnose_mqtt_delivery", {"clientid": "c", "topic": "line/1"}
    )
    data = result.structured_content
    assert data["matching_count"] == 1 and data["subscriptions_checked"] == 2
    assert data["matching_subscriptions"][0]["qos"] == 0
    assert data["active_alarms"]["data"] == [{"name": "busy"}]
    assert alarms.calls[0].request.url.params["activated"] == "true"
    for word in ("Shared", "queued", "Cumulative", "Inflight", "QoS 0", "No Local"):
        assert word in str(data["findings"])
    assert data["observed_at"] and not data["unavailable"]


async def test_offline_and_cloud_response_shape(client, respx_mock):
    respx_mock.get(URL + "/clients/a").respond(
        json={"data": {"clientid": "a", "connected": False}}
    )
    respx_mock.get(URL + "/clients/a/subscriptions").respond(json={"data": []})
    respx_mock.get(URL + "/alarms").respond(403)
    result = await client.call_tool(
        "diagnose_mqtt_delivery", {"clientid": "a", "topic": "line/1"}
    )
    data = result.structured_content
    assert "offline" in str(data["findings"])
    assert "No matching" in str(data["findings"])
    assert "403" in data["unavailable"]["active_alarms"]


@pytest.mark.parametrize("subscriptions", [None, {"data": [{}]}])
async def test_unavailable_evidence_is_not_negative_evidence(
    client, respx_mock, subscriptions
):
    respx_mock.get(URL + "/clients/a").respond(
        json={"clientid": "a", "connected": True}
    )
    respx_mock.get(URL + "/clients/a/subscriptions").respond(
        404 if subscriptions is None else 200, json=subscriptions
    )
    respx_mock.get(URL + "/alarms").respond(403)
    result = await client.call_tool(
        "diagnose_mqtt_delivery", {"clientid": "a", "topic": "x"}
    )
    data = result.structured_content
    assert set(data["unavailable"]) == {"subscriptions", "active_alarms"}
    assert "matching_count" not in data and "No matching" not in str(data["findings"])


@pytest.mark.parametrize("nodes,alarms", [(200, 403), (404, 200), (403, 403)])
async def test_partial_cluster_snapshot(client, respx_mock, nodes, alarms):
    respx_mock.get(URL + "/nodes").respond(
        nodes, json=[{"node": "a", "sys_path": "private"}]
    )
    respx_mock.get(URL + "/alarms").respond(alarms, json={"data": []})
    result = await client.call_tool("get_mqtt_broker_health")
    assert result.is_error == (nodes == alarms == 403)
    if not result.is_error:
        assert len(result.structured_content["unavailable"]) == 1
        assert "private" not in str(result)


async def test_opt_in_publish(operator, respx_mock):
    route = respx_mock.post(URL + "/publish").respond(json={"id": "abc"})
    args = {"topic": "lab/a", "payload": "", "retain": True, "qos": 2}
    result = await operator.call_tool("publish_mqtt_message", args)
    assert result.structured_content == {"id": "abc"}
    assert json.loads(route.calls[0].request.content) == args


async def test_retained_publish_requires_both_flags(test_config, respx_mock):
    async with Client(EMQXMCPServer(test_config, allow_writes=True).mcp) as client:
        args = {"topic": "lab/a", "payload": "x"}
        result = await client.call_tool(
            "publish_mqtt_message", {**args, "retain": True}
        )
        assert result.is_error and "allow-destructive" in str(result)
        assert not respx_mock.calls
        route = respx_mock.post(URL + "/publish").respond(202, json={"reason_code": 16})
        result = await client.call_tool("publish_mqtt_message", args)
        assert result.structured_content["status"] == "no_matching_subscribers"
        assert json.loads(route.calls[0].request.content) == {
            **args,
            "qos": 0,
            "retain": False,
        }


async def test_disconnect(operator, respx_mock):
    respx_mock.delete(URL + "/clients/test").respond(204)
    result = await operator.call_tool("kick_mqtt_client", {"clientid": "test"})
    assert result.structured_content == {
        "status": "disconnect_requested",
        "clientid": "test",
    }


async def test_sample(operator, respx_mock):
    respx_mock.get(URL + "/sse/subscribe").respond(
        headers={"content-type": "text/event-stream"},
        text='data: {"message":"test-secret"}\n\n',
    )
    result = await operator.call_tool("subscribe_mqtt_topic", {"topic": "lab/#"})
    assert result.structured_content["messages"] == [{"message": "[redacted]"}]
