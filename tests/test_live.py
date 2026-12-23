"""Opt-in test. Creates its own broker and credentials, never uses a configured deployment."""

import os
import secrets
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from queue import Empty, SimpleQueue

import httpx
import paho.mqtt.client as mqtt
import pytest
from mcp import Client, StdioServerParameters

pytestmark = pytest.mark.skipif(
    os.getenv("EMQX_TEST_DOCKER") != "1", reason="requires Docker"
)


def docker(*args: str) -> str:
    return subprocess.check_output(["docker", *args], text=True).strip()


@dataclass
class LiveBroker:
    mqtt_port: int
    viewer: dict[str, str] = field(repr=False)
    writer: dict[str, str] = field(repr=False)


@pytest.fixture(scope="module")
def broker(tmp_path_factory):
    key, secret = secrets.token_hex(8), secrets.token_hex(24)
    writer, password = secrets.token_hex(8), secrets.token_hex(24)
    bootstrap = tmp_path_factory.mktemp("broker") / "api-keys"
    bootstrap.write_text(f"{key}:{secret}:viewer\n{writer}:{password}:administrator\n")
    bootstrap.chmod(0o644)  # EMQX container user. pytest's parent directory is private.
    container = docker(
        "run",
        "--rm",
        "-d",
        "-p",
        "127.0.0.1::18083",
        "-p",
        "127.0.0.1::1883",
        "-v",
        f"{bootstrap}:/opt/emqx/etc/api-keys:ro",
        "-e",
        "EMQX_API_KEY__BOOTSTRAP_FILE=/opt/emqx/etc/api-keys",
        "emqx/emqx:6.3.3",
    )
    try:
        port = docker("port", container, "18083/tcp").rsplit(":", 1)[1]
        mqtt_port = int(docker("port", container, "1883/tcp").rsplit(":", 1)[1])
        url = f"http://127.0.0.1:{port}/api/v5"
        with httpx.Client(auth=(key, secret), timeout=2, trust_env=False) as http:
            for _ in range(90):
                try:
                    response = http.get(url + "/clients")
                    if response.status_code == 200:
                        break
                    if response.status_code in (401, 403):
                        pytest.fail(f"Viewer rejected with HTTP {response.status_code}")
                except httpx.HTTPError:
                    pass
                time.sleep(1)
            else:
                pytest.fail("Isolated EMQX broker did not become ready")
        yield LiveBroker(
            mqtt_port,
            {"EMQX_API_URL": url, "EMQX_API_KEY": key, "EMQX_API_SECRET": secret},
            {"EMQX_API_URL": url, "EMQX_API_KEY": writer, "EMQX_API_SECRET": password},
        )
    finally:
        docker("stop", "-t", "5", container)


@contextmanager
def subscriber(port: int, client_id: str, topic: str):
    sub = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    ready = SimpleQueue()

    def on_connect(client, userdata, flags, reason, properties):
        # The HTTP API can be ready before MQTT. Subscribe on every successful
        # CONNACK so a reconnect during startup cannot lose the subscription.
        if reason.is_failure:
            ready.put(f"Connection rejected: {reason}")
            return
        rc, _ = client.subscribe(topic, qos=1)
        if rc != mqtt.MQTT_ERR_SUCCESS:
            ready.put(f"Subscribe failed: {mqtt.error_string(rc)}")

    def on_subscribe(client, userdata, mid, reasons, properties):
        ready.put(None if reasons == [1] else f"Expected QoS 1, got {reasons}")

    sub.on_connect = on_connect
    sub.on_subscribe = on_subscribe
    sub.connect_async("127.0.0.1", port)
    sub.loop_start()
    try:
        try:
            error = ready.get(timeout=10)
        except Empty:
            pytest.fail(f"No SUBACK for {topic!r} (connected={sub.is_connected()})")
        if error:
            pytest.fail(f"{client_id}: {error}")
        yield sub
    finally:
        sub.disconnect()
        sub.loop_stop()


async def test_viewer_diagnoses_live_session_over_stdio(broker):
    with subscriber(broker.mqtt_port, "mcp-test", "factory/+/temp"):
        executable = str(Path(sys.executable).with_name("emqx-mcp-server"))
        transport = StdioServerParameters(command=executable, env=broker.viewer)
        async with Client(transport) as client:

            async def call(name, **args):
                result = await client.call_tool(name, args)
                assert not result.is_error, result.content
                return result.structured_content

            assert len((await client.list_tools()).tools) == 5
            assert (await call("list_mqtt_clients", clientid="mcp-test"))["data"][0][
                "connected"
            ]
            assert (await call("get_mqtt_client", clientid="mcp-test"))[
                "subscriptions_cnt"
            ] == 1
            assert (await call("list_mqtt_subscriptions", clientid="mcp-test"))["data"][
                0
            ]["qos"] == 1
            assert (await call("get_mqtt_broker_health"))["unavailable"] == {}
            for topic, count in (("factory/1/temp", 1), ("factory/1/speed", 0)):
                diag = await call(
                    "diagnose_mqtt_delivery", clientid="mcp-test", topic=topic
                )
                assert diag["matching_count"] == count
                assert not diag["unavailable"]


async def test_opt_in_publish_and_disconnect(broker):
    with subscriber(broker.mqtt_port, "mcp-receiver", "lab/probe") as sub:
        received = threading.Event()
        sub.on_message = lambda client, userdata, msg: (
            received.set() if msg.payload == b"hello" else None
        )
        transport = StdioServerParameters(
            command=str(Path(sys.executable).with_name("emqx-mcp-server")),
            args=["--allow-writes", "--allow-destructive", "--topic-prefix", "lab/"],
            env=broker.writer,
        )
        async with Client(transport) as client:
            result = await client.call_tool(
                "publish_mqtt_message",
                {"topic": "lab/probe", "payload": "hello", "qos": 1},
            )
            assert not result.is_error, result.content
            assert received.wait(5)
            disconnected = threading.Event()
            sub.on_disconnect = lambda *_: disconnected.set()
            result = await client.call_tool(
                "kick_mqtt_client", {"clientid": "mcp-receiver"}
            )
            assert not result.is_error, result.content
            assert disconnected.wait(5)
