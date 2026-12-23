"""Public metadata must keep working without access to any registry or credentials."""

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "prepare_release.py"


def test_release_handoff(tmp_path):
    server = json.loads((ROOT / "server.json").read_text())
    tag = "v" + server["version"]
    subprocess.run(
        [sys.executable, SCRIPT, "--tag", tag, "--output", tmp_path], check=True
    )
    assert json.loads((tmp_path / "server.json").read_text()) == server
    config = json.loads((tmp_path / "mcp-config.json").read_text())
    generic = config["mcpServers"]["emqx"]
    pin = f"emqx-mcp-server=={server['version']}"
    assert generic == {
        "command": "uvx",
        "args": [pin],
        "env": {
            "EMQX_API_URL": "https://<your-emqx-host>/api/v5",
            "EMQX_API_KEY": "<your-api-key>",
            "EMQX_API_SECRET": "<your-api-secret>",
        },
    }
    vscode = json.loads((tmp_path / "vscode-mcp.json").read_text())
    assert generic["args"] == vscode["servers"]["emqx"]["args"]
    assert {i["id"] for i in vscode["inputs"] if i["password"]} == {
        "EMQX_API_KEY",
        "EMQX_API_SECRET",
    }
    listing = (tmp_path / "listing.md").read_text()
    assert "mcp.so/servers/emqx-mcp-server?tab=config" in listing
    assert pin in listing and json.dumps(config, indent=2) in listing


@pytest.mark.parametrize(
    "command",
    [
        "uvx emqx-mcp-server=={version} --version",
        "ghcr.io/emqx/emqx-mcp-server:{version}",
    ],
)
def test_sync_updates_all_readme_install_commands(tmp_path, command):
    script = tmp_path / "scripts" / SCRIPT.name
    script.parent.mkdir()
    shutil.copyfile(SCRIPT, script)
    for name in ("pyproject.toml", "server.json", "README.md"):
        shutil.copyfile(ROOT / name, tmp_path / name)
    readme = tmp_path / "README.md"
    original = readme.read_text()
    version = json.loads((tmp_path / "server.json").read_text())["version"]
    current = command.format(version=version)
    assert current in original
    readme.write_text(original.replace(current, command.format(version="0.0.0")))
    result = subprocess.run([sys.executable, script], capture_output=True)
    assert result.returncode and b"README install configuration" in result.stderr
    subprocess.run([sys.executable, script, "--sync"], check=True)
    assert readme.read_text() == original


def test_refuse_mismatched_release_tag():
    result = subprocess.run(
        [sys.executable, SCRIPT, "--tag", "v9999.0.0"], capture_output=True
    )
    assert result.returncode and b"Release tag must match" in result.stderr


def test_reject_wheel_missing_registry_ownership(tmp_path):
    wheel = tmp_path / "broken.whl"
    version = json.loads((ROOT / "server.json").read_text())["version"]
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(
            "broken.dist-info/METADATA",
            f"Name: emqx-mcp-server\nVersion: {version}\n\n",
        )
    result = subprocess.run(
        [sys.executable, SCRIPT, "--wheel", wheel], capture_output=True
    )
    assert result.returncode and b"ownership check failed" in result.stderr
