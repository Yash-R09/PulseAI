"""Trusted main-only ECR release steps. No AWS SDK or project imports."""
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

ENV = os.environ
REPO = "Yash-R09/PulseAI"
REGION = "ap-southeast-2"
REF = "refs/heads/main"
APPS = ("backend", "frontend")
EXPECTED = {
    "aud": "sts.amazonaws.com",
    "sub": "repo:Yash-R09@156213609/PulseAI@1506927182:ref:refs/heads/main",
    "repository_id": "1506927182",
    "repository_owner_id": "156213609",
    "ref": REF,
}


class Stop(Exception):
    """Only static, non-sensitive diagnostics belong here."""


def require(ok, message):
    if not ok:
        raise Stop(message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise Stop("Unexpected redirect")


def request(url, token):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=20) as response:
        return json.load(response)


def claims():
    url = ENV["ACTIONS_ID_TOKEN_REQUEST_URL"]
    require(urllib.parse.urlsplit(url).scheme == "https", "Invalid identity endpoint")
    url += ("&" if "?" in url else "?") + "audience=sts.amazonaws.com"
    token = request(url, ENV["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])["value"]
    _, payload, _ = token.split(".")
    data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return {key: data[key] for key in (*EXPECTED, "job_workflow_ref")}


def identity():
    # Local decoding is only for diagnostics and preflight. AWS verifies its own token.
    selected = claims()
    for value in selected.values():
        require(isinstance(value, str) and re.fullmatch(r"[\w./:@%-]{1,512}", value),
                "Unexpected identity field")
    if ENV["MODE"] == "inspect-identity":
        print(json.dumps(selected, sort_keys=True))
        return
    workflow = selected["job_workflow_ref"]
    require(ENV["MODE"] == "publish" and selected == {**EXPECTED, "job_workflow_ref": workflow}
            and workflow.startswith(REPO + "/.github/workflows/ecr-publisher.yml@")
            and workflow == ENV["APPROVED_WORKFLOW_REF"], "Unapproved GitHub identity")


def github(path):
    return request("https://api.github.com/repos/" + REPO + "/" + path, ENV["GH_TOKEN"])


def ci():
    sha = ENV["GITHUB_SHA"]
    require(re.fullmatch("[0-9a-f]{40}", sha), "Invalid commit")
    branch = github("branches/main")
    require(branch["protected"] and branch["commit"]["sha"] == sha, "Protected main moved")
    runs = github("actions/workflows/ci.yml/runs?branch=main&event=push&head_sha=" + sha)
    require(runs["total_count"] == 1 and len(runs["workflow_runs"]) == 1, "Missing or ambiguous CI")
    run = runs["workflow_runs"][0]
    require(run["status"] == "completed" and run["conclusion"] == "success"
            and run["event"] == "push" and run["head_branch"] == "main"
            and run["head_sha"] == sha and run["head_repository"]["id"] == 1506927182
            and run["path"] == ".github/workflows/ci.yml", "CI has not passed for this commit")


def command(*args, stdin=None, missing=False):
    result = subprocess.run(args, input=stdin, capture_output=True, timeout=600)
    if missing and result.returncode and b"(ImageNotFoundException)" in result.stderr:
        return None
    require(result.returncode == 0, "Docker or ECR command failed")
    return result.stdout


def account():
    match = re.fullmatch(r"arn:aws:iam::([0-9]{12}):role/pulseai-ecr-publisher", ENV["ROLE_ARN"])
    require(match, "Expected the approved publisher role")
    return match[1]


def tag():
    return "sha-" + ENV["GITHUB_SHA"]


def prepare():
    account()
    for app in APPS:
        name = "pulseai-" + app + ":" + tag()
        image, = json.loads(command("docker", "image", "inspect", name))
        require(image["Os"] == "linux" and image["Architecture"] == "amd64"
                and image["Config"]["Labels"]["org.opencontainers.image.revision"] == ENV["GITHUB_SHA"],
                "Image platform or revision mismatch")
    ci()


def ecr(*args, missing=False):
    return command("aws", "ecr", *args, "--region", REGION, "--no-cli-pager", "--output", "json",
                   missing=missing)


def digest(app):
    raw = ecr("describe-images", "--repository-name", "pulseai-" + app, "--image-ids",
              "imageTag=" + tag(), missing=True)
    if raw is None:
        return None
    item, = json.loads(raw)["imageDetails"]
    value = item["imageDigest"]
    require(re.fullmatch("sha256:[a-f0-9]{64}", value) and tag() in item["imageTags"],
            "Invalid registry response")
    return value


def plan(existing, receipts):
    for app in APPS:
        require((existing[app] or "") == receipts[app],
                "Tag conflict or missing receipt. Reconcile both tags before dispatching again.")
    return [app for app in APPS if not existing[app]]


def push(app, registry):
    source = "pulseai-" + app + ":" + tag()
    target = registry + "/" + source
    command("docker", "tag", source, target)
    result = command("docker", "push", target).decode()
    hashes = set(re.findall(r"\bdigest: (sha256:[a-f0-9]{64})\b", result))
    require(len(hashes) == 1, "Missing or ambiguous push digest")
    expected = hashes.pop()
    for delay in (0, 2, 4, 8):
        time.sleep(delay)
        found = digest(app)
        if found:
            require(found == expected, "Registry digest differs from push")
            return found
    raise Stop("Registry digest not yet visible")


def publish():
    registry = account() + ".dkr.ecr." + REGION + ".amazonaws.com"
    repos = json.loads(ecr("describe-repositories", "--repository-names",
                           "pulseai-backend", "pulseai-frontend"))["repositories"]
    require({r["repositoryUri"] for r in repos} == {registry + "/pulseai-" + a for a in APPS}
            and all(r["imageTagMutability"] == "IMMUTABLE" for r in repos),
            "Registry or immutability mismatch")
    pair = {a: digest(a) for a in APPS}
    pending = plan(pair, {a: ENV[a.upper() + "_RECEIPT"] for a in APPS})
    ci()
    with tempfile.TemporaryDirectory() as folder:
        ENV["DOCKER_CONFIG"] = folder
        if pending:
            command("docker", "login", "--username", "AWS", "--password-stdin", registry,
                    stdin=ecr("get-login-password"))
        for app in pending:
            ci()
            pair[app] = push(app, registry)
            print("Verified receipt", tag(), app, pair[app], flush=True)
    require(pair == {a: digest(a) for a in APPS}, "Release pair changed")
    with open(ENV["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print("### Verified ECR pair", tag(), "linux/amd64", file=summary)
        print("Run", ENV["GITHUB_RUN_ID"], "attempt", ENV["GITHUB_RUN_ATTEMPT"], file=summary)
        for app in APPS:
            print("\n- pulseai-" + app, pair[app], file=summary)


if __name__ == "__main__":
    try:
        {"ci": ci, "identity": identity, "prepare": prepare, "publish": publish}[sys.argv[1]]()
    except Stop as error:
        sys.exit(str(error))
    except Exception:
        sys.exit("Release step failed. Check inputs and service availability. Details suppressed.")
