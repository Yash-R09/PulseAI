"""Optional standalone fixture setup. No GitHub calls in dry-run mode."""
import argparse
import json
import subprocess

REPO = "Yash-R09/Beacon-Workspace"
BASE = f"repos/{REPO}"
FREEZE = "Project Beacon code freeze"
QA = "Project Beacon QA decision"
SHIP = "Project Beacon rollout"
MILESTONES = {
    FREEZE: (12, "Freeze code and submit R1 through R3 test results."),
    QA: (14, "QA approval requires B-17 and B-21 to be closed."),
    SHIP: (15, "Roll out only after QA approval. Otherwise replan on 18 January."),
}
ISSUES = [
    ("R1 Export open milestones as CSV", "Release managers need title, owner and due date sorted by due date.", FREEZE),
    ("R2 Enforce workspace isolation", "Return no records for cross-workspace exports and log an audit event.", FREEZE),
    ("R3 Verify export performance", "Export 5,000 milestones in under 10 seconds in staging.", FREEZE),
    ("B-17 Provision a second staging workspace", "Mira owns provisioning by 8 January 2027. QA must attach a passing R2 audit log check before closure.", QA),
    ("B-21 Resolve slow exports", "The R3 benchmark took 14 seconds. Dev owns query tuning and a repeat benchmark by 11 January 2027.", QA),
    ("Confirm production approval", "Verify QA sign-off on 14 January before the 15 January 2027 planned deployment. Confirm the exact time separately.", SHIP),
]


def api(path, payload=None, pages=False):
    cmd = ["gh", "api", "--hostname", "github.com", path]
    if pages:
        cmd += ["--paginate", "--slurp"]
    if payload is not None:
        cmd += ["--method", "POST", "--input", "-"]
    try:
        result = subprocess.run(cmd, input=json.dumps(payload) if payload else None,
                                capture_output=True, encoding="utf-8")
    except FileNotFoundError:
        raise SystemExit("Install GitHub CLI (gh) first.") from None
    if result.returncode:
        if path == BASE and "HTTP 404" in result.stderr:
            return None
        raise SystemExit(f"GitHub CLI failed for {path}. Check gh auth status and permissions.")
    return json.loads(result.stdout)


def titles(endpoint):
    pages = api(f"{BASE}/{endpoint}?state=all&per_page=100", pages=True)
    return {row["title"].strip().casefold(): row["number"]
            for page in pages for row in page if "pull_request" not in row}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(f"Target {REPO}. Create privately if missing. Existing visibility is unchanged.")
    for title, (day, description) in MILESTONES.items():
        print(f"{day} Jan 2027 (date only) | {title} | {description}")
    for title, body, milestone in ISSUES:
        print(f"{milestone} | {title} | {body}")
    if not args.apply:
        print("Dry run only. No authentication, existence checks or writes.")
        return

    if api("user")["login"].casefold() != "yash-r09":
        raise SystemExit("Authenticate as Yash-R09 with gh auth login.")
    repo = api(BASE)
    if repo:
        if repo["full_name"].casefold() != REPO.casefold():
            raise SystemExit("Unexpected repository redirect.")
        print("Existing visibility:", repo["visibility"])
    if input(f"Type {REPO} to confirm creation of missing items: ").strip() != REPO:
        raise SystemExit("Cancelled.")
    if not repo:
        api("user/repos", {"name": "Beacon-Workspace", "private": True, "has_issues": True})
    milestones = titles("milestones")
    issues = titles("issues")
    for title, (day, description) in MILESTONES.items():
        if title.casefold() not in milestones:
            result = api(f"{BASE}/milestones", {
                "title": title, "description": description,
                # Timestamp encoding for the planned date only.
                "due_on": f"2027-01-{day}T11:30:00Z",
            })
            milestones[title.casefold()] = result["number"]
            print("Created", title)
    for title, body, milestone in ISSUES:
        if title.casefold() not in issues:
            api(f"{BASE}/issues", {"title": title, "body": body,
                                   "milestone": milestones[milestone.casefold()]})
            print("Created", title)


if __name__ == "__main__":
    main()
