"""Fail CI on missing, duplicate, skipped, live or failing regression cases."""
import json
from pathlib import Path
import sys


def check(report):
    if (report["mode"], report["dataset"], report["split"]) != ("offline", "beacon-v1", "cases"):
        raise ValueError("Expected an offline Beacon v1 regression report")
    dataset = Path(__file__).resolve().parents[1] / "evaluations/cases-v1.jsonl"
    expected = [json.loads(line)["id"] for line in dataset.read_text(encoding="utf-8").splitlines()]
    rows = report["cases"]
    if not expected or len(expected) != len(set(expected)):
        raise ValueError("Empty or duplicate regression IDs in dataset")
    if sorted(row["id"] for row in rows) != sorted(expected):
        raise ValueError("Report must cover every regression ID exactly once")
    failed = [row["id"] for row in rows if row["variant"] != "guarded"
              or row["status"] != "passed" or row["failures"] or row["llm_calls"] != 0]
    if failed:
        raise ValueError(f"Required offline checks failed for {failed}")


if __name__ == "__main__":
    check(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
