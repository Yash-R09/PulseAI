"""Loopback-only, single-user HTTP interface for PulseAI."""
import os
from contextlib import asynccontextmanager, closing, contextmanager
from threading import Lock
from time import perf_counter

from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.ingestion.sync import GitHubStore
from backend.mcp.contract import repository
from backend.memory.rewrite import Clarification
from backend.observability import request_window
from backend.memory.service import CREDENTIAL, chat
from backend.memory.store import DEFAULT_DB, MemoryStore
from backend.rag.generator import ENV_FILE, GenerationError
from .schemas import (ChatRequest, ChatResponse, Citation, Error, Health,
                      Preference, PreferenceName, Preferences, Session, Turn)


def contains_secret(text):
    if CREDENTIAL.search(text):
        return True
    local = dotenv_values(ENV_FILE, interpolate=False)
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY", "LANGSMITH_API_KEY"):
        for value in (os.getenv(key), local.get(key)):
            if value and value.strip() and value.strip() in text:
                return True
    return False


def create_app(*, db_path=DEFAULT_DB):
    gate = Lock()

    @asynccontextmanager
    async def lifespan(app):
        app.state.repo = repository()
        app.state.mode = os.getenv("PULSE_TOOL_MODE", "mcp")
        if app.state.mode not in ("direct", "mcp"):
            raise ValueError("PULSE_TOOL_MODE must be direct or mcp.")
        app.state.store = await run_in_threadpool(GitHubStore)
        try:
            yield
        finally:
            await run_in_threadpool(app.state.store.close)

    app = FastAPI(title="PulseAI", lifespan=lifespan,
                  responses={code: {"model": Error} for code in (422, 429, 503)})
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    app.add_middleware(CORSMiddleware,
                       allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["GET", "POST", "PUT", "DELETE"],
                       allow_headers=["Content-Type"])

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc):
        # FastAPI's default validation response can echo sensitive input.
        return JSONResponse({"detail": "Invalid request. Check the fields in /docs."}, 422)

    @contextmanager
    def memory(session=None, *, window=50):
        try:
            # Reads and preference operations must not prune longer CLI sessions.
            with closing(MemoryStore(app.state.repo, session or "preferences",
                                     window=window, path=db_path)) as db:
                yield db
        except HTTPException:
            raise
        except Clarification as exc:
            raise HTTPException(422, str(exc)) from None
        except GenerationError as exc:
            if exc.category == "rate_limit":
                raise HTTPException(429, "Model rate limit reached. Retry later.") from None
            raise HTTPException(503, "Generation unavailable. Check the server configuration.") from None
        except ValueError:
            raise HTTPException(422, "Invalid input. Check length, credentials and preference values.") from None
        except Exception:
            raise HTTPException(503, "Local service unavailable. Check storage and retry.") from None

    @app.get("/health")
    async def health() -> Health:
        return Health(status="ok", repository=app.state.repo, mode=app.state.mode)

    # Plain def routes run in FastAPI's worker pool. Open and close SQLite
    # on that same worker. Serialize turns for the shared local model and store.
    @app.post("/chat", response_model_exclude_unset=True)
    def ask(body: ChatRequest) -> ChatResponse:
        start = perf_counter()
        with request_window(start), gate, memory(body.session_id, window=6) as db:
            if contains_secret(body.question):
                raise HTTPException(422, "Remove credentials before asking a question.")
            resolved, result = chat(db, app.state.store, body.question, app.state.mode)
            evidence = {row["id"]: row for row in result["evidence"]}
            response = ChatResponse(
                trace_id=result["trace_id"], metrics=result["metrics"],
                answer=result["final_answer"], resolved_question=resolved,
                citations=[Citation.model_validate(evidence[key]) for key in result["citations"]],
                trace=result["trace"], retrieval_count=result["retrieval_count"],
                latency_ms=round((perf_counter() - start) * 1000, 2))
            if contains_secret(response.model_dump_json()):
                raise HTTPException(503, "Response withheld because it contains sensitive data.")
            return response

    @app.get("/history/{session_id}")
    def history(session_id: Session) -> list[Turn]:
        with memory(session_id) as db:
            return [Turn(intent=intent, entities=refs) for intent, refs in db.history()]

    @app.delete("/history/{session_id}", status_code=204)
    def clear(session_id: Session):
        with gate, memory(session_id) as db:
            db.clear()

    @app.get("/preferences", response_model_exclude_none=True)
    def preferences() -> Preferences:
        with memory() as db:
            return Preferences(**db.preferences())

    @app.put("/preferences/{name}", response_model_exclude_none=True)
    def save(name: PreferenceName, body: Preference) -> Preferences:
        with memory() as db:
            db.set_preference(name, body.value)
            return Preferences(**db.preferences())

    @app.delete("/preferences/{name}", status_code=204)
    def forget(name: PreferenceName):
        with memory() as db:
            db.forget(name)

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)
