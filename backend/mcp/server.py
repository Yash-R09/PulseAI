"""Run with python -m backend.mcp.server. Standard output is for MCP only."""
import asyncio
import json

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from backend.agent.tools import TOOLS, dispatch
from backend.mcp.contract import APPROVED, checked_call, repository


def failure(message):
    return types.CallToolResult(is_error=True, content=[types.TextContent(type="text", text=message)])


def build_server():
    scope = repository()

    async def discover(context, params):
        tools = []
        for name in APPROVED:
            schema, handler = TOOLS[name]
            tools.append(types.Tool(
                name=name, description=handler.__doc__, input_schema=schema.model_json_schema(),
                annotations=types.ToolAnnotations(read_only_hint=True, destructive_hint=False),
            ))
        return types.ListToolsResult(tools=tools)

    async def invoke(context, params):
        try:
            call = checked_call(params.name, params.arguments if params.arguments is not None else {})
        except ValueError:
            return failure("Invalid tool or arguments. Check the advertised schema.")
        try:
            async with asyncio.timeout(35):
                records = await asyncio.to_thread(dispatch, call, None, scope)
        except TimeoutError:
            return failure("GitHub lookup timed out.")
        except Exception:
            return failure("GitHub lookup failed. Check access, network and quota.")
        data = {"repository": scope, "records": records}
        return types.CallToolResult(
            structured_content=data,
            content=[types.TextContent(type="text", text=json.dumps(data))],
        )

    return Server("ProjectPulse-GitHub", on_list_tools=discover, on_call_tool=invoke)


async def main():
    server = build_server()
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:
        raise SystemExit("MCP server stopped. Check PULSE_MCP_REPOSITORY and stdio.") from None
