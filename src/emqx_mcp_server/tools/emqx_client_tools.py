"""EMQX session, subscription and cluster inspection."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import Field

from ..emqx_client import EMQXError
from . import Broker, Page, QoS, Text, ToolInput, Topic

# Exclude arbitrary connection properties, authentication data and node filesystem paths.
CLIENT_FIELDS = (
    "clientid",
    "username",
    "node",
    "ip_address",
    "connected",
    "conn_state",
    "created_at",
    "connected_at",
    "disconnected_at",
    "subscriptions_cnt",
    "proto_ver",
    "mqueue_len",
    "mqueue_dropped",
    "inflight_cnt",
    "send_msg.dropped",
)
SESSION_FIELDS = CLIENT_FIELDS + (
    "proto_name",
    "port",
    "keepalive",
    "clean_start",
    "expiry_interval",
    "durable",
    "is_expired",
    "subscriptions_max",
    "mqueue_max",
    "inflight_max",
    "recv_msg",
    "send_msg",
    "recv_oct",
    "send_oct",
    "recv_msg.dropped",
    "send_msg.dropped.expired",
    "send_msg.dropped.queue_full",
    "send_msg.dropped.too_large",
    "mountpoint",
)
SUB_FIELDS = (
    "clientid",
    "node",
    "topic",
    "qos",
    "nl",
    "rap",
    "rh",
    "durable",
    "share",
    "share_group",
)
NODE_FIELDS = (
    "node",
    "node_status",
    "role",
    "version",
    "uptime",
    "connections",
    "live_connections",
    "load1",
    "memory_used",
    "memory_total",
    "process_used",
    "process_available",
)
ALARM_FIELDS = ("node", "name", "message", "activate_at", "duration")


def select(row: dict, fields: tuple[str, ...]) -> dict:
    return {key: row[key] for key in fields if key in row}


def page_result(result: dict, fields: tuple[str, ...], limit: int) -> dict:
    rows = result["data"]
    return {
        "data": [select(r, fields) for r in rows[:limit]],
        "meta": result.get("meta", {}),
        "truncated": len(rows) > limit,
    }


class ListClients(Page):
    """Find MQTT sessions by exact filters or partial client ID/username. Inspect meta.hasnext before requesting more pages."""

    clientid: Text | None = None
    username: Text | None = None
    like_clientid: Text | None = None
    like_username: Text | None = None
    node: Text | None = None
    ip_address: Text | None = None
    conn_state: Literal["connected", "idle", "disconnected"] | None = None
    clean_start: bool | None = None
    proto_ver: Literal[3, 4, 5] | None = None

    async def run(self, broker: Broker) -> dict:
        data = await broker.api.page("/clients", self.model_dump(exclude_none=True))
        return page_result(data, CLIENT_FIELDS, self.limit)


class ListSubscriptions(Page):
    """List subscriptions by exact MQTT filter, client ID or QoS. For wildcard matching against a published topic use diagnose_mqtt_delivery."""

    clientid: Text | None = None
    topic: Text | None = Field(
        default=None,
        description="Exact subscription filter, e.g. factory/+/temperature.",
    )
    qos: QoS | None = None

    async def run(self, broker: Broker) -> dict:
        data = await broker.api.page(
            "/subscriptions", self.model_dump(exclude_none=True)
        )
        return page_result(data, SUB_FIELDS, self.limit)


class GetClient(ToolInput):
    """Inspect one MQTT session including connection times, queue, inflight and drop counters."""

    clientid: Text

    async def run(self, broker: Broker) -> dict:
        return select(await broker.api.get_client_info(self.clientid), SESSION_FIELDS)


class Disconnect(ToolInput):
    """Disconnect a client by exact ID. This can interrupt service. The client may reconnect immediately."""

    clientid: Text

    async def run(self, broker: Broker) -> dict:
        return await broker.api.kick_client(self.clientid)


async def alarm_snapshot(broker: Broker) -> dict:
    return page_result(await broker.api.alarms(), ALARM_FIELDS, 20)


class BrokerHealth(ToolInput):
    """Check cluster node status, connection counts and the first 20 active alarms. Missing endpoints are reported separately."""

    async def run(self, broker: Broker) -> dict:
        result = {"observed_at": datetime.now(timezone.utc).isoformat()}
        unavailable = {}
        try:
            result["nodes"] = [select(n, NODE_FIELDS) for n in await broker.api.nodes()]
        except EMQXError as exc:
            unavailable["nodes"] = str(exc)
        try:
            result["active_alarms"] = await alarm_snapshot(broker)
        except EMQXError as exc:
            unavailable["active_alarms"] = str(exc)
        if len(unavailable) == 2:
            raise EMQXError(
                f"Nodes: {unavailable['nodes']} Alarms: {unavailable['active_alarms']}"
            )
        return {**result, "unavailable": unavailable}


def matches(topic_filter: str, topic: str) -> bool:
    """Match an MQTT Topic Name, accounting for EMQX shared subscriptions and system topics."""
    if topic_filter.startswith("$share/"):
        _, _, topic_filter = topic_filter[7:].partition("/")
    elif topic_filter.startswith("$queue/"):
        topic_filter = topic_filter[7:]
    parts = topic_filter.split("/")
    levels = topic.split("/")
    if topic.startswith("$") and parts[0] in ("+", "#"):
        return False
    for i, part in enumerate(parts):
        if part == "#":
            return i == len(parts) - 1
        if i >= len(levels) or part not in ("+", levels[i]):
            return False
    return len(parts) == len(levels)


class DiagnoseDelivery(ToolInput):
    """Investigate a subscriber missing messages on one concrete topic. Returns session evidence, matching filters, QoS, active alarms and next checks. This snapshot cannot prove individual message delivery."""

    clientid: Text = Field(description="Subscriber's exact MQTT client ID.")
    topic: Topic = Field(description="Published topic name, without wildcards.")

    async def run(self, broker: Broker) -> dict:
        observed = datetime.now(timezone.utc).isoformat()
        session = select(
            await broker.api.get_client_info(self.clientid), SESSION_FIELDS
        )
        findings = []
        unavailable = {}
        result = {
            "observed_at": observed,
            "topic": self.topic,
            "session": session,
            "findings": findings,
            "unavailable": unavailable,
        }
        if (
            session.get("connected") is False
            or session.get("conn_state") == "disconnected"
        ):
            findings.append(
                "Session offline. Check reconnects, session expiry and offline queue settings."
            )
        if session.get("is_expired"):
            findings.append(
                "Session expired. Check whether the client resubscribed after reconnecting."
            )
        if session.get("mqueue_len"):
            findings.append(
                "Messages queued. Compare queue length and inflight usage over time."
            )
        if (
            session.get("inflight_max")
            and session.get("inflight_cnt") == session["inflight_max"]
        ):
            findings.append("Inflight window full. Check subscriber acknowledgements.")
        if any(session.get(k) for k in SESSION_FIELDS if "dropped" in k):
            findings.append(
                "Cumulative drops recorded. Compare counters over the incident window. They cover all topics."
            )
        try:
            subs = await broker.api.subscriptions(self.clientid)
            if any(not isinstance(s.get("topic"), str) for s in subs):
                raise EMQXError("Subscription filters unavailable in broker response.")
            matching = [s for s in subs if matches(s["topic"], self.topic)]
            result["subscriptions_checked"] = len(subs)
            result["matching_count"] = len(matching)
            result["matching_subscriptions"] = [
                select(s, SUB_FIELDS) for s in matching[:20]
            ]
            if session.get("subscriptions_cnt", len(subs)) != len(subs):
                findings.append(
                    "Subscription counts differ. The snapshot may be incomplete or changing."
                )
            elif not matching:
                findings.append(
                    "No matching filter in this snapshot. Verify the topic, mountpoint and SUBACK."
                )
            if any(
                s["topic"].startswith(("$share/", "$queue/"))
                or s.get("share")
                or s.get("share_group")
                for s in matching
            ):
                findings.append(
                    "Shared subscription. Another group member may receive a given message."
                )
            if any(s.get("nl") for s in matching):
                findings.append(
                    "No Local is enabled on a match. Check whether this client is also the publisher."
                )
            if matching and all(s.get("qos") == 0 for s in matching):
                findings.append("All matches use QoS 0. Delivery is at most once.")
        except EMQXError as exc:
            unavailable["subscriptions"] = str(exc)
        try:
            result["active_alarms"] = await alarm_snapshot(broker)
        except EMQXError as exc:
            unavailable["active_alarms"] = str(exc)
        if not findings:
            findings.append(
                "No cause established. Check publisher activity, publish permissions and subscriber logs."
            )
        return result
