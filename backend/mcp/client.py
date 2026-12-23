"""Discover the local GitHub tools and invoke one approved read."""
import argparse
import asyncio
from contextlib import asynccontextmanager, ExitStack
import json
import os
from pathlib import Path
import sys

from anyio.from_thread import start_blocking_portal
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


class MCPFailure(RuntimeError):
    """A fixed diagnostic code safe to include in traces."""


@asynccontextmanager
async def open_session(params):
    with open(os.devnull, "w") as errors:
        async with stdio_client(params, errlog=errors) as streams:
            async with ClientSession(*streams) as session:
                async with asyncio.timeout(15):
                    await session.initialize()
                    names = [tool.name for tool in (await session.list_tools()).tools]
                if sorted(names) != sorted(APPROVED):
                    raise MCPFailure("discovery_mismatch")
                yield session, names


def validate_result(data, scope, tool):
    if not isinstance(data, dict) or data.get("repository") != scope:
        raise MCPFailure("scope_mismatch")
    rows = data.get("records")
    if not isinstance(rows, list) or not rows:
        raise MCPFailure("invalid_result")
    kind = "milestone" if tool == "list_milestones" else "issue"
    for row in rows:
        if not isinstance(row, dict) or row.get("repository") != scope:
            raise MCPFailure("scope_mismatch")
        if (row.get("origin") != "live" or not row.get("retrieved_at")
                or not isinstance(row.get("text"), str) or not row.get("title")):
            raise MCPFailure("invalid_result")
        if type(row.get("complete")) is not bool:
            raise MCPFailure("invalid_result")
        if row.get("source_type") == "summary":
            if (not isinstance(row.get("members"), list) or type(row.get("observed")) is not int
                    or row.get("list_kind") != (None if tool == "get_issue_by_reference" else kind)):
                raise MCPFailure("invalid_result")
            path = "issues" if kind == "issue" else "milestones"
        else:
            if (row.get("source_type") != kind or type(row.get("number")) is not int
                    or row.get("status") not in ("open", "closed") or not row.get("source_id")):
                raise MCPFailure("invalid_result")
            path = ("issues/" if kind == "issue" else "milestone/") + str(row["number"])
        ids = [row.get("chunk_id"), *row.get("members", [])]
        if "source_id" in row:
            ids.append(row["source_id"])
        if any(not isinstance(key, str) or not key.startswith(scope + ":") for key in ids):
            raise MCPFailure("scope_mismatch")
        if str(row.get("url")).lower() != f"https://github.com/{scope}/{path}" or row.get("source") != row["url"]:
            raise MCPFailure("scope_mismatch")
    return data


async def invoke(session, call, scope):
    validated = checked_call(call.name, call.arguments.model_dump())
    async with asyncio.timeout(40):
        result = await session.call_tool(validated.name, validated.arguments.model_dump())
    if result.is_error:
        raise MCPFailure("tool_failed")
    return validate_result(result.structured_content, scope, validated.name)


def category(exc, default):
    if isinstance(exc, BaseExceptionGroup):
        return category(exc.exceptions[0], default)
    if isinstance(exc, MCPFailure):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return "timeout"
    return default


class RequestClient:
    """Bridge one synchronous graph invocation to a single SDK event loop."""
    def __init__(self, scope):
        self.scope = scope
        self.stack = ExitStack()
        self.session = None
        self.failed = None

    def call(self, call):
        if self.failed:
            raise MCPFailure(self.failed)
        try:
            checked_call(call.name, call.arguments.model_dump())
        except ValueError:
            raise MCPFailure("invalid_arguments") from None
        try:
            if self.session is None:
                params = server_parameters()
                if params.env[SCOPE] != self.scope:
                    raise MCPFailure("scope_mismatch")
                self.portal = self.stack.enter_context(start_blocking_portal())
                manager = self.portal.wrap_async_context_manager(open_session(params))
                self.session, _ = self.stack.enter_context(manager)
            return self.portal.call(invoke, self.session, call, self.scope)["records"]
        except Exception as exc:
            code = category(exc, "startup_failed" if self.session is None else "disconnected")
            if code != "tool_failed":
                self.failed = code
            raise MCPFailure(code) from None

    def close(self):
        try:
            self.stack.close()
        except Exception:
            raise MCPFailure("shutdown_failed") from None


async def run_demo(name, arguments, timeout=45):
    try:
        call = checked_call(name, arguments)
        params = server_parameters()
    except ValueError:
        raise DemoError("Check PULSE_MCP_REPOSITORY and tool arguments. Use B-21 or #5 for issue lookup.") from None
    try:
        async with asyncio.timeout(timeout):
            async with open_session(params) as (session, names):
                print("Discovered:", ", ".join(names))
                return await invoke(session, call, params.env[SCOPE])
    except Exception as exc:
        if category(exc, "failed") == "timeout":
            raise DemoError("MCP request timed out. Check connectivity and retry.") from None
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
