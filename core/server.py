"""Local HTTP + WebSocket API (127.0.0.1 only, token-protected) for the APP, bin/lab and the guard hook."""

import asyncio
import hmac
from dataclasses import dataclass
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from core.accounts import Accounts
from core.approvals import Approvals
from core.bus import EventBus
from core.relay import TelegramRelay
from core.sessions import SessionManager


@dataclass
class Ctx:
    token: str
    bus: EventBus
    sessions: SessionManager
    approvals: Approvals
    relay: TelegramRelay | None
    accounts: Accounts


class ApprovalIn(BaseModel):
    session_key: str = ""
    label: str = ""
    command: str = ""
    cwd: str = ""


class Decision(BaseModel):
    ok: bool


class SendIn(BaseModel):
    kind: str = "text"  # text | photo | file
    text: str = ""
    path: str = ""
    caption: str = ""


class MessageIn(BaseModel):
    text: str


class SpecPatch(BaseModel):
    provider: str | None = None
    model: str | None = None
    effort: str | None = None


def create_app(ctx: Ctx) -> FastAPI:
    # Every endpoint is async: they touch asyncio state (futures, queues) that is not thread-safe,
    # and FastAPI would run plain `def` endpoints in a worker thread.
    app = FastAPI(title="Lab Supervisor core")
    # The APP page is loaded from file:// (origin "null"); the token, not the origin, is what protects the API.
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    def auth(request: Request):
        given = request.headers.get("x-lab-token") or request.query_params.get("token") or ""
        if not hmac.compare_digest(given, ctx.token):
            raise HTTPException(401, "bad token")

    def session_or_404(key: str) -> dict:
        if key not in ctx.sessions.specs:
            raise HTTPException(404, f"no session {key}")
        return ctx.sessions.specs[key]

    @app.get("/api/health")
    async def health():
        return {"ok": True}

    @app.get("/api/state", dependencies=[Depends(auth)])
    async def state():
        return {
            "telegram": {"enabled": ctx.relay is not None, "connected": bool(ctx.relay and ctx.relay.connected)},
            "sessions": {k: {**v, "state": ctx.sessions.state.get(k, "idle"), "busy": ctx.sessions.busy(k)}
                         for k, v in ctx.sessions.specs.items()},
            "approvals": ctx.approvals.listing(),
        }

    # ---- accounts / usage (left column) ----
    @app.get("/api/accounts", dependencies=[Depends(auth)])
    async def accounts():
        return ctx.accounts.listing()

    @app.post("/api/accounts/refresh", dependencies=[Depends(auth)])
    async def accounts_refresh():
        return await ctx.accounts.refresh()

    # ---- approvals (guard hook blocks on this call until you answer) ----
    @app.post("/api/approval", dependencies=[Depends(auth)])
    async def approval(body: ApprovalIn):
        ok, via = await ctx.approvals.request(body.model_dump())
        return {"decision": "allow" if ok else "deny", "via": via}

    @app.post("/api/approval/{aid}", dependencies=[Depends(auth)])
    async def decide(aid: str, body: Decision):
        if not ctx.approvals.resolve(aid, body.ok, "app"):
            raise HTTPException(404, "no such pending approval")
        return {"ok": True}

    # ---- Telegram out (bin/lab send / send-photo / send-file) ----
    @app.post("/api/telegram/send", dependencies=[Depends(auth)])
    async def tg_send(body: SendIn):
        if ctx.relay is None:
            raise HTTPException(503, "Telegram 未启用")
        if body.kind == "text":
            await ctx.relay.send_text(body.text)
        else:
            if not Path(body.path).is_file():
                raise HTTPException(400, f"文件不存在：{body.path}")
            await ctx.relay.send_file(body.path, body.caption, as_photo=body.kind == "photo")
        return {"ok": True}

    # ---- sessions ----
    @app.post("/api/sessions/{key}/message", dependencies=[Depends(auth)])
    async def message(key: str, body: MessageIn):
        session_or_404(key)
        ctx.sessions.submit(key, body.text, via="app")
        return {"queued": True}

    @app.post("/api/sessions/{key}/cancel", dependencies=[Depends(auth)])
    async def cancel(key: str):
        session_or_404(key)
        return {"cancelled": ctx.sessions.cancel(key)}

    @app.patch("/api/sessions/{key}", dependencies=[Depends(auth)])
    async def patch(key: str, body: SpecPatch):
        session_or_404(key)
        return ctx.sessions.update(key, **body.model_dump())

    @app.get("/api/sessions/{key}/history", dependencies=[Depends(auth)])
    async def history(key: str, limit: int = 200):
        session_or_404(key)
        return ctx.sessions.history(key, limit)

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        if not hmac.compare_digest(sock.query_params.get("token", ""), ctx.token):
            await sock.close(code=4401)
            return
        await sock.accept()
        q = ctx.bus.subscribe()

        async def pump():
            while True:
                await sock.send_json(await q.get())

        async def until_closed():  # without this the handler never notices the APP went away
            while (await sock.receive())["type"] != "websocket.disconnect":
                pass

        tasks = [asyncio.create_task(pump()), asyncio.create_task(until_closed())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            pass
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)  # a send to a closed socket raises; swallow it
            ctx.bus.unsubscribe(q)

    return app
