# Operating the EMQX MCP server

Run one stdio process per trusted user, deployment and API key. The server has no network listener. Anyone with access to the process can invoke every registered tool. MCP annotations and assistant confirmation prompts are advisory. Enforce access on the broker with the narrowest available deployment credential. Never expose a shared administrator key through a multi-user MCP host.

- Start with a Viewer or GET-only key. Even metadata can expose client identities, IP addresses, topic names and alarms to the model provider. Use a separate deployment for experiments if your plan only offers broad API keys.
- Use HTTPS. Plain HTTP is permitted on loopback. The explicit `--allow-insecure-http` option sends reusable Basic credentials unencrypted and is intended only for isolated development networks.
- Keep secrets out of repositories and command arguments. Prefer secret injection from the MCP host. Protect explicit environment files with owner-only permissions. Rotate the key if exposed.
- Enable payload sampling only on deployments with SSE support. Restrict sampling and publishing with `--topic-prefix`. This is a local string check on those two tools. It cannot restrict the underlying key, broker-side topic rewriting, other tools or direct API access.
- Data returned by the broker can contain instructions placed by other clients. Review tool actions in the host, especially if a process can read payloads and publish. Keep write access separate from inspection wherever possible.
- A disconnect can interrupt service. A retained message can affect future subscribers. A timeout after sending a request leaves its outcome unknown. Check broker state before repeating an action. This server never automatically retries writes.

The HTTP client rejects redirects, bounds each management response to 2 MiB and omits error bodies. It filters session and node fields and redacts configured API credential strings from tool results. It cannot recognize unrelated secrets embedded in arbitrary MQTT payloads. Treat saved tool results and client logs as sensitive.

Report suspected vulnerabilities privately to [security@emqx.io](mailto:security@emqx.io). See [EMQ's Security & Trust Center](https://www.emqx.com/en/security-and-trust-center). Exclude credentials and production payloads from reports.
