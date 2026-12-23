"""Interactive, repository-scoped local conversation."""
import argparse
from contextlib import closing
import re
import sqlite3

from backend.agent.graph import ask_agent
from backend.ingestion.sync import GitHubStore
from backend.memory.rewrite import rewrite, summarize
from backend.memory.store import MemoryStore
from backend.rag.generator import GenerationError

HELP = """Commands:
  /set detail concise|detailed    /set sources compact|full
  /get NAME   /prefs   /forget NAME
  /history    /clear   /help   /exit"""


def command(memory, line):
    parts = line.split()
    match parts:
        case ["/set", key, value]:
            memory.set_preference(key, value)
            return "Preference saved for this repository."
        case ["/get", key]:
            return memory.preferences().get(key, "Not set.")
        case ["/prefs"]:
            return "\n".join(f"{k} = {v}" for k, v in memory.preferences().items()) or "No preferences."
        case ["/forget", key]:
            return "Preference deleted." if memory.forget(key) else "Not set."
        case ["/history"]:
            return "\n".join(f"{intent}: {', '.join(refs) or '-'}"
                             for intent, refs in memory.history()) or "No saved turns."
        case ["/clear"]:
            memory.clear()
            return "Cleared this session in this repository."
        case _:
            return HELP


def chat(memory, store, question, mode):
    if re.search(r"(?i)gh[pousr]_|github_pat_|AIza|bearer\s|(?:password|token|api[_ -]?key)\s*[:=]|PRIVATE KEY", question):
        raise ValueError("Remove credentials before asking a question.")
    resolved = rewrite(question, memory.history())
    result = ask_agent(resolved, store, memory.repository, mode=mode,
                       detail=memory.preferences().get("detail"))
    memory.remember(*summarize(resolved))
    return resolved, result


def display(result, preferences):
    print(result["final_answer"])
    for row in result["evidence"]:
        if row["id"] in result["citations"]:
            print(f"[{row['id']}] {row['url']}")
            if preferences.get("sources") != "compact":
                print(f"  {row['title']!r} | {row['origin']} | retrieved {row['retrieved_at']}")
                if row.get("synced_at"):
                    print("  synced", row["synced_at"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", metavar="OWNER/REPO")
    parser.add_argument("--session", required=True)
    parser.add_argument("--window", type=int, default=6)
    parser.add_argument("--mode", choices=("direct", "mcp"), default="direct")
    args = parser.parse_args()
    try:
        memory = MemoryStore(args.repository, args.session, window=args.window)
    except ValueError as exc:
        parser.error(str(exc))
    except sqlite3.Error:
        parser.error("Cannot open local memory database.")
    with closing(memory), closing(GitHubStore()) as store:
        print("Questions and retrieved data may go to Gemini. Keep secrets out of chat.")
        print("Local session labels are not authentication. Type /help for controls.")
        while True:
            try:
                line = input("Pulse> ").strip()
                if line in ("/exit", "/quit"):
                    break
                if line.startswith("/"):
                    print(command(memory, line))
                elif line:
                    resolved, result = chat(memory, store, line, args.mode)
                    if resolved != line:
                        print("Resolved question:", resolved)
                    display(result, memory.preferences())
            except (EOFError, KeyboardInterrupt):
                break
            except (ValueError, GenerationError) as exc:
                print(exc)
            except sqlite3.Error:
                print("Local memory operation failed. Check the database and retry.")


if __name__ == "__main__":
    main()
