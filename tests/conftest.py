import pytest
from mcp import Client

from emqx_mcp_server import EMQXMCPServer
from emqx_mcp_server.config import EMQXConfig
from emqx_mcp_server.emqx_client import EMQXClient

URL = "https://emqx.example.com/api/v5"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def test_config():
    return EMQXConfig(URL, "test-key", "test-secret")


@pytest.fixture
async def async_client(test_config):
    client = EMQXClient(test_config)
    try:
        yield client
    finally:
        await client.close()


@pytest.fixture
async def client(test_config):
    async with Client(EMQXMCPServer(test_config).mcp) as session:
        yield session


@pytest.fixture
async def operator(test_config):
    server = EMQXMCPServer(
        test_config,
        allow_sampling=True,
        allow_writes=True,
        allow_destructive=True,
        topic_prefix="lab/",
    )
    async with Client(server.mcp) as session:
        yield session
