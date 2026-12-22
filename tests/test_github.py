import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import httpx

from backend.connectors.github import GitHubConnector, GitHubError
from backend.demo_github import main

ITEM = {
    "id": 100, "number": 7, "title": "Release", "body": None,
    "state": "open", "html_url": "https://github.com/a/b/issues/7",
    "created_at": "2026-12-01T12:00:00Z", "labels": [{"name": "urgent"}],
    "milestone": {"title": "January"},
}
NEXT = {"Link": '<https://example.invalid/page/2>; rel="next"'}


class GitHubTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"GITHUB_TOKEN": ""}))
        self.get = self.enterContext(patch("backend.connectors.github.httpx.get"))
        self.github = GitHubConnector("a", "b", per_page=1, max_pages=2)

    def test_paginate_past_pull_request_and_stop_at_cap(self):
        self.get.side_effect = [
            httpx.Response(200, json=[dict(ITEM, pull_request={})], headers=NEXT),
            httpx.Response(200, json=[dict(ITEM, state="closed")], headers=NEXT),
        ]
        issue, = self.github.fetch_issues()
        self.assertEqual(issue["status"], "closed")
        self.assertEqual(issue["source_id"], "github:issue:100")
        self.assertEqual(issue["body"], "")
        for key in ("labels", "milestone", "created_at"):
            self.assertEqual(issue[key], ITEM[key])
        self.assertEqual(self.get.call_count, 2)
        for page, call in enumerate(self.get.call_args_list, 1):
            self.assertEqual(call.args[0], "https://api.github.com/repos/a/b/issues")
            self.assertEqual(call.kwargs["params"], {"page": page, "per_page": 1, "state": "all"})
            self.assertNotIn("Authorization", call.kwargs["headers"])
            self.assertFalse(call.kwargs["follow_redirects"])

    def test_authenticated_pull(self):
        self.get.return_value = httpx.Response(200, json=[dict(ITEM, merged_at="today")])
        with patch.dict("os.environ", {"GITHUB_TOKEN": "mock"}):
            pull, = self.github.fetch_pull_requests()
        self.get.assert_called_once()
        self.assertEqual(self.get.call_args.kwargs["headers"]["Authorization"], "Bearer mock")
        self.assertTrue(self.get.call_args.args[0].endswith("/pulls"))
        self.assertEqual(pull["merged_at"], "today")
        self.assertEqual(pull["source_type"], "pull_request")

    def test_cli_milestone(self):
        self.get.side_effect = [
            httpx.Response(200, json=[]), httpx.Response(200, json=[]),
            httpx.Response(200, json=[dict(ITEM, description="Ship", due_on="tomorrow")]),
        ]
        with patch("sys.argv", ["demo", "a/b"]), redirect_stdout(io.StringIO()) as out:
            main()
        milestone, = json.loads(out.getvalue())["milestones"]
        self.assertTrue(self.get.call_args.args[0].endswith("/milestones"))
        self.assertEqual(milestone["body"], "Ship")
        self.assertEqual(milestone["due_on"], "tomorrow")
        self.assertEqual(milestone["status"], "open")

    def test_http_failures(self):
        for code, headers, message in [
            (401, {}, "denied"), (403, {}, "denied"), (404, {}, "inaccessible"),
            (403, {"X-RateLimit-Remaining": "0"}, "rate limit"),
            (429, {}, "rate limit"), (503, {}, "503"), (200, {}, "format"),
        ]:
            self.get.return_value = httpx.Response(code, headers=headers, text="private detail")
            with self.subTest(code=code), self.assertRaisesRegex(GitHubError, message) as caught:
                self.github.fetch_issues()
            self.assertNotIn("private detail", str(caught.exception))

    def test_transport_failures(self):
        for error, message in [(httpx.ReadTimeout, "timed out"), (httpx.ConnectError, "connection")]:
            self.get.side_effect = error("private detail")
            with self.assertRaisesRegex(GitHubError, message) as caught:
                self.github.fetch_issues()
            self.assertNotIn("private detail", str(caught.exception))

    def test_invalid_configuration(self):
        for options in ({"per_page": 0}, {"per_page": 101}, {"max_pages": 11}, {"max_pages": -1}):
            with self.assertRaises(ValueError):
                GitHubConnector("a", "b", **options)
        with self.assertRaises(ValueError):
            GitHubConnector("a", "../b")
        self.get.assert_not_called()
