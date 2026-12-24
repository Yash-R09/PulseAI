import argparse
import json
from pathlib import Path

from .runner import ROOT, run


def select(split="cases", ids=None, limit=None):
    rows = [json.loads(line) for line in (ROOT / f"{split}-v1.jsonl").read_text().splitlines()]
    if ids:
        if set(ids) - {case["id"] for case in rows}:
            raise ValueError("Unknown case ID for this split")
        rows = [case for case in rows if case["id"] in ids]
    return rows[:limit]


def main():
    parser = argparse.ArgumentParser(description="PulseAI frozen Beacon evaluations")
    parser.add_argument("--mode", choices=["offline", "gemini"], default="offline")
    parser.add_argument("--variant", choices=["traditional", "guarded", "agentic", "compare"], default="guarded")
    parser.add_argument("--split", choices=["cases", "heldout"], default="cases")
    parser.add_argument("--case", action="append", dest="ids")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--max-calls", type=int, default=4)
    parser.add_argument("--interval", type=float, default=15)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1 or args.max_calls < 1 or not 15 <= args.interval <= 3600:
        parser.error("Use positive counts and 15–3600 seconds between provider calls")
    if args.mode == "gemini" and not (args.limit or args.ids):
        parser.error("Select --case or --limit for live evaluation")
    if args.json and args.json.suffix != ".json":
        parser.error("Report must use a .json extension")
    try:
        cases = select(args.split, args.ids, args.limit)
    except ValueError as exc:
        parser.error(str(exc))
    variants = ["traditional", "agentic", "guarded"] if args.variant == "compare" else [args.variant]
    report = run(cases, variants, args.mode, args.max_calls, args.interval)
    report["split"] = args.split
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(report["notice"], "|", report["dataset"], args.split)
    for variant, totals in report["summary"].items():
        print(variant)
        for name, value in totals.items():
            if isinstance(value, dict) and "rate" in value:
                value = f"{value['hits']}/{value['total']}" if value["total"] else "unavailable (0 eligible)"
            print(" ", name, value)
        for row in report["cases"]:
            if row["variant"] == variant and row["status"] == "failed":
                print("  FAIL", row["id"], ", ".join(row["failures"]))
        for reason in sorted({r["failures"][0] for r in report["cases"]
                              if r["variant"] == variant and r["status"] == "skipped"}):
            print("  SKIP", reason)


if __name__ == "__main__":
    main()
