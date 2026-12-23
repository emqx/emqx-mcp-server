"""HTTP behavior at the transport boundary, including silent and endless event streams."""

import base64

import anyio
import httpx
import pytest

from emqx_mcp_server.emqx_client import EMQXError, MAX_RESPONSE_BYTES, MAX_SAMPLE_BYTES
from .conftest import URL


async def test_basic_auth_and_path_encoding(async_client, respx_mock):
    clientid = "test/#? +%"
    route = respx_mock.get(URL + "/clients/test%2F%23%3F%20%2B%25").respond(
        json={"clientid": clientid}
    )
    assert await async_client.get_client_info(clientid) == {"clientid": clientid}
    request = route.calls[0].request
    assert (
        request.headers["authorization"]
        == "Basic " + base64.b64encode(b"test-key:test-secret").decode()
    )
    assert request.url.raw_path.endswith(b"/test%2F%23%3F%20%2B%25")


async def test_reuse_and_reopen(async_client, respx_mock):
    respx_mock.get(URL + "/nodes").respond(json=[])
    await async_client.close()
    await async_client.nodes()
    connection = async_client._client
    await async_client.nodes()
    assert connection is async_client._client
    await async_client.close()
    await async_client.close()
    assert connection.is_closed
    await async_client.nodes()
    assert async_client._client is not connection


@pytest.mark.parametrize("status", [302, 400, 401, 403, 404, 429, 500])
async def test_errors_do_not_echo_body_or_follow_redirects(
    async_client, respx_mock, status
):
    respx_mock.get(URL + "/clients/a").respond(
        status, text="test-secret", headers={"Location": "https://other.invalid"}
    )
    with pytest.raises(EMQXError, match=str(status)) as exc:
        await async_client.get_client_info("a")
    assert "test-secret" not in str(exc.value)
    assert len(respx_mock.calls) == 1


@pytest.mark.parametrize(
    "body",
    [
        b"oops",
        b"42",
        b"{}",
        b'{"clientid":"another-session"}',
        b"x" * (MAX_RESPONSE_BYTES + 1),
    ],
    ids=["text", "number", "empty", "wrong-client", "oversize"],
)
async def test_unexpected_responses(async_client, respx_mock, body):
    respx_mock.get(URL + "/clients/a").respond(content=body)
    with pytest.raises(EMQXError):
        await async_client.get_client_info("a")


@pytest.mark.parametrize(
    "failure", [httpx.ReadTimeout, httpx.ConnectError, httpx.ReadError]
)
async def test_no_retry_of_uncertain_publish(async_client, respx_mock, failure):
    route = respx_mock.post(URL + "/publish").mock(side_effect=failure("test-secret"))
    with pytest.raises(EMQXError, match="Outcome unknown") as exc:
        await async_client.publish_message("test/topic", "hello", 1, False)
    assert "test-secret" not in str(exc.value)
    assert route.call_count == 1


class EventStream(httpx.AsyncByteStream):
    def __init__(self, chunks, idle=False):
        self.chunks, self.idle, self.closed = chunks, idle, False

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk
        if self.idle:
            await anyio.sleep_forever()

    async def aclose(self):
        self.closed = True


def sse(mock, stream):
    return mock.get(URL + "/sse/subscribe").mock(
        return_value=httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream; charset=utf-8"},
            stream=stream,
        )
    )


async def test_sse_stream(async_client, respx_mock):
    stream = EventStream(
        [
            b":heartbeat\r\n\r\nevent: test\ndata:\n\nda",
            b'ta: {"a":\r\ndata: 2}\r\n\r\n',
            b"data: untrusted text\n\ndata: 3\n\n",
        ],
        idle=True,
    )
    route = sse(respx_mock, stream)
    result = await async_client.subscribe_topic("t/+/#", 3, 2)
    assert result["messages"] == [{"a": 2}, {"raw": "untrusted text"}]
    assert result["stop_reason"] == "message_limit"
    assert stream.closed
    request = route.calls[0].request
    assert request.headers["Accept"] == "text/event-stream"
    assert request.headers["Cache-Control"] == "no-cache"
    assert "Content-Type" not in request.headers
    assert request.url.params["topic"] == "t/+/#"


async def test_idle_deadline_even_without_events(async_client, respx_mock):
    stream = EventStream([], idle=True)
    sse(respx_mock, stream)
    with anyio.fail_after(2):
        result = await async_client.subscribe_topic("test", 0.2, 1)
    assert result["stop_reason"] == "deadline" and result["message_count"] == 0
    assert stream.closed


async def test_sse_bounds_unterminated_line(async_client, respx_mock):
    stream = EventStream([b"data: " + b"a" * MAX_SAMPLE_BYTES], idle=True)
    sse(respx_mock, stream)
    result = await async_client.subscribe_topic("test", 2, 10)
    assert result["stop_reason"] == "byte_limit" and not result["messages"]
    assert stream.closed


@pytest.mark.parametrize("status", [200, 401, 404])
async def test_sse_unavailable(async_client, respx_mock, status):
    respx_mock.get(URL + "/sse/subscribe").respond(status, text="test-secret")
    with pytest.raises(EMQXError) as exc:
        await async_client.subscribe_topic("test", 2, 10)
    assert "test-secret" not in str(exc.value)


async def test_sse_connection_failure(async_client, respx_mock):
    respx_mock.get(URL + "/sse/subscribe").mock(
        side_effect=httpx.ConnectError("test-secret")
    )
    with pytest.raises(EMQXError, match="SSE connection failed"):
        await async_client.subscribe_topic("test", 5, 1)
