"""EMQX broker diagnostics over MCP stdio."""

import argparse
from importlib.metadata import version
from pathlib import Path

from dotenv import load_dotenv

from .config import load_config
from .server import EMQXMCPServer


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--version", action="version", version=version("emqx-mcp-server")
    )
    parser.add_argument(
        "--env-file", type=Path, help="Explicit path to a trusted .env file"
    )
    parser.add_argument(
        "--allow-insecure-http", action="store_true", help="Permit non-loopback HTTP"
    )
    parser.add_argument(
        "--allow-sampling", action="store_true", help="Expose SSE message sampling"
    )
    parser.add_argument(
        "--allow-writes", action="store_true", help="Expose MQTT publishing"
    )
    parser.add_argument(
        "--allow-destructive",
        action="store_true",
        help="Expose disconnect and permit retained writes when publishing is enabled",
    )
    parser.add_argument(
        "--topic-prefix",
        help="Restrict publishing and sampling to a literal prefix ending in /",
    )
    args = parser.parse_args()
    if args.env_file:
        if not args.env_file.is_file():
            parser.error("--env-file must point to a readable file")
        load_dotenv(args.env_file, interpolate=False)
    if args.topic_prefix is not None and (
        not args.topic_prefix.endswith("/")
        or any(c in args.topic_prefix for c in "+#\0")
    ):
        parser.error("--topic-prefix must be a literal MQTT prefix ending in /")
    server = EMQXMCPServer(
        config=load_config(allow_insecure_http=args.allow_insecure_http),
        allow_sampling=args.allow_sampling,
        allow_writes=args.allow_writes,
        allow_destructive=args.allow_destructive,
        topic_prefix=args.topic_prefix,
    )
    server.run()
