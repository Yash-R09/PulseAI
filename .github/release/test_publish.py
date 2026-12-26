"""Offline tests. Run with python -m unittest discover -s .github/release."""
import base64
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import publish as p


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 40
        self.repository = "0" * 12
        self.workflow = p.REPO + "/.github/workflows/ecr-publisher.yml@refs/heads/main"
        env = dict(GITHUB_SHA=self.sha, MODE="inspect-identity",
                   APPROVED_WORKFLOW_REF=self.workflow, BACKEND_RECEIPT="", FRONTEND_RECEIPT="",
                   ROLE_ARN=f"arn:aws:iam::{self.repository}:role/pulseai-ecr-publisher",
                   GITHUB_RUN_ID="1", GITHUB_RUN_ATTEMPT="1")
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch.object(p.urllib.request, "build_opener", side_effect=AssertionError))
        self.enterContext(patch.object(p.subprocess, "run", side_effect=AssertionError))
        self.claims = dict(p.EXPECTED, job_workflow_ref=self.workflow)
        self.pair = dict(backend="sha256:" + "a"*64, frontend="sha256:" + "b"*64)

    def test_inspection_only_outputs_selected_claims(self):
        data = dict(self.claims, extra="never-print")
        payload = base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
        token = "header." + payload + ".never-print"
        os.environ.update(ACTIONS_ID_TOKEN_REQUEST_URL="https://example.invalid/oidc",
                          ACTIONS_ID_TOKEN_REQUEST_TOKEN="never-print")
        output = io.StringIO()
        with patch.object(p, "request", return_value={"value": token}), redirect_stdout(output):
            p.identity()
        self.assertEqual(json.loads(output.getvalue()), self.claims)
        self.assertNotIn("never-print", output.getvalue())

    def test_publish_rejects_claim_drift(self):
        os.environ["MODE"] = "publish"
        with patch.object(p, "claims", return_value=self.claims):
            p.identity()
        for key in self.claims:
            with self.subTest(key=key), patch.object(p, "claims", return_value=dict(self.claims, **{key:"wrong"})):
                self.assertRaises(p.Stop, p.identity)

    def test_unapproved_role(self):
        os.environ["ROLE_ARN"] += "-other"
        self.assertRaises(p.Stop, p.account)

    def test_ci(self):
        branch = dict(protected=True, commit=dict(sha=self.sha))
        run = dict(event="push", status="completed", conclusion="success", head_branch="main",
                   head_sha=self.sha, head_repository=dict(id=1506927182), path=".github/workflows/ci.yml")
        for change in [{}, dict(event="pull_request"), dict(head_sha="old"), dict(head_repository=dict(id=0)),
                       dict(conclusion="failure"), dict(status="pending"), dict(path="other")]:
            with patch.object(p, "github", side_effect=[branch, dict(total_count=1, workflow_runs=[run | change])]):
                if change:
                    self.assertRaises(p.Stop, p.ci)
                else:
                    p.ci()
        for bad in [branch | dict(protected=False), branch | dict(commit=dict(sha="new"))]:
            with patch.object(p, "github", return_value=bad):
                self.assertRaises(p.Stop, p.ci)

    def test_safe_retries(self):
        empty = dict.fromkeys(p.APPS, "")
        partial = self.pair | dict(frontend=None)
        self.assertRaises(p.Stop, p.plan, partial, empty)
        self.assertRaises(p.Stop, p.plan, self.pair, partial)
        self.assertEqual(p.plan(self.pair, self.pair), [])
        self.assertEqual(p.plan(partial, empty | dict(backend=self.pair["backend"])), ["frontend"])

    def test_ecr_errors_fail_closed(self):
        with patch.object(p.subprocess, "run") as run:
            run.return_value.returncode = 1
            run.return_value.stderr = b"AccessDenied"
            self.assertRaises(p.Stop, p.digest, "frontend")
            run.return_value.stderr = b"(ImageNotFoundException)"
            self.assertIsNone(p.digest("frontend"))

    def test_push_digest_mismatch(self):
        with patch.object(p, "command", return_value=("digest: " + self.pair["backend"]).encode()), \
                patch.object(p, "digest", return_value=self.pair["frontend"]):
            self.assertRaises(p.Stop, p.push, "backend", "example.invalid")

    def test_release_workflows_do_not_distribute_images(self):
        workflows = Path(__file__).resolve().parents[1] / "workflows"
        for name in ("publish-ecr.yml", "ecr-publisher.yml"):
            source = (workflows / name).read_text(encoding="utf-8")
            self.assertNotRegex(source, r"(?i)artifact|docker (?:image )?(?:save|export)|--cache-to|--output")
        self.assertIn("docker buildx build", source)
        self.assertLess(source.index("publish.py ci"), source.index("docker buildx build"))
        self.assertLess(source.index("docker buildx build"), source.index("publish.py prepare"))
        self.assertLess(source.index("publish.py prepare"), source.index("configure-aws-credentials@"))

    def test_prepare_checks_local_pair_then_ci_without_transfer(self):
        image = {"Os": "linux", "Architecture": "amd64", "Config": {"Labels": {
            "org.opencontainers.image.revision": self.sha}}}
        with patch.object(p, "command", return_value=json.dumps([image])) as docker, \
                patch.object(p, "ci") as ci:
            p.prepare()
            self.assertEqual([c.args for c in docker.call_args_list], [
                ("docker", "image", "inspect", f"pulseai-{app}:sha-{self.sha}")
                for app in ("backend", "frontend")
            ])
            ci.assert_called_once_with()

    def test_prepare_rejects_wrong_platform_or_revision(self):
        for platform, revision in [("arm64", self.sha), ("amd64", "old")]:
            image = {"Os": "linux", "Architecture": platform, "Config": {"Labels": {
                "org.opencontainers.image.revision": revision}}}
            with patch.object(p, "command", return_value=json.dumps([image])), \
                    patch.object(p, "ci") as ci:
                self.assertRaises(p.Stop, p.prepare)
                ci.assert_not_called()

    def test_pair_summary_and_immutable_gate(self):
        repos = [dict(repositoryUri=f"{self.repository}.dkr.ecr.{p.REGION}.amazonaws.com/pulseai-{a}",
                      imageTagMutability="IMMUTABLE") for a in p.APPS]
        with tempfile.TemporaryDirectory() as folder, patch.object(p, "ecr") as ecr, \
                patch.object(p, "command"), patch.object(p, "ci"), patch.object(p, "digest") as digest, \
                patch.object(p, "push", side_effect=lambda a,r:self.pair[a]) as push, redirect_stdout(io.StringIO()):
            f = Path(folder) / "summary"
            os.environ["GITHUB_STEP_SUMMARY"] = str(f)
            ecr.return_value = json.dumps(dict(repositories=[repos[0] | dict(imageTagMutability="MUTABLE"),repos[1]]))
            self.assertRaises(p.Stop, p.publish)
            push.assert_not_called()
            ecr.return_value = json.dumps(dict(repositories=repos))
            digest.side_effect = [None, None, *self.pair.values()]
            p.publish()
            self.assertEqual(push.call_count, 2)
            for value in self.pair.values():
                self.assertIn(value, f.read_text())
            self.assertNotIn(self.repository, f.read_text())
