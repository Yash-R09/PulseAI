"""Bounded, read-only access to GitHub.com repository data."""

from dataclasses import dataclass
import os
import re

import httpx


class GitHubError(RuntimeError):
    """Safe to display without exposing request headers or response bodies."""


def normalize(kind, item):
    # A transport timestamp on a milestone does not verify a release time.
    due = item.get("due_on")
    if due and kind == "milestone":
        due = due.split("T", 1)[0]
    body_field = "description" if kind == "milestone" else "body"
    return {
        "source_type": kind,
        "source_id": f"github:{kind}:{item['id']}",
        "number": item["number"],
        "title": item["title"],
        "body": item.get(body_field) or "",
        "url": item["html_url"],
        "status": item["state"],
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "closed_at": item.get("closed_at"),
        "merged_at": item.get("merged_at"),
        "due_on": due,
        "due_precision": "date" if kind == "milestone" and due else None,
        "milestone": item.get("milestone"),
        "assignees": [user["login"] for user in item.get("assignees") or [] if user.get("login")],
        "labels": item.get("labels") or [],
    }


def check_response(response):
    status = response.status_code
    if status == 200:
        return
    if status == 429 or (status == 403 and (
        response.headers.get("x-ratelimit-remaining") == "0"
        or "retry-after" in response.headers
        or "rate limit" in response.text.lower()
    )):
        raise GitHubError("GitHub rate limit reached. Retry later.")
    if status in (401, 403):
        raise GitHubError("GitHub access denied. Check token and repository permissions.")
    if status == 404:
        raise GitHubError("Repository not found or inaccessible.")
    raise GitHubError(f"GitHub request failed (HTTP {status}).")


@dataclass
class Snapshot:
    repository: str
    kind: str
    records: list
    complete: bool = False


ENDPOINTS = {"issue": "issues", "pull_request": "pulls", "milestone": "milestones"}


class GitHubConnector:
    def __init__(self, owner, repo, *, per_page=30, max_pages=3):
        for part in (owner, repo):
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", part) or part in (".", ".."):
                raise ValueError("Provide a valid GitHub owner and repository name.")
        if type(per_page) is not int or not 1 <= per_page <= 100:
            raise ValueError("per_page must be between 1 and 100.")
        if type(max_pages) is not int or not 1 <= max_pages <= 10:
            raise ValueError("max_pages must be between 1 and 10.")
        self.repository = f"{owner}/{repo}".lower()
        self.base = f"https://api.github.com/repos/{owner}/{repo}"
        self.per_page = per_page
        self.max_pages = max_pages

    def fetch_issues(self):
        return self.snapshot("issue").records

    def fetch_pull_requests(self):
        return self.snapshot("pull_request").records

    def fetch_milestones(self):
        return self.snapshot("milestone").records

    def snapshot(self, kind):
        endpoint = ENDPOINTS[kind]
        headers = {"Accept": "application/vnd.github+json"}
        token = os.getenv("GITHUB_TOKEN", "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        records = []
        complete = False
        for page in range(1, self.max_pages + 1):
            params = {"state": "all", "page": page, "per_page": self.per_page}
            try:
                response = httpx.get(
                    f"{self.base}/{endpoint}", params=params, headers=headers,
                    timeout=10, follow_redirects=False,
                )
            except httpx.TimeoutException:
                raise GitHubError("GitHub request timed out.") from None
            except (httpx.RequestError, UnicodeError):
                raise GitHubError("GitHub connection failed. Check network and configuration.") from None

            check_response(response)
            try:
                items = response.json()
                if not isinstance(items, list):
                    raise ValueError
                for item in items:
                    if kind == "issue" and "pull_request" in item:
                        continue
                    records.append(normalize(kind, item))
            except (ValueError, TypeError, KeyError):
                raise GitHubError("Unexpected GitHub response format.") from None

            # Use Link only as a continuation signal. Keep requests on GitHub.
            links = response.links
            if "next" not in links:
                # A full first page without pagination headers is ambiguous.
                if "link" in response.headers:
                    complete = page > 1 and "prev" in links and "last" not in links
                else:
                    complete = page == 1 and len(items) < self.per_page
                break
            if not items:
                break
        return Snapshot(self.repository, kind, records, complete)
