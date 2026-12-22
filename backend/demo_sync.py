"""Run a two-pass fictional sync in a disposable database."""
from contextlib import closing
from tempfile import TemporaryDirectory

from backend.connectors.github import Snapshot, normalize
from backend.ingestion.sync import GitHubStore, sync_snapshot


def issue(number, title, body=""):
    return normalize("issue", {
        "id": number, "number": number, "title": title, "body": body,
        "html_url": f"https://example.org/beacon/issues/{number}", "state": "open",
    })


def main():
    first = [issue(1, "CSV export"), issue(2, "Slow benchmark", "timing " * 100),
             issue(3, "Obsolete checklist")]
    second = [first[0], issue(2, "Benchmark improved"), issue(4, "Review isolation")]
    with TemporaryDirectory() as folder:
        for records in (first, second):
            with closing(GitHubStore(folder)) as store:
                snapshot = Snapshot("fictional/beacon", "issue", records, complete=True)
                print(sync_snapshot(store, snapshot))


if __name__ == "__main__":
    main()
