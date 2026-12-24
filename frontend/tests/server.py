"""Serve the production HTTP routes over loopback with isolated test dependencies."""
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import uvicorn

from backend.api.main import create_app
from backend.agent.graph import Plan


def run():
    os.environ.update(PULSE_MCP_REPOSITORY="Yash-R09/Beacon-Workspace", PULSE_TOOL_MODE="mcp")
    with TemporaryDirectory() as folder, socket.socket() as sock, \
            patch("backend.api.main.GitHubStore") as store, \
            patch("backend.agent.graph.RequestClient") as client, \
            patch("backend.agent.graph.plan_searches", return_value=Plan(missing_evidence=[], calls=[])):
        store.return_value.search.return_value = []
        client.return_value.call.return_value = [{
            "reference": "B-21", "number": 5, "status": "open", "source_type": "issue",
            "origin": "live", "repository": "yash-r09/beacon-workspace", "complete": True,
            "chunk_id": "live5", "url": "https://github.com/Yash-R09/Beacon-Workspace/issues/5",
            "title": "B-21 Resolve slow exports", "retrieved_at": "2026-12-23T00:00:00Z",
        }]
        os.environ.update(PULSE_TRACE_DB=str(Path(folder) / "metrics.db"), PULSE_LANGSMITH_ENABLED="false")
        app = create_app(db_path=Path(folder) / "memory.db")
        if os.getenv("PULSE_TEST_PORT"):
            from fastapi.middleware.cors import CORSMiddleware
            port = int(os.environ["PULSE_TEST_PORT"])
            app.add_middleware(CORSMiddleware, allow_origins=[f"http://127.0.0.1:{port}"],
                               allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type"])
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        def stop():
            sys.stdin.readline()
            server.should_exit = True
        Thread(target=stop, daemon=True).start()
        print("PORT", sock.getsockname()[1], flush=True)
        server.run(sockets=[sock])


if __name__ == "__main__":
    run()
