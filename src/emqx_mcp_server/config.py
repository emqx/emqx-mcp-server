"""Operator configuration. Tool arguments can never change the broker or its credentials."""

import ipaddress
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class EMQXConfig:
    api_url: str
    api_key: str = field(repr=False)
    api_secret: str = field(repr=False)
    allow_insecure_http: bool = False

    def validate(self) -> None:
        missing = [
            name
            for name, value in (
                ("EMQX_API_URL", self.api_url),
                ("EMQX_API_KEY", self.api_key),
                ("EMQX_API_SECRET", self.api_secret),
            )
            if not value.strip()
        ]
        if missing:
            raise ValueError(
                f"Missing required environment variables: {', '.join(missing)}."
            )
        try:
            url = urlsplit(self.api_url)
            host = url.hostname
            port = url.port
        except ValueError:
            raise ValueError("Invalid EMQX_API_URL hostname or port.") from None
        if (
            url.scheme not in ("https", "http")
            or not host
            or port == 0
            or url.username is not None
            or url.query
            or url.fragment
            or "\\" in self.api_url
            or any(c.isspace() for c in self.api_url)
        ):
            raise ValueError(
                "Use an HTTP(S) EMQX_API_URL without credentials, query or fragment."
            )
        if url.scheme == "http" and not self.allow_insecure_http:
            try:
                local = ipaddress.ip_address(host).is_loopback
            except ValueError:
                local = host == "localhost"
            if not local:
                raise ValueError(
                    "Use HTTPS for remote brokers or explicitly enable --allow-insecure-http."
                )


def load_config(*, allow_insecure_http: bool = False) -> EMQXConfig:
    return EMQXConfig(
        api_url=os.getenv("EMQX_API_URL", "").rstrip("/"),
        api_key=os.getenv("EMQX_API_KEY", ""),
        api_secret=os.getenv("EMQX_API_SECRET", ""),
        allow_insecure_http=allow_insecure_http,
    )
