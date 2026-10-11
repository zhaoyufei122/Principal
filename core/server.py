"""Local HTTP + WebSocket API (127.0.0.1 only, token-protected) for the APP, bin/lab and the guard hook."""

import asyncio
import hmac
from dataclasses import dataclass
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from core.accounts import Accounts
from core.approvals import Approvals
from core.labs import LabError, Labs, parse_key
from core.providers import catalog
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
    labs: Labs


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


class LabIn(BaseModel):
    name: str
    mode: str = "new"          # new | import
    path: str | None = None
    template: str = "solo"     # solo | lead_review | lead_split
    pi: dict = {}


class RoleIn(BaseModel):
    title: str = ""
    kind: str = "worker"       # worker | reviewer
    duty: str = ""
    provider: str = "claude"
    model: str
    effort: str


class RolePatch(BaseModel):
    title: str | None = None
    duty: str | None = None
    provider: str | None = None
    model: str | None = None
    effort: str | None = None


class AdoptIn(BaseModel):
    session_id: str
    title: str = ""


class LabCmd(BaseModel):
    caller: str
    chain: list[str] = []
    target: str = ""
    text: str = ""
    ticket: str = ""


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

    @app.exception_handler(LabError)
    async def lab_error(_req, exc: LabError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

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
            "sessions": {k: {**v, "state": ctx.sessions.state.get(k, "idle"), "busy": ctx.sessions.busy(k),
                             "turn_started": ctx.sessions.turn_started.get(k)}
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
        if parse_key(key):
            ctx.labs.user_message(key, body.text)  # intervention: top priority, PI is told
        else:
            ctx.sessions.submit(key, body.text, via="app")
        return {"queued": True}

    @app.post("/api/sessions/{key}/cancel", dependencies=[Depends(auth)])
    async def cancel(key: str):
        session_or_404(key)
        return {"cancelled": ctx.sessions.cancel(key)}

    @app.patch("/api/sessions/{key}", dependencies=[Depends(auth)])
    async def patch(key: str, body: SpecPatch):
        session_or_404(key)
        if parsed := parse_key(key):
            ctx.labs.update_role(*parsed, **body.model_dump())  # keeps lab.json in step
            return ctx.sessions.specs[key]
        return ctx.sessions.update(key, **body.model_dump())

    @app.get("/api/sessions/{key}/history", dependencies=[Depends(auth)])
    async def history(key: str, limit: int = 200, session_id: str | None = None):
        session_or_404(key)
        return ctx.sessions.history(key, limit, session_id)

    # ---- labs ----
    @app.get("/api/providers", dependencies=[Depends(auth)])
    async def providers():
        return catalog()

    @app.get("/api/labs", dependencies=[Depends(auth)])
    async def labs():
        return ctx.labs.listing()

    @app.post("/api/labs", dependencies=[Depends(auth)])
    async def lab_create(body: LabIn):
        lab = ctx.labs.create(body.name, body.mode, body.path, body.template, body.pi)
        return next(l for l in ctx.labs.listing() if l["id"] == lab["id"])

    @app.delete("/api/labs/{lab_id}", dependencies=[Depends(auth)])
    async def lab_remove(lab_id: str):
        ctx.labs.remove(lab_id)
        return {"ok": True}

    @app.post("/api/labs/{lab_id}/roles", dependencies=[Depends(auth)])
    async def role_add(lab_id: str, body: RoleIn):
        return ctx.labs.add_role(lab_id, **body.model_dump())

    @app.patch("/api/labs/{lab_id}/roles/{role_id}", dependencies=[Depends(auth)])
    async def role_patch(lab_id: str, role_id: str, body: RolePatch):
        return ctx.labs.update_role(lab_id, role_id, **body.model_dump())

    @app.delete("/api/labs/{lab_id}/roles/{role_id}", dependencies=[Depends(auth)])
    async def role_remove(lab_id: str, role_id: str):
        ctx.labs.remove_role(lab_id, role_id)
        return {"ok": True}

    @app.post("/api/labs/{lab_id}/roles/{role_id}/rotate", dependencies=[Depends(auth)])
    async def role_rotate(lab_id: str, role_id: str):
        ctx.labs.rotate(lab_id, role_id)
        return {"ok": True}

    @app.get("/api/labs/{lab_id}/roles/{role_id}/candidates", dependencies=[Depends(auth)])
    async def role_candidates(lab_id: str, role_id: str):
        return ctx.labs.candidates(lab_id, role_id)

    @app.post("/api/labs/{lab_id}/roles/{role_id}/adopt", dependencies=[Depends(auth)])
    async def role_adopt(lab_id: str, role_id: str, body: AdoptIn):
        ctx.labs.adopt(lab_id, role_id, body.session_id, body.title)
        return {"ok": True}

    @app.get("/api/labs/{lab_id}/transcript", dependencies=[Depends(auth)])
    async def lab_transcript(lab_id: str, limit: int = 200):
        return ctx.labs.transcript(lab_id, limit)

    @app.get("/api/labs/{lab_id}/tasks", dependencies=[Depends(auth)])
    async def lab_tasks(lab_id: str):
        return ctx.labs.tasks(lab_id)

    # ---- `lab` commands run by agents (bin/lab) ----
    @app.post("/api/lab/{cmd}", dependencies=[Depends(auth)])
    async def lab_cmd(cmd: str, body: LabCmd):
        L, c = ctx.labs, body.caller
        if cmd == "ask":
            return await L.ask(c, body.target, body.text, body.chain)
        if cmd == "result":
            return await L.wait(body.ticket)
        if cmd == "assign":
            return L.assign(c, body.target, body.text, body.chain)
        if cmd == "tell":
            return L.tell(c, body.target, body.text)
        if cmd == "report":
            return L.report(c, body.text)
        if cmd == "note":
            return L.note(c, body.text)
        if cmd in ("status", "labs"):
            return L.status(c)
        raise HTTPException(404, f"没有这个命令：lab {cmd}")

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
