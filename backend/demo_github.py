import argparse
import json

from backend.connectors.github import GitHubConnector, GitHubError


def main():
    parser = argparse.ArgumentParser(description="Preview GitHub records as JSON.")
    parser.add_argument("repository", metavar="OWNER/REPO")
    parser.add_argument("--pages", type=int, default=1)
    parser.add_argument("--per-page", type=int, default=5)
    args = parser.parse_args()
    owner, _, repo = args.repository.partition("/")
    try:
        github = GitHubConnector(owner, repo, max_pages=args.pages, per_page=args.per_page)
        print(json.dumps({
            "issues": github.fetch_issues(),
            "pull_requests": github.fetch_pull_requests(),
            "milestones": github.fetch_milestones(),
        }, indent=2))
    except (ValueError, GitHubError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
