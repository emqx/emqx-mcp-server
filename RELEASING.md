# Releasing EMQX MCP Server

## First PyPI release

[0.2.0](https://pypi.org/project/emqx-mcp-server/0.2.0/) was published from a local build on 23 December 2026 under [EMQ's PyPI organization](https://pypi.org/org/emq/). Commit `5a8e4d94` records the source snapshot and the verified SHA-256 digests of the wheel and source archive. The [MCP.so configuration](https://mcp.so/servers/emqx-mcp-server?tab=config) uses `uvx` with that version pinned.

The local upload did not publish a GitHub Release, container image or official MCP Registry entry. To publish those, create and publish a GitHub Release for `v0.2.0` from a commit containing the updated [release workflow](.github/workflows/release.yml). It checks the original PyPI digests and compares the unpacked wheel with the CI build before proceeding to GHCR and the registry. Never re-upload 0.2.0. If the wheel contents change, release a new version.

## Automated publishing

The trigger is a **published, non-prerelease GitHub Release** in `emqx/emqx-mcp-server`. A push, tag alone, draft release, prerelease, pull request or manual CI run does not publish packages.

### One-time setup

1. In [GitHub environments](https://github.com/emqx/emqx-mcp-server/settings/environments), configure `pypi` and `mcp-registry`. Restrict both to release tags matching `v*`. Protect tag creation with a repository ruleset and limit it to release maintainers. Configure required reviewers if the organization wants a manual approval step.
2. Before the next PyPI upload, check **Manage project → Publishing** on the existing `emqx-mcp-server` project. Configure a [GitHub Trusted Publisher](https://docs.pypi.org/trusted-publishers/adding-a-publisher/) with the following values.

   | Field | Value |
   | --- | --- |
   | GitHub owner | `emqx` |
   | Repository | `emqx-mcp-server` |
   | Workflow filename | `release.yml` |
   | Environment | `pypi` |

3. Confirm the repository can publish packages to GHCR. If the image already exists, grant this repository Actions access to it. After the first publish, check [package visibility](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility) and set it to public for anonymous pulls.
4. The official MCP Registry uses [GitHub OIDC](https://modelcontextprotocol.io/registry/github-actions) for `io.github.emqx/emqx-mcp-server`. Leave the matching `mcp-name` comment in the README. The registry checks the [PyPI description for ownership](https://modelcontextprotocol.io/registry/package-types). No PyPI token, MCP personal access token or EMQX broker secret belongs in Actions.

## Prepare and test a release

For a new release, choose an unused version in `pyproject.toml`, refresh the lock and sync the directory metadata. Use a fresh checkout with an empty `dist/` or substitute an unused output path.

```sh
uv sync --extra dev
version=$(uv version --short)
uv run --locked --extra dev python scripts/prepare_release.py --sync
uv run --locked --extra dev python -m pytest
EMQX_TEST_DOCKER=1 uv run --locked --extra dev python -m pytest tests/test_live.py
uv build --no-sources --out-dir dist
uv run --locked --extra dev python scripts/prepare_release.py --tag "v$version" --wheel dist/*.whl --output dist/directory
uv run --locked --extra dev python scripts/smoke.py uvx --from "$PWD"/dist/*.whl emqx-mcp-server
docker build -t emqx-mcp-server:check .
uv run --locked --extra dev python scripts/smoke.py docker run --rm -i emqx-mcp-server:check
```

Review the README migration notes and the diff. The manifest, PyPI package, first README example, wheel metadata and tag must agree. For an optional online check, the official `mcp-publisher validate` command sends only the public manifest for validation.

Run the CI workflow manually to rehearse without publishing. CI tests the supported Python versions, starts a local broker with an ephemeral Viewer key, builds distributions, and checks discovery from both the wheel and the container. It produces `python-packages` and `directory` artifacts.

## Publish and verify

1. Publish a GitHub Release tagged `v<version>` from the reviewed commit. Include any migration notes. For new versions, the workflow reruns CI and publishes its exact wheel and source archive via the `pypi` environment.
2. Once PyPI succeeds, the registry job waits for the ownership marker on that exact PyPI version. It verifies the SHA-256 of the pinned publisher, validates `server.json`, logs in using GitHub OIDC and publishes. The container job builds Linux amd64 and arm64 images for `ghcr.io/emqx/emqx-mcp-server:<version>`.
3. Check [PyPI](https://pypi.org/project/emqx-mcp-server/), [the official MCP Registry](https://registry.modelcontextprotocol.io/?q=emqx-mcp-server) and an anonymous image pull. Repeat the smoke test with `uvx emqx-mcp-server==<version>` and the GHCR image.
4. If a downstream job fails, fix the service configuration and rerun **only failed jobs**. Check upstream state before retrying an ambiguous upload. PyPI forbids replacing a file. For code changes or a bad release, ship a new patch version and pin clients to a known good version in the meantime.

## Directory listings

- [MCP.so](https://mcp.so/servers/emqx-mcp-server?tab=config) links to the EMQX repository. After a PyPI release, edit **Server configuration** on the existing listing using `mcp-config.json`. Update **Overview** when capabilities change. Use **Fetch tools** without credentials to check discovery. The release job checks the public configuration tab and reports discrepancies. Cached copies of the main page may lag behind the edit.
- [Glama](https://glama.ai/mcp/methodology) syncs registered GitHub repositories and introspects the Docker image. Confirm the listing is linked to the organization repository and that a maintainer with repository access has verified it. Follow the [ownership instructions](https://glama.ai/blog/2025-07-08-what-is-glamajson) if individual GitHub maintainers must be named.
- [Smithery](https://www.smithery.ai/future) has changed its hosting model. The checked-in `smithery.yaml` describes local stdio startup for compatible tooling. No managed proxy or hosted endpoint is required.
- The `directory` artifact contains `listing.md`, `server.json`, a generic `mcp-config.json` and [VS Code configuration](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) with secret prompts. Use placeholders in listings. For GitHub search, consider the topics `mcp-server`, `model-context-protocol`, `mqtt`, `emqx` and `iot`.
