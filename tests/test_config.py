"""Tests for the config module."""

import pytest
from emqx_mcp_server.config import EMQXConfig


class TestEMQXConfig:
    """Tests for EMQXConfig dataclass."""

    def test_valid_config(self):
        config = EMQXConfig(
            api_url="https://example.com/api/v5",
            api_key="test-key",
            api_secret="test-secret",
        )
        # Should not raise
        config.validate()

    def test_missing_all(self):
        config = EMQXConfig(api_url="", api_key="", api_secret="")
        with pytest.raises(ValueError, match="EMQX_API_URL"):
            config.validate()

    def test_missing_partial(self):
        config = EMQXConfig(
            api_url="https://example.com/api/v5",
            api_key="",
            api_secret="",
        )
        with pytest.raises(ValueError, match="EMQX_API_KEY") as exc_info:
            config.validate()
        assert "EMQX_API_SECRET" in str(exc_info.value)
        assert "EMQX_API_URL" not in str(exc_info.value)

    def test_frozen(self):
        config = EMQXConfig(api_url="url", api_key="key", api_secret="secret")
        with pytest.raises(AttributeError):
            config.api_url = "changed"


class TestLoadConfig:
    """Tests for load_config()."""

    def test_loads_from_env(self, monkeypatch):
        monkeypatch.setenv("EMQX_API_URL", "https://test.emqx.com")
        monkeypatch.setenv("EMQX_API_KEY", "my-key")
        monkeypatch.setenv("EMQX_API_SECRET", "my-secret")

        from emqx_mcp_server.config import load_config

        config = load_config()
        assert config.api_url == "https://test.emqx.com"
        assert config.api_key == "my-key"
        assert config.api_secret == "my-secret"

    def test_defaults_to_empty(self, monkeypatch):
        monkeypatch.delenv("EMQX_API_URL", raising=False)
        monkeypatch.delenv("EMQX_API_KEY", raising=False)
        monkeypatch.delenv("EMQX_API_SECRET", raising=False)

        from emqx_mcp_server.config import load_config

        config = load_config()
        assert config.api_url == ""
        assert config.api_key == ""
        assert config.api_secret == ""


@pytest.mark.parametrize(
    "url",
    [
        "https://emqx.example.org/api/v5",
        "http://localhost:18083/api/v5",
        "http://127.0.0.1:18083/api/v5",
        "http://[::1]:18083/api/v5",
    ],
)
def test_local_http_or_tls(url):
    config = EMQXConfig(url, "test-key", "test-secret")
    assert "test-" not in repr(config)
    config.validate()


@pytest.mark.parametrize(
    "url",
    [
        "https://user:pass@broker",
        "https://no:invalid",
        "https://[::",
        "https://a/b?c=secret",
        "ftp://example.org",
        "https://a#fragment",
        "https://",
        "http://localhost.example.org",
        "http://example.org",
        "http://local host",
    ],
)
def test_reject_unsafe_url(url):
    with pytest.raises(ValueError, match="EMQX_API_URL|HTTPS"):
        EMQXConfig(url, "test-key", "test-secret").validate()


def test_explicit_insecure_option():
    EMQXConfig(
        "http://broker:18083/api/v5",
        "test-key",
        "test-secret",
        allow_insecure_http=True,
    ).validate()


def test_explicit_env_file_and_permission_flags(tmp_path, monkeypatch):
    from emqx_mcp_server import main, EMQXMCPServer
    import sys

    env_file = tmp_path / "broker.env"
    env_file.write_text(
        "EMQX_API_URL=https://broker/api/v5/\nEMQX_API_KEY=file-key\nEMQX_API_SECRET=secret\n"
    )
    for key in ("EMQX_API_URL", "EMQX_API_KEY", "EMQX_API_SECRET"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("EMQX_API_KEY", "env-key")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "emqx-mcp-server",
            "--env-file",
            str(env_file),
            "--allow-writes",
            "--topic-prefix",
            "line/",
        ],
    )
    servers = []
    monkeypatch.setattr(EMQXMCPServer, "run", lambda server: servers.append(server))
    main()
    (server,) = servers
    assert server.config == EMQXConfig("https://broker/api/v5", "env-key", "secret")
    assert server.broker.topic_prefix == "line/"
    assert "publish_mqtt_message" in server.tools
    assert "kick_mqtt_client" not in server.tools


@pytest.mark.parametrize(
    "args",
    [
        ["--topic-prefix", "a"],
        ["--topic-prefix", "lab/+/"],
        ["--topic-prefix", "#/"],
        ["--allow-d"],
        ["--env-file", "/nonexistent/emqx-test/no-file"],
    ],
)
def test_bad_flags(args, monkeypatch):
    from emqx_mcp_server import main
    import sys

    monkeypatch.setattr(sys, "argv", ["emqx-mcp-server", *args])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
