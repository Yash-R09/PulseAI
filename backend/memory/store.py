"""Local single-user storage. Only structured summaries and approved settings persist."""
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from backend.connectors.github import GitHubConnector

DEFAULT_DB = Path(__file__).resolve().parents[1] / "data/memory/conversations.sqlite3"
PREFERENCES = {"detail": ("concise", "detailed"), "sources": ("compact", "full")}
INTENTS = {"status", "deadline", "owner", "list", "question"}
ENTITY = re.compile(r"(?:[A-Z][A-Z0-9]{0,19}-[0-9]{1,10}|#[1-9][0-9]{0,9}|open issues|milestones|rollout|code freeze|QA decision)")
MAX_ENTITIES = 8


class MemoryStore:
    def __init__(self, repository, session, *, window=6, path=DEFAULT_DB):
        owner, _, name = repository.partition("/")
        self.repository = GitHubConnector(owner, name).repository
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", session):
            raise ValueError("Use a short session label with letters, digits, dots, hyphens or underscores.")
        if type(window) is not int or not 1 <= window <= 50:
            raise ValueError("Window must be between 1 and 50 turns.")
        self.window = window
        self.scope = (self.repository, hashlib.sha256(session.encode()).hexdigest())
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=5)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS turns (
                id INTEGER PRIMARY KEY, repo TEXT, session TEXT, intent TEXT, entities TEXT
            );
            CREATE INDEX IF NOT EXISTS scoped_turns ON turns(repo, session, id);
            CREATE TABLE IF NOT EXISTS preferences (
                repo TEXT, name TEXT, value TEXT, PRIMARY KEY(repo, name)
            );
        """)
        with self.db:
            self._prune()

    def _prune(self):
        self.db.execute("""
            DELETE FROM turns WHERE id IN (
                SELECT id FROM turns WHERE repo=? AND session=?
                ORDER BY id DESC LIMIT -1 OFFSET ?
            )
        """, (*self.scope, self.window))

    def remember(self, intent, entities):
        if (intent not in INTENTS or len(entities) > MAX_ENTITIES
                or any(not ENTITY.fullmatch(e) for e in entities)):
            raise ValueError("Invalid turn summary.")
        with self.db:
            self.db.execute("INSERT INTO turns(repo,session,intent,entities) VALUES(?,?,?,?)",
                            (*self.scope, intent, json.dumps(entities)))
            self._prune()

    def history(self):
        rows = self.db.execute("""
            SELECT intent, entities FROM turns WHERE repo=? AND session=? ORDER BY id DESC LIMIT ?
        """, (*self.scope, self.window))
        return [(intent, json.loads(entities)) for intent, entities in rows][::-1]

    def clear(self):
        with self.db:
            self.db.execute("DELETE FROM turns WHERE repo=? AND session=?", self.scope)

    def preferences(self):
        rows = self.db.execute("SELECT name,value FROM preferences WHERE repo=?", (self.repository,))
        return {k: v for k, v in rows if v in PREFERENCES.get(k, ())}

    def set_preference(self, key, value):
        if value not in PREFERENCES.get(key, ()):
            raise ValueError("Use detail concise|detailed or sources compact|full.")
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO preferences VALUES(?,?,?)",
                            (self.repository, key, value))

    def forget(self, key):
        with self.db:
            return self.db.execute("DELETE FROM preferences WHERE repo=? AND name=?",
                                   (self.repository, key)).rowcount > 0

    def close(self):
        self.db.close()
