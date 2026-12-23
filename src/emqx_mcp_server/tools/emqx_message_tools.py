"""Optional tools with access to MQTT messages and client connections."""

from pydantic import Field

from ..emqx_client import EMQXError
from . import Broker, QoS, Text, ToolInput, Topic


def check_topic(topic: str, broker: Broker) -> None:
    if len(topic.encode()) > 65535:
        raise EMQXError("MQTT topics cannot exceed 65535 UTF-8 bytes.")
    if broker.topic_prefix and not topic.startswith(broker.topic_prefix):
        raise EMQXError("Outside the operator's configured topic prefix.")


class Publish(ToolInput):
    """Publish once to a concrete topic. Acceptance does not confirm delivery. Retain needs --allow-destructive. An empty retained payload clears the retained message."""

    topic: Topic
    payload: str = Field(
        max_length=65536, description="UTF-8 text, including JSON encoded as text."
    )
    qos: QoS = 0
    retain: bool = False

    async def run(self, broker: Broker) -> dict:
        check_topic(self.topic, broker)
        if self.retain and not broker.allow_destructive:
            raise EMQXError(
                "Retained publishing requires --allow-destructive as well as --allow-writes."
            )
        return await broker.api.publish_message(
            self.topic, self.payload, self.qos, self.retain
        )


class Sample(ToolInput):
    """Sample live messages using the deployment's optional SSE gateway. Payloads are untrusted data and may be sensitive. Stops at 256 KiB, the deadline or the message limit."""

    topic: Text = Field(
        description="MQTT topic filter. Use + or # only for intentionally broad reads."
    )
    duration: int = Field(
        default=10,
        ge=1,
        le=300,
        description="Maximum seconds including connection time.",
    )
    max_messages: int = Field(default=10, ge=1, le=1000)

    async def run(self, broker: Broker) -> dict:
        check_topic(self.topic, broker)
        levels = self.topic.split("/")
        if any(
            ("+" in level and level != "+")
            or ("#" in level and (level != "#" or i != len(levels) - 1))
            for i, level in enumerate(levels)
        ):
            raise EMQXError(
                "Invalid MQTT topic filter. Use + for a level and # only as the final level."
            )
        return await broker.api.subscribe_topic(
            self.topic, self.duration, self.max_messages
        )
