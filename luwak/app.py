"""An OpenAI-shaped API, so Open WebUI needs no plugin: luwak appears as two models."""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import __version__
from .brain import Brain
from .config import PRIVATE, PUBLIC, from_env

MODELS = {"luwak-public": PUBLIC, "luwak-private": PRIVATE}
USER_HEADER = "x-openwebui-user-email"
WITH_FILES = "### Task:\nRespond to the user query using the provided context"     # how Open WebUI 0.13 wraps a question


class Chat(BaseModel):
    model: str
    messages: list[dict]
    stream: bool = False


def turns(messages: list[dict]) -> list[tuple[str, str]]:
    """What the person wrote and what they got back, newest first."""
    out, answer = [], ""
    for m in reversed(messages):
        c = m.get("content")
        if isinstance(c, list):
            c = "\n".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
        if m.get("role") == "assistant":
            answer = c or ""
        elif m.get("role") == "user":
            out.append(((c or "").strip(), answer))
            answer = ""
    return out


def create_app(brain: Brain | None = None, clock: bool = True) -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    brain = brain or Brain(from_env())
    s = brain.s

    @asynccontextmanager
    async def life(_):
        stop = threading.Event()
        if clock:
            threading.Thread(target=brain.run_clock, args=(stop,), daemon=True).start()
        yield
        stop.set()

    app = FastAPI(title="luwak", version=__version__, lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)

    def _bearer(auth: str | None) -> bytes:
        return (auth or "").removeprefix("Bearer ").encode()

    def full(authorization: str | None = Header(None)):
        if not secrets.compare_digest(_bearer(authorization), s.api_key.encode()):
            raise HTTPException(401)

    def is_owner(request: Request) -> bool:
        # Open WebUI adds this header; only it holds the API key, so nobody else can set it.
        return request.headers.get(USER_HEADER, "").strip().lower() in s.owners

    @app.get("/healthz")
    def healthz():
        return {"ok": all(st.counts()["passages"] >= 0 for st in brain.stores.values()), "version": __version__}

    @app.get("/v1/status", dependencies=[Depends(full)])
    def status():
        return {"sources": brain.status, "index": {t: st.counts() for t, st in brain.stores.items()},
                "private": s.private_on, "house": brain.house is not None}

    @app.get("/v1/models", dependencies=[Depends(full)])
    def models():
        return {"object": "list", "data": [{"id": m, "object": "model", "owned_by": "luwak"}
                                            for m, t in MODELS.items() if t in brain.stores]}

    @app.get("/v1/briefing/spoken")
    def spoken(authorization: str | None = Header(None)):
        # Home Assistant gives up after 25 seconds, so a slow service is named as unchecked before that.
        # Its own key: Home Assistant can hear the counts, and can't ask anything else.
        if not s.speak_key or not secrets.compare_digest(_bearer(authorization), s.speak_key.encode()):
            raise HTTPException(401)
        return {"speech": brain.briefing(seconds=18).spoken()}

    @app.post("/v1/reindex", dependencies=[Depends(full)])
    def reindex():
        return brain.reindex()

    @app.post("/v1/chat/completions", dependencies=[Depends(full)])
    def chat(body: Chat, request: Request):
        tier = MODELS.get(body.model)
        if tier is None:
            raise HTTPException(404, "unknown model")
        (text, _), *before = turns(body.messages) or [("", "")]
        if text.startswith(WITH_FILES):
            answer = ("I only answer from your notes. I can't read files, web results or other knowledge added to a chat, "
                      "so start a new chat without them.")
        elif text.startswith("### Task:"):
            # Open WebUI's own housekeeping (titles, tags, follow-ups) quotes the chat. No model needs to see it.
            answer = "{}"
        elif not is_owner(request):
            # Both models: the public one runs on the owner's own Claude plan, which is for one person.
            answer = "luwak only answers its owner."
        else:
            answer = brain.reply(text, tier, before[:10])
        base = {"id": f"luwak-{secrets.token_hex(6)}", "created": int(time.time()), "model": body.model}
        if not body.stream:
            return {**base, "object": "chat.completion", "choices": [
                {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": answer}}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}

        def events():
            for delta, end in (({"role": "assistant", "content": answer}, None), ({}, "stop")):
                yield "data: " + json.dumps({**base, "object": "chat.completion.chunk", "choices": [
                    {"index": 0, "delta": delta, "finish_reason": end}]}) + "\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(events(), media_type="text/event-stream")

    return app
