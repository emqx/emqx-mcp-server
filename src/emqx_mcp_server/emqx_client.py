"""Small, bounded client for the EMQX deployment API."""

import json
from urllib.parse import quote

import anyio
import httpx

from .config import EMQXConfig

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_SAMPLE_BYTES = 256 * 1024
TIMEOUT = 15


class EMQXError(Exception):
    """An error safe to show to the MCP client."""


def check_response(response: httpx.Response) -> None:
    if response.is_success:
        return
    # Error bodies and proxy pages can contain credentials or attacker-controlled text.
    hint = {
        400: "Check the arguments and API version.",
        401: "Check the deployment API key and secret.",
        403: "The API key lacks permission for this operation.",
        404: "Resource or endpoint unavailable. Check the identifier and API base path.",
        429: "API rate limit reached. Try again later.",
    }.get(
        response.status_code,
        "Check deployment availability and the configured API URL.",
    )
    raise EMQXError(f"EMQX HTTP {response.status_code}. {hint}")


def client_path(clientid: str) -> str:
    if not clientid or clientid in (".", "..") or "\0" in clientid:
        raise EMQXError("Invalid client ID for a URL path segment.")
    return "/clients/" + quote(clientid, safe="")


class EMQXClient:
    def __init__(self, config: EMQXConfig):
        self.config = config
        self._client: httpx.AsyncClient | None = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                auth=(self.config.api_key, self.config.api_secret),
                timeout=TIMEOUT,
                follow_redirects=False,
                headers={"Accept-Encoding": "identity"},
            )
        return self._client

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        body: dict | None = None,
    ) -> dict | list:
        url = self.config.api_url.rstrip("/") + path
        unknown = (
            ""
            if method == "GET"
            else " Outcome unknown. Check broker state before repeating."
        )
        try:
            with anyio.fail_after(TIMEOUT):
                async with self._http().stream(
                    method, url, json=body, params=params
                ) as response:
                    check_response(response)
                    if response.status_code == 204:
                        return {}
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(data) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise EMQXError(
                                "EMQX response too large. Narrow the query." + unknown
                            )
                        data.extend(chunk)
                    result = json.loads(data)
                    if not isinstance(result, (dict, list)):
                        raise ValueError
                    if path == "/publish" and response.status_code == 202:
                        return {"status": "no_matching_subscribers", "http_status": 202}
                    return result
        except (TimeoutError, httpx.TimeoutException):
            raise EMQXError("EMQX request timed out." + unknown) from None
        except httpx.HTTPError:
            raise EMQXError(
                "EMQX connection failed. Check network and TLS settings." + unknown
            ) from None
        except (ValueError, RecursionError):
            raise EMQXError(
                "Invalid JSON response. Check EMQX_API_URL." + unknown
            ) from None

    async def _object(self, method: str, path: str, **kwargs) -> dict:
        data = await self._request(method, path, **kwargs)
        if not isinstance(data, dict):
            raise EMQXError("Expected an object from the EMQX API.")
        return data

    async def _rows(self, path: str) -> list[dict]:
        data = await self._request("GET", path)
        if isinstance(data, dict):
            data = data.get("data")
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise EMQXError("Expected a list from the EMQX API.")
        return data

    async def page(self, path: str, params: dict) -> dict:
        result = await self._object("GET", path, params=params)
        if not isinstance(result.get("data"), list) or not all(
            isinstance(row, dict) for row in result["data"]
        ):
            raise EMQXError("Expected a paginated EMQX response.")
        return result

    async def get_client_info(self, clientid: str) -> dict:
        data = await self._object("GET", client_path(clientid))
        if isinstance(data.get("data"), dict):
            data = data["data"]
        if data.get("clientid") != clientid:
            raise EMQXError(
                "The broker returned an unexpected client. Check the ID and API URL."
            )
        return data

    async def subscriptions(self, clientid: str) -> list[dict]:
        return await self._rows(client_path(clientid) + "/subscriptions")

    async def nodes(self) -> list[dict]:
        return await self._rows("/nodes")

    async def alarms(self) -> dict:
        return await self.page("/alarms", {"activated": True, "page": 1, "limit": 20})

    async def kick_client(self, clientid: str) -> dict:
        await self._request("DELETE", client_path(clientid))
        return {"clientid": clientid, "status": "disconnect_requested"}

    async def publish_message(
        self, topic: str, payload: str, qos: int, retain: bool
    ) -> dict:
        body = {"topic": topic, "payload": payload, "qos": qos, "retain": retain}
        return await self._object("POST", "/publish", body=body)

    async def subscribe_topic(
        self, topic: str, duration: int, max_messages: int
    ) -> dict:
        """Bound total elapsed time, including connection setup, heartbeats and idle periods."""
        url = self.config.api_url.rstrip("/") + "/sse/subscribe"
        messages = []
        connected = False
        reason = "stream_closed"
        try:
            with anyio.move_on_after(duration) as scope:
                async with self._http().stream(
                    "GET",
                    url,
                    params={"topic": topic},
                    headers={
                        "Accept": "text/event-stream",
                        "Cache-Control": "no-cache",
                    },
                    timeout=httpx.Timeout(TIMEOUT, read=None),
                ) as response:
                    check_response(response)
                    if (
                        not response.headers.get("content-type", "")
                        .lower()
                        .startswith("text/event-stream")
                    ):
                        raise EMQXError(
                            "Expected an SSE stream. Check deployment support for /sse/subscribe."
                        )
                    connected = True
                    reason = await _collect_events(response, messages, max_messages)
            if scope.cancel_called:
                if not connected:
                    raise EMQXError("Timed out opening the SSE stream.")
                reason = "deadline"
        except httpx.HTTPError:
            raise EMQXError(
                "SSE connection failed. Check TLS and deployment support."
            ) from None
        return {
            "topic": topic,
            "messages": messages,
            "message_count": len(messages),
            "stop_reason": reason,
        }


async def _collect_events(response: httpx.Response, messages: list, limit: int) -> str:
    remaining = MAX_SAMPLE_BYTES
    pending = bytearray()
    event = []
    async for chunk in response.aiter_bytes():
        pending.extend(chunk[:remaining])
        remaining -= len(chunk)
        lines = pending.split(b"\n")
        pending = lines.pop()
        for line in lines:
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                event.append(line[5:].lstrip(b" ").decode(errors="replace"))
            elif not line and event:
                data = "\n".join(event)
                event.clear()
                if not data:
                    continue
                try:
                    messages.append(json.loads(data))
                except (ValueError, RecursionError):
                    messages.append({"raw": data})
                if len(messages) == limit:
                    return "message_limit"
        if remaining <= 0:
            return "byte_limit"
    return "stream_closed"
