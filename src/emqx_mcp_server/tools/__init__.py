"""Each tool's input model supplies both its MCP schema and its runtime validation."""

from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ..emqx_client import EMQXClient

Text = Annotated[str, Field(min_length=1, max_length=65535, pattern=r"^[^\x00]+$")]
Topic = Annotated[str, Field(min_length=1, max_length=65535, pattern=r"^[^+#\x00]+$")]
QoS = Annotated[int, Field(ge=0, le=2)]


@dataclass(frozen=True)
class Broker:
    api: EMQXClient
    allow_destructive: bool = False
    topic_prefix: str | None = None


class ToolInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    async def run(self, broker: Broker) -> dict:
        raise NotImplementedError


class Page(ToolInput):
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=20, ge=1, le=100)
