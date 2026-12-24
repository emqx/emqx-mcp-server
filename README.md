[![MseeP.ai Security Assessment Badge](https://mseep.net/pr/benniu-emqx-mcp-server-badge.png)](https://mseep.ai/app/benniu-emqx-mcp-server)

# EMQX MCP Server

<!-- mcp-name: io.github.emqx/emqx-mcp-server -->

[![PyPI version](https://img.shields.io/pypi/v/emqx-mcp-server?label=PyPI)](https://pypi.org/project/emqx-mcp-server/)
[![CI status on main](https://img.shields.io/github/actions/workflow/status/emqx/emqx-mcp-server/ci.yml?branch=main&label=CI)](https://github.com/emqx/emqx-mcp-server/actions/workflows/ci.yml?query=branch%3Amain)
[![Supported Python versions](https://img.shields.io/pypi/pyversions/emqx-mcp-server?label=Python)](https://github.com/emqx/emqx-mcp-server/blob/main/pyproject.toml)
[![Apache 2.0 license](https://img.shields.io/github/license/emqx/emqx-mcp-server?label=License)](https://github.com/emqx/emqx-mcp-server/blob/main/LICENSE)

[MCP Registry](https://registry.modelcontextprotocol.io/?q=io.github.emqx%2Femqx-mcp-server) · [MCP.so](https://mcp.so/servers/emqx-mcp-server) · [GitHub](https://github.com/emqx/emqx-mcp-server)

Diagnose MQTT delivery problems, inspect clients and check EMQX broker health over MCP.
This local stdio server connects an MCP client to the management API of one self-hosted EMQX broker or compatible EMQX Cloud deployment. The five default tools read metadata. They never publish, disconnect clients or sample payloads.

> Why is client `line-3-panel` missing messages on `factory/3/temp`? Check its session, matching subscriptions, QoS, queues and alarms. Tell me which evidence is missing.

## Connect an MCP client

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). The `uvx` command runs the server from PyPI. You can check the installation without broker credentials.

```sh
uvx emqx-mcp-server==0.2.0 --version
```

Obtain your deployment's management API URL, key and secret. For self-hosted EMQX, create a [Viewer API key](https://docs.emqx.com/en/emqx/latest/guides/api.html). For [EMQX Cloud](https://docs.emqx.com/en/cloud/latest/api/api_deployment.html), use the deployment API endpoint and a GET-only key where available.

Add this entry to your client's MCP configuration. **Replace the example URL with your own deployment's API URL before adding credentials.** Include the API path exactly once. Use your client's secret store or environment injection when available. Keep credentials out of shared configuration, prompts and directory forms.

```json
{
  "mcpServers": {
    "emqx": {
      "command": "uvx",
      "args": ["emqx-mcp-server==0.2.0"],
      "env": {
        "EMQX_API_URL": "https://<your-emqx-host>/api/v5",
        "EMQX_API_KEY": "<your-api-key>",
        "EMQX_API_SECRET": "<your-api-secret>"
      }
    }
  }
}
```

Restart the MCP client. Ask it to run `get_mqtt_broker_health`. Tool discovery works with no credentials or network connection to EMQX. The first call checks configuration. A plain terminal launch waits for MCP messages on stdin.

### Run from a checkout

Requires Python 3.10+ and uv. Save a private copy of `.env.example` as `.env` and fill in the values. The default local URL is `http://127.0.0.1:18083/api/v5`. For remote deployments use HTTPS. Include the API path exactly once. Environment values take precedence over an explicitly supplied file.

```sh
uv sync --locked
uv run --locked emqx-mcp-server --help
```

Use the following server entry in place of the PyPI entry, substituting absolute paths.

```json
{
  "mcpServers": {
    "emqx": {
      "command": "uv",
      "args": ["--directory", "/path/to/emqx-mcp-server", "run", "--locked", "emqx-mcp-server", "--env-file", "/path/to/emqx-mcp-server/.env"]
    }
  }
}
```

### Docker

The [published image](https://github.com/emqx/emqx-mcp-server/pkgs/container/emqx-mcp-server) supports Linux on amd64 and arm64. Set the three environment variables above in your MCP host. Use `docker` as the command and pass the arguments below. Keep `-i` without `-t` for stdio.

```sh
docker run --rm -i \
  -e EMQX_API_URL -e EMQX_API_KEY -e EMQX_API_SECRET \
  ghcr.io/emqx/emqx-mcp-server:0.2.0
```

The broker URL must be reachable from the container. Inside Docker, `127.0.0.1` points to the container itself.

## Tools

| Available by default | What to ask |
| --- | --- |
| `diagnose_mqtt_delivery` | Why is a subscriber missing messages? Supply `clientid` and a concrete published `topic`. |
| `get_mqtt_broker_health` | Which nodes are running? How many live connections do they report? Show the first 20 active alarms. |
| `list_mqtt_clients` | Find sessions by client ID, username, IP, node, connection state or protocol. Use `like_clientid` and `like_username` for partial matches. |
| `get_mqtt_client` | Show one session's connection times, inflight window, queue and drop counters. |
| `list_mqtt_subscriptions` | Find subscriptions by client ID, QoS or exact subscription filter, including wildcards. |

Both list tools take `page` (starts at 1) and `limit` (default 20, maximum 100). Check the returned pagination metadata. A deployment may expose only a subset of the API. Health and diagnosis report unavailable sources separately.

For example, call `diagnose_mqtt_delivery` with `{"clientid":"line-3-panel","topic":"factory/3/temp"}`. The server compares the topic against the client's current filters, including `+`, `#`, shared subscriptions and system topics. A match on `$share/panels/factory/+/temp` means a different group member could have received a given message. The result includes a UTC observation time, up to 20 matching filters and the number checked. Counters cover the session across topics. A snapshot cannot establish what happened to a specific earlier message.

### Optional tools

Append flags after the executable or pinned package argument. Each flag grants the calling MCP host access to that capability for the lifetime of the process.

| Startup flag | Capability |
| --- | --- |
| `--allow-sampling` | `subscribe_mqtt_topic` collects live messages via the optional `/sse/subscribe` gateway. Defaults to 10 seconds or 10 messages. The hard limits are 300 seconds, 1,000 messages and 256 KiB of stream data. |
| `--allow-writes` | `publish_mqtt_message` sends a string payload once, with QoS 0, 1 or 2. A successful response does not establish subscriber receipt. |
| `--allow-destructive` | `kick_mqtt_client` requests disconnection. Combined with `--allow-writes`, also permits retained publishes, including clearing a retained message. |
| `--topic-prefix lab/` | Restricts enabled sampling and publishing to a literal prefix ending in `/`. Inspection and disconnect tools remain deployment-wide. |

In a lab with an SSE gateway, run `uvx emqx-mcp-server==0.2.0 --allow-sampling --topic-prefix lab/`. Treat sampled messages as untrusted input. See [security and deployment limits](https://github.com/emqx/emqx-mcp-server/blob/main/SECURITY.md).

## Upgrading from 0.1.0

- Supply flat, typed arguments. Change `{"request":{"clientid":"panel"}}` to `{"clientid":"panel"}`. Unknown fields fail validation. Use `ip_address` for exact IP filtering. Failures set MCP's `isError` flag.
- Publishing, sampling and disconnecting now require explicit flags. Retained publishing requires both write flags.
- Supply `--env-file` for dotenv files. The server no longer searches the working directory for credentials. Remote plain HTTP requires explicit opt-in.
- Replace legacy personal Docker and Smithery install commands with the checkout or versioned install above.

## Development

```sh
uv sync --locked --extra dev
uv run --locked --extra dev python -m pytest
EMQX_TEST_DOCKER=1 uv run --locked --extra dev python -m pytest tests/test_live.py
```

The optional integration suite starts a temporary EMQX 6.3.3 container with loopback-only ports. It connects a real MQTT subscriber and invokes all five default tools through the installed stdio command with a generated Viewer key. A separate generated administrator key tests opt-in publishing and disconnection on that broker. Cloud variations and SSE use simulated HTTP responses.

See the [release guide](https://github.com/emqx/emqx-mcp-server/blob/main/RELEASING.md) for the release process and directory setup. Licensed under [Apache 2.0](https://github.com/emqx/emqx-mcp-server/blob/main/LICENSE).
