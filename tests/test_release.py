"""Public metadata must keep working without access to any registry or credentials."""

import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "prepare_release.py"


def test_release_handoff(tmp_path):
    server = json.loads((ROOT / "server.json").read_text())
    tag = "v" + server["version"]
    subprocess.run(
        [sys.executable, SCRIPT, "--tag", tag, "--output", tmp_path], check=True
    )
    assert json.loads((tmp_path / "server.json").read_text()) == server
    generic = json.loads((tmp_path / "mcp-config.json").read_text())["mcpServers"][
        "emqx"
    ]
    vscode = json.loads((tmp_path / "vscode-mcp.json").read_text())
    assert generic["args"] == vscode["servers"]["emqx"]["args"]
    assert {i["id"] for i in vscode["inputs"] if i["password"]} == {
        "EMQX_API_KEY",
        "EMQX_API_SECRET",
    }
    assert "mcp.so/servers/emqx-mcp-server" in (tmp_path / "listing.md").read_text()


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
