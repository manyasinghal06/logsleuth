"""Tiny practice MCP server: two tools, nothing to do with our data yet."""
from fastmcp import FastMCP

mcp = FastMCP("hello")


@mcp.tool
def add(a: int, b: int) -> int:
    """Add two whole numbers and return the sum."""
    return a + b


@mcp.tool
def list_services() -> list[str]:
    """List the names of the services in the LogSleuth sandbox."""
    return ["api-gateway", "order-service", "payment-service", "inventory-service"]


if __name__ == "__main__":
    mcp.run()  # talks over stdin/stdout, so a client can launch it as a subprocess