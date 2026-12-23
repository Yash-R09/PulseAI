"""Discover the local GitHub tools and invoke one approved read."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters, stdio_client

from backend.mcp.contract import APPROVED, SCOPE, checked_call, repository


class DemoError(RuntimeError):
    pass


def server_parameters():
    # The SDK supplies its platform allowlist. Never copy the parent environment.
    env = {SCOPE: repository()}
    if os.getenv("GITHUB_TOKEN"):
        env["GITHUB_TOKEN"] = os.environ["GITHUB_TOKEN"]
    return StdioServerParameters(
        command=sys.executable, args=["-m", "backend.mcp.server"],
        cwd=str(Path(__file__).resolve().parents[2]), env=env,
    )


async def run_demo(name, arguments, timeout=45):
    try:
        call = checked_call(name, arguments)
        params = server_parameters()
    except ValueError:
        raise DemoError("Check PULSE_MCP_REPOSITORY and tool arguments. Use B-21 or #5 for issue lookup.") from None

    try:
        async with asyncio.timeout(timeout):
            # Do not relay arbitrary child diagnostics or raw HTTP exceptions.
            with open(os.devnull, "w") as errors:
                async with stdio_client(params, errlog=errors) as streams:
                    async with ClientSession(*streams) as session:
                        await session.initialize()
                        tools = (await session.list_tools()).tools
                        if {tool.name for tool in tools} != set(APPROVED):
                            raise DemoError("Unexpected tool list.")
                        print("Discovered:", ", ".join(tool.name for tool in tools))
                        result = await session.call_tool(call.name, call.arguments.model_dump())
                        if result.is_error:
                            raise DemoError("Tool failed.")
                        data = result.structured_content
                        if data["repository"] != params.env[SCOPE]:
                            raise DemoError("Unexpected repository.")
                        return data
    except TimeoutError:
        raise DemoError("MCP request timed out. Check connectivity and retry.") from None
    except Exception:
        # SDK task groups can wrap process and protocol errors. Do not print raw payloads.
        raise DemoError("MCP call failed. Check server startup, repository access and GitHub quota.") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", choices=APPROVED, nargs="?", default="list_open_issues")
    parser.add_argument("--reference", help="Issue key or GitHub number, for example B-21")
    args = parser.parse_args()
    arguments = {} if args.reference is None else {"reference": args.reference}
    try:
        data = asyncio.run(run_demo(args.tool, arguments))
    except DemoError as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
