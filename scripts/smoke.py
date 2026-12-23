"""Start the exact specified distribution without credentials and check its stdio interface."""

import sys

import anyio
from mcp import Client, StdioServerParameters


async def smoke(command, args):
    with anyio.fail_after(60):
        async with Client(
            StdioServerParameters(command=command, args=args, env={})
        ) as client:
            tools = (await client.list_tools()).tools
            names = [tool.name for tool in tools]
            print("Discovered", ", ".join(sorted(names)))
            assert len(tools) == 5 and all(
                tool.annotations.read_only_hint for tool in tools
            )
            result = await client.call_tool(
                "diagnose_mqtt_delivery", {"clientid": "probe", "topic": "a/b"}
            )
            assert result.is_error and "EMQX_API_URL" in result.content[0].text


if __name__ == "__main__":
    anyio.run(smoke, sys.argv[1], sys.argv[2:])
