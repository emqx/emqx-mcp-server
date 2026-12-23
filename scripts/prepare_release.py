"""Check the package and registry identity, then build local directory handoff files."""

import argparse
import json
import re
import sys
import zipfile
from email.parser import BytesParser
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]
NAME = "io.github.emqx/emqx-mcp-server"
REPO = "https://github.com/emqx/emqx-mcp-server"
LISTING = "https://mcp.so/servers/emqx-mcp-server"
INSTALL_PIN = re.compile(r"emqx-mcp-server==\d+\.\d+\.\d+")
IMAGE = "ghcr.io/emqx/emqx-mcp-server"
IMAGE_PIN = re.compile(rf"{re.escape(IMAGE)}:\d+\.\d+\.\d+")


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Update manifest and README from pyproject.toml",
    )
    parser.add_argument(
        "--tag", help="Require a matching stable release tag, e.g. v1.2.3"
    )
    parser.add_argument(
        "--wheel", type=Path, help="Verify built wheel identity and README marker"
    )
    parser.add_argument(
        "--output", type=Path, help="Write directory handoff files here"
    )
    args = parser.parse_args()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    package, version = project["name"], project["version"]
    check(
        package == "emqx-mcp-server" and project["urls"]["Repository"] == REPO,
        "Unexpected package or repository identity",
    )
    check(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), "Expected a stable version")
    if args.tag is not None:
        check(args.tag == f"v{version}", "Release tag must match v" + version)
    path = ROOT / "server.json"
    manifest = json.loads(path.read_text())
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    pin = f"{package}=={version}"
    image = f"{IMAGE}:{version}"
    if args.sync:
        manifest.update(version=version, description=project["description"])
        manifest["packages"][0]["version"] = version
        write_json(path, manifest)
        text = INSTALL_PIN.sub(pin, text)
        text = IMAGE_PIN.sub(image, text)
        readme.write_text(text, encoding="utf-8")

    marker = f"<!-- mcp-name: {NAME} -->"
    check(marker in text and manifest["name"] == NAME, "MCP ownership marker mismatch")
    check(manifest["repository"]["url"] == REPO, "Unexpected registry repository")
    (dist,) = manifest["packages"]
    check(
        dist["registryType"] == "pypi"
        and dist["identifier"] == package
        and dist["transport"]["type"] == "stdio"
        and dist["runtimeHint"] == "uvx",
        "Unexpected registry package",
    )
    check(
        dist["version"] == manifest["version"] == version
        and manifest["description"] == project["description"],
        "Run scripts/prepare_release.py --sync",
    )
    variables = dist["environmentVariables"]
    env = {v["name"] for v in variables if v.get("isRequired")}
    check(
        env == {"EMQX_API_URL", "EMQX_API_KEY", "EMQX_API_SECRET"},
        "Unexpected deployment settings",
    )
    check(
        {v["name"] for v in variables if v.get("isSecret")}
        == {"EMQX_API_KEY", "EMQX_API_SECRET"},
        "Both credentials must be secret",
    )
    config = json.loads(text.split("```json\n", 1)[1].split("```", 1)[0])
    entry = config["mcpServers"]["emqx"]
    check(
        entry["command"] == "uvx"
        and entry["args"] == [pin]
        and set(entry["env"]) == env
        and set(INSTALL_PIN.findall(text)) == {pin}
        and set(IMAGE_PIN.findall(text)) == {image},
        "README install configuration differs from the release",
    )
    if args.wheel:
        with zipfile.ZipFile(args.wheel) as wheel:
            (metadata,) = [
                name
                for name in wheel.namelist()
                if name.endswith(".dist-info/METADATA")
            ]
            raw = wheel.read(metadata)
            headers = BytesParser().parsebytes(raw, headersonly=True)
            check(
                headers["Name"] == package
                and headers["Version"] == version
                and marker.encode() in raw,
                "Wheel identity or registry ownership check failed",
            )
    if args.output:
        out = args.output
        out.mkdir(exist_ok=True, parents=True)
        write_json(out / "server.json", manifest)
        # Public directory examples should never point at a real broker.
        entry["env"] = {v["name"]: v["placeholder"] for v in variables}
        write_json(out / "mcp-config.json", config)
        inputs = [
            {
                "id": v["name"],
                "type": "promptString",
                "description": v["description"],
                "password": v.get("isSecret", False),
            }
            for v in variables
        ]
        vscode = {
            "type": "stdio",
            **entry,
            "env": {v["name"]: "${input:" + v["name"] + "}" for v in variables},
        }
        write_json(
            out / "vscode-mcp.json", {"inputs": inputs, "servers": {"emqx": vscode}}
        )
        (out / "listing.md").write_text(
            f"# {manifest['title']}\n\n{manifest['description']}\n\n"
            f"[Source]({REPO}) · [PyPI](https://pypi.org/project/{package}/{version}/) · "
            f"[MCP.so configuration]({LISTING}?tab=config)\n\n"
            f"Check that **Server configuration** uses `uvx` with `{pin}`. "
            "If the pin has changed, paste the JSON below into the existing listing. "
            "Keep the placeholders and use **Fetch tools** without credentials to verify discovery.\n\n"
            f"```json\n{json.dumps(config, indent=2)}\n```\n",
            encoding="utf-8",
        )
    print(f"Checked {NAME} {version}")


if __name__ == "__main__":
    main()
