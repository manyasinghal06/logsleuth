"""Practice client: launches hello_server.py, lists its tools, calls them."""
import asyncio
from pathlib import Path

from fastmcp import Client

SERVER = Path(__file__).with_name("hello_server.py")


async def main():
    async with Client(str(SERVER)) as client:
        print("Tools the server offers:")
        for tool in await client.list_tools():
            print(f"  {tool.name}: {tool.description}")

        result = await client.call_tool("add", {"a": 2, "b": 3})
        print("add(2, 3) ->", result.data)

        result = await client.call_tool("list_services", {})
        print("list_services() ->", result.data)


asyncio.run(main())