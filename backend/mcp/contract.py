"""Local MCP boundary shared by the server and demo client."""
import os

from backend.agent.tools import ToolCall
from backend.connectors.github import GitHubConnector

APPROVED = ("get_issue_by_reference", "list_open_issues", "list_milestones")
SCOPE = "PULSE_MCP_REPOSITORY"


def repository():
    owner, _, name = os.getenv(SCOPE, "").strip().partition("/")
    try:
        return GitHubConnector(owner, name).repository
    except ValueError:
        raise ValueError(f"Set {SCOPE} to one OWNER/REPO.") from None


def checked_call(name, arguments):
    if name not in APPROVED:
        raise ValueError("Unsupported MCP tool.")
    return ToolCall(name=name, arguments=arguments)
