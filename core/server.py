"""Local HTTP + WebSocket API (127.0.0.1 only, token-protected) for the APP, bin/lab and the guard hook."""

import asyncio
import hmac
import os
import re
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from core import sandbox
from core.accounts import Accounts
from core.agents import principal_mcp
from core.approvals import Approvals
from core.config import DATA
from core.commands import Commands
from core.console import Consoles
from core.runs import Runs
from core.update import Updates
from core.labs import LabError, Labs, parse_key
from core.providers import catalog
from core.bus import EventBus
from core.relay import Relay
from core.sessions import SessionManager


@dataclass
class Ctx:
    token: str
    bus: EventBus
    sessions: SessionManager
    approvals: Approvals
    relay: Relay
    accounts: Accounts
    labs: Labs
    consoles: Consoles
    runs: Runs
    commands: Commands
    updates: Updates
    resources: object = None  # core.resources.Resources
    shells: object = None     # core.shells.Shells: your own terminal on a robot
    attention: object = None  # core.attention.Attention: what waits for you
    health: object = None     # core.health.Health: whether each vendor's CLI still takes what Principal passes
    models: object = None     # core.providers.Models: keeps the model lists fresh


class ApprovalIn(BaseModel):
    session_key: str = ""
    label: str = ""
    command: str = ""
    cwd: str = ""
    why: str = ""
    timeout: int = 600


class Decision(BaseModel):
    ok: bool


class AttentionIn(BaseModel):
    action: str        # answer | retry | dismiss
    text: str = ""     # answer: your words


class SendIn(BaseModel):
    kind: str = "text"  # text | photo | file
    text: str = ""
    path: str = ""
    caption: str = ""
    caller: str = ""    # the session that ran `lab send`: what went out shows in its conversation too


class MessageIn(BaseModel):
    text: str = ""
    attachments: list[str] = []  # paths returned by /api/upload


INBOX = DATA / "inbox"
UPLOAD_MAX = 50 * 1024 * 1024


def with_attachments(text: str, paths: list[str]) -> str:
    """Same wording as files sent from Telegram, so agents and the history view treat both alike."""
    lines = [f"[附件已保存：{p}]" for p in paths]
    return "\n".join([text.strip()] + lines if text.strip() else lines)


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
    session_id: str | None = None  # carry on a session already in the lab's folder
    session_title: str = ""


class RolePatch(BaseModel):
    title: str | None = None
    duty: str | None = None
    provider: str | None = None
    model: str | None = None
    effort: str | None = None


class RotateIn(BaseModel):
    handoff: bool = True       # the current person writes a handover for the next


class SwitchIn(BaseModel):
    provider: str
    model: str
    effort: str
    handoff: bool = True       # let the current one write a summary for its successor first


class OrderIn(BaseModel):
    ids: list[str]


class SettingsIn(BaseModel):
    telegram_token: str | None = None
    telegram_chat_id: str | int | None = None
    telegram_off: bool = False
    feishu_app_id: str | None = None
    feishu_app_secret: str | None = None
    feishu_off: bool = False
    feishu_unbind: bool = False
    deepseek_key: str | None = None
    deepseek_off: bool = False
    proxy: str | None = None
    proxy_start_cmd: str | None = None
    labs_root: str | None = None


class ConsoleIn(BaseModel):
    on: bool


class VerdictIn(BaseModel):
    text: str = ""
    target: str = ""
    revision: str = ""


class SuspensionIn(BaseModel):
    suspended: bool


class ProtectIn(BaseModel):
    path: str
    on: bool = True


class UndoIn(BaseModel):
    lab: str
    before: str
    after: str
    paths: list[str] | None = None


class HookIn(BaseModel):
    key: str
    cid: str
    data: dict




class AdoptIn(BaseModel):
    session_id: str
    title: str = ""


class LabCmd(BaseModel):
    caller: str
    chain: list[str] = []
    target: str = ""
    text: str = ""
    ticket: str = ""
    cwd: str = ""       # lab run: where the agent was
    name: str = ""      # lab run: a short name
    run: int = 0        # lab run-log / run-stop
    lines: int = 60
    check: str = ""     # lab assign --check: what the result must satisfy
    heavy: bool = False # lab res use --heavy: training that fills the machine
    options: list[str] = []  # lab report --option: what you may pick from
    path: str = ""      # lab res get / put
    dest: str = ""


class CodexLabCall(BaseModel):
    caller: str
    tool: str
    arguments: dict


def create_app(ctx: Ctx) -> FastAPI:
    # Every endpoint is async: they touch asyncio state (futures, queues) that is not thread-safe,
    # and FastAPI would run plain `def` endpoints in a worker thread.
    app = FastAPI(title="Principal core")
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
            "channels": {"telegram": {"label": "Telegram", "connected": True}} if os.environ.get("PRINCIPAL_DEMO")
                        else ctx.relay.status(),  # demo: for screenshots
            "sessions": {k: {**v, "state": ctx.sessions.state.get(k, "idle"), "busy": ctx.sessions.busy(k),
                             "turn_started": ctx.sessions.turn_started.get(k),
                             "by": ctx.sessions.external_by.get(k), "console": ctx.consoles.info(k)}
                         for k, v in ctx.sessions.specs.items()},
            "approvals": ctx.approvals.listing(),
            "attention": ctx.attention.listing() if ctx.attention else [],
            "live": ctx.sessions.live(),  # the turns running now, as far as they have got (core/live.py)
            "clis": ctx.health.state if ctx.health else [],
            "sandbox": sandbox.check(),  # whether read-only roles run under the system sandbox here (core/sandbox.py)
            "seq": ctx.bus.seq, "boot": ctx.bus.boot,  # events after this one are news to whoever reads this
        }

    # ---- resources: the company's equipment (core/resources.py) ----
    @app.get("/api/resources", dependencies=[Depends(auth)])
    async def resources_list():
        from core.resources import KINDS, ssh_keys
        return {"resources": ctx.resources.listing(), "kinds": KINDS, "keys": ssh_keys()}

    @app.post("/api/resources", dependencies=[Depends(auth)])
    async def resources_save(body: dict):
        return ctx.resources.save(body)

    @app.post("/api/robots", dependencies=[Depends(auth)])
    async def robots_save(body: dict):
        """Add a robot with its keeper, or give an existing one (body.id) a keeper or new settings."""
        return ctx.resources.add_robot(body)

    @app.delete("/api/resources/{rid}", dependencies=[Depends(auth)])
    async def resources_remove(rid: str):
        ctx.resources.remove(rid)
        return {"ok": True}

    @app.post("/api/resources/check", dependencies=[Depends(auth)])
    async def resources_check(rid: str | None = None):
        await ctx.resources.check(rid)
        return {"resources": ctx.resources.listing()}

    @app.post("/api/resources/{rid}/release", dependencies=[Depends(auth)])
    async def resources_release(rid: str, lease: str | None = None):
        """Take back one use (`lease`), or every use of it."""
        return ctx.resources.done("", rid, by_you=True, lease=lease)

    @app.get("/api/resources/{rid}/history", dependencies=[Depends(auth)])
    async def resources_history(rid: str):
        return ctx.resources.history(rid)

    # ---- updates and feedback through GitHub (core/update.py) ----
    @app.get("/api/update", dependencies=[Depends(auth)])
    async def update_info(force: bool = False):
        return await ctx.updates.check(force=force)

    @app.post("/api/update/apply", dependencies=[Depends(auth)])
    async def update_apply():
        return await ctx.updates.apply()

    @app.get("/api/about", dependencies=[Depends(auth)])
    async def about():
        return await ctx.updates.about()

    # ---- settings (core/settings.py): first run and later; take effect after a restart ----
    @app.get("/api/settings", dependencies=[Depends(auth)])
    async def settings_get():
        from core import settings
        return settings.view()

    @app.post("/api/settings", dependencies=[Depends(auth)])
    async def settings_save(body: SettingsIn):
        from core import settings
        try:
            view = await asyncio.to_thread(settings.save, body.model_dump(exclude_none=True))  # may ask Feishu
        except ValueError as e:
            raise HTTPException(400, str(e))
        ctx.labs.root = Path(view["labs_root"]).expanduser()  # this one needs no restart: new labs go there now
        return view

    # ---- accounts / usage (left column) ----
    @app.get("/api/accounts", dependencies=[Depends(auth)])
    async def accounts():
        return ctx.accounts.listing()

    @app.post("/api/accounts/refresh", dependencies=[Depends(auth)])
    async def accounts_refresh(force: bool = False):
        if force and ctx.models:  # the button asks for new models as well; they arrive by an event of their own
            ctx.models.asked = asyncio.create_task(ctx.models.refresh(force=True))
        return await ctx.accounts.refresh(force=force)  # force only from the refresh button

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

    # ---- what waits for you besides approvals: questions, failed turns (core/attention.py) ----
    @app.post("/api/attention/{aid}", dependencies=[Depends(auth)])
    async def attention_act(aid: str, body: AttentionIn):
        A = ctx.attention
        try:
            if body.action == "answer":
                A.answer(aid, body.text)
            elif body.action == "retry":
                item = A.get(aid)
                if item and item.get("task") is not None and item.get("lab"):
                    ctx.labs.resend(item["lab"], item["task"])
                else:
                    A.retry(aid)
            elif body.action == "dismiss":
                A.dismiss(aid)
            else:
                raise HTTPException(400, "没有这个操作")
        except KeyError:
            raise HTTPException(404, "这件事已经处理过了")
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    # ---- to your chat app (bin/lab send / send-photo / send-file) ----
    @app.post("/api/channels/send", dependencies=[Depends(auth)])
    async def channel_send(body: SendIn):
        if not ctx.relay.channels:
            raise HTTPException(503, "没有开 Telegram 或飞书（在 APP 的设置里填）")
        if body.kind != "text" and not Path(body.path).is_file():
            raise HTTPException(400, f"文件不存在：{body.path}")
        try:
            if body.kind == "text":
                where = await ctx.relay.send_text(body.text)
            else:
                where = await ctx.relay.send_file(body.path, body.caption, as_photo=body.kind == "photo")
        except Exception as e:
            raise HTTPException(502, f"没发出去：{e}")
        if body.caller in ctx.sessions.specs:
            if body.kind == "text":
                text = body.text
            else:  # a copy: the original is often overwritten (the camera's snapshot.jpg is reused every time)
                src = Path(body.path)
                copy = INBOX / f"{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(2)}_{src.name}"
                INBOX.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(shutil.copy2, src, copy)
                text = with_attachments(body.caption, [str(copy)])
            ctx.sessions.record_sent(body.caller, text, where)
        return {"ok": True, "to": where}

    # ---- sessions ----
    @app.post("/api/sessions/{key}/message", dependencies=[Depends(auth)])
    async def message(key: str, body: MessageIn):
        session_or_404(key)
        text = with_attachments(body.text, [p for p in body.attachments if _in_inbox(p)])
        if not text.strip():
            raise HTTPException(400, "空消息")
        if parse_key(key):
            ctx.labs.user_message(key, text)  # intervention: top priority, PI is told
            if ctx.attention:
                ctx.attention.told(key)       # writing to it yourself answers what it asked you
        else:
            ctx.sessions.submit(key, text, via="app")
        return {"queued": True}

    # ---- attachments: pasted screenshots, dropped files (raw body; the name rides in the query) ----
    def _in_inbox(path: str) -> bool:
        try:
            return Path(path).resolve().is_relative_to(INBOX.resolve()) and Path(path).is_file()
        except (OSError, ValueError):
            return False

    @app.post("/api/upload", dependencies=[Depends(auth)])
    async def upload(request: Request, name: str = "file"):
        data = await request.body()
        if not data:
            raise HTTPException(400, "空文件")
        if len(data) > UPLOAD_MAX:
            raise HTTPException(413, "文件超过 50 MB")
        safe = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "_", Path(name).name).strip("._") or "file"
        INBOX.mkdir(parents=True, exist_ok=True)
        dest = INBOX / f"{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(2)}_{safe}"
        dest.write_bytes(data)
        return {"path": str(dest), "name": safe, "size": len(data)}

    @app.get("/api/file", dependencies=[Depends(auth)])
    async def file(path: str):
        """Only files in data/inbox (what you and Telegram sent) are served to the page."""
        if not _in_inbox(path):
            raise HTTPException(404, "not found")
        return FileResponse(path)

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

    @app.post("/api/sessions/{key}/switch", dependencies=[Depends(auth)])
    async def switch(key: str, body: SwitchIn):
        """Change vendor (a new session, since context cannot move between CLIs), optionally with a handoff."""
        spec = session_or_404(key)
        old = f"{spec.get('provider')} · {spec.get('model')}"
        summary = None
        if body.handoff and body.provider != spec.get("provider"):
            summary = await ctx.sessions.handover(key, f"另一个模型（{body.provider} · {body.model}）")
        if parsed := parse_key(key):
            ctx.labs.update_role(*parsed, provider=body.provider, model=body.model, effort=body.effort)
        else:
            ctx.sessions.update(key, provider=body.provider, model=body.model, effort=body.effort)
        if summary:
            ctx.sessions.add_note(key, f"你接替了上一任（{old}）。它留给你的交接摘要：\n{summary}")
        return {"ok": True, "handoff": bool(summary)}

    # ---- checkpoints (core/checkpoints.py): undo what a turn changed ----
    @app.post("/api/checkpoints/undo", dependencies=[Depends(auth)])
    async def checkpoint_undo(body: UndoIn):
        from core.checkpoints import CheckpointError
        try:
            r = await ctx.sessions.checkpoints.undo(body.lab, body.before, body.after, body.paths)
        except CheckpointError as e:
            raise HTTPException(400, f"撤销失败：{e}")
        lab = ctx.labs.get(body.lab)
        ctx.labs.log(lab, {"kind": "system", "text": f"你撤销了 {len(r['undone'])} 个文件的改动"
                                                     + (f"，{len(r['kept'])} 个之后又被改过，没动" if r["kept"] else "")})
        return r

    # ---- slash commands typed in the chat box (core/commands.py) ----
    @app.get("/api/sessions/{key}/commands", dependencies=[Depends(auth)])
    async def commands(key: str):
        session_or_404(key)
        return await ctx.commands.listing(key)

    @app.post("/api/sessions/{key}/command", dependencies=[Depends(auth)])
    async def command(key: str, body: MessageIn):
        session_or_404(key)
        if not body.text.strip().startswith("/"):
            raise HTTPException(400, "命令以 / 开头")
        return await ctx.commands.run(key, body.text)

    # ---- always-on terminals (core/console.py) ----
    @app.post("/api/sessions/{key}/console", dependencies=[Depends(auth)])
    async def console_toggle(key: str, body: ConsoleIn):
        """Keep this role's terminal open (on), or go back to one CLI call per message (off, once idle)."""
        session_or_404(key)
        ctx.sessions.update(key, console=body.on)
        if body.on:
            ctx.consoles.notes.pop(key, None)
            ctx.consoles.starting[key] = asyncio.create_task(ctx.consoles.ensure(key, force=True))
        ctx.consoles.publish(key)
        return ctx.consoles.info(key)

    @app.post("/api/console/hook", dependencies=[Depends(auth)])
    async def console_hook(body: HookIn):
        return {"output": await ctx.consoles.on_hook(body.key, body.cid, body.data)}

    @app.websocket("/ws/console/{key}")
    async def console_ws(sock: WebSocket, key: str):
        if not hmac.compare_digest(sock.query_params.get("token", ""), ctx.token) or key not in ctx.sessions.specs:
            await sock.close(code=4401)
            return
        await sock.accept()
        await ctx.consoles.attach(key, sock)

    @app.websocket("/ws/shell/{rid}")
    async def shell_ws(sock: WebSocket, rid: str):
        """直连: your own shell on a robot (core/shells.py)."""
        if (not hmac.compare_digest(sock.query_params.get("token", ""), ctx.token) or ctx.shells is None
                or not any(r["id"] == rid for r in ctx.resources.items)):
            await sock.close(code=4401)
            return
        await sock.accept()
        await ctx.shells.attach(rid, sock)

    @app.get("/api/sessions/{key}/history", dependencies=[Depends(auth)])
    async def history(key: str, limit: int = 120, session_id: str | None = None, before: float | None = None,
                      after: float | None = None):
        """A page of the conversation: the newest rows, those before a time, or all from a time on."""
        session_or_404(key)
        return await asyncio.to_thread(ctx.sessions.page, key, max(1, min(limit, 2000)), session_id, before, after)

    # ---- labs ----
    @app.get("/api/providers", dependencies=[Depends(auth)])
    async def providers():
        return catalog()

    @app.get("/api/labs", dependencies=[Depends(auth)])
    async def labs():
        return ctx.labs.listing()

    @app.get("/api/labs/templates", dependencies=[Depends(auth)])
    async def lab_templates(provider: str = "claude", model: str = ""):
        """Who each template would start with on this computer, for the PI given (shown before a lab is made)."""
        from core.labs import TEMPLATES
        pi = {"provider": provider, "model": model}
        return {t: await asyncio.to_thread(ctx.labs.team, t, pi) for t in TEMPLATES}

    @app.post("/api/labs", dependencies=[Depends(auth)])
    async def lab_create(body: LabIn):
        lab = ctx.labs.create(body.name, body.mode, body.path, body.template, body.pi)
        return next(l for l in ctx.labs.listing() if l["id"] == lab["id"])

    @app.post("/api/labs/order", dependencies=[Depends(auth)])
    async def lab_order(body: OrderIn):
        ctx.labs.reorder(body.ids)
        return {"ok": True}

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

    @app.post("/api/labs/{lab_id}/roles/{role_id}/suspension", dependencies=[Depends(auth)])
    async def role_suspend(lab_id: str, role_id: str, body: SuspensionIn):
        ctx.labs.set_suspended(lab_id, role_id, body.suspended)
        return {"ok": True}

    @app.post("/api/labs/{lab_id}/roles/{role_id}/rotate", dependencies=[Depends(auth)])
    async def role_rotate(lab_id: str, role_id: str, body: RotateIn | None = None):
        return await replace_person(f"lab:{lab_id}:{role_id}", body.handoff if body else True)

    async def replace_person(key: str, handoff: bool) -> dict:
        """A new person in the role (a new session), after a handover from the current one unless you skip it."""
        session_or_404(key)
        r = await ctx.sessions.replace(key, handoff)
        if parsed := parse_key(key):
            lab, role = ctx.labs.get(parsed[0]), ctx.labs.role(ctx.labs.get(parsed[0]), parsed[1])
            ctx.labs.log(lab, {"kind": "system", "text": f"{role['title']} 换了一位新人（第 {r['tenure']} 任）"
                                                         + ("，前任写了交接" if r["handoff"] else "")})
        return {"ok": True, **r}

    @app.post("/api/sessions/{key}/rotate", dependencies=[Depends(auth)])
    async def session_rotate(key: str, body: RotateIn):
        return await replace_person(key, body.handoff)

    @app.get("/api/labs/{lab_id}/sessions/{provider}", dependencies=[Depends(auth)])
    async def lab_sessions(lab_id: str, provider: str):
        return await asyncio.to_thread(ctx.labs.sessions_in, lab_id, provider)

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

    @app.get("/api/labs/{lab_id}/runs", dependencies=[Depends(auth)])
    async def lab_runs(lab_id: str):
        return ctx.runs.listing(lab_id)

    @app.get("/api/labs/{lab_id}/runs/{rid}/log", dependencies=[Depends(auth)])
    async def lab_run_log(lab_id: str, rid: int, lines: int = 200):
        return {"text": ctx.runs.log_tail(lab_id, rid, lines)}

    @app.post("/api/labs/{lab_id}/runs/{rid}/stop", dependencies=[Depends(auth)])
    async def lab_run_stop(lab_id: str, rid: int):
        return ctx.runs.stop(lab_id, rid, "你")

    @app.get("/api/labs/{lab_id}/tasks", dependencies=[Depends(auth)])
    async def lab_tasks(lab_id: str):
        return ctx.labs.tasks_view(lab_id)

    @app.post("/api/labs/{lab_id}/tasks/{tid}/{verdict}", dependencies=[Depends(auth)])
    async def lab_task_verdict(lab_id: str, tid: int, verdict: str, body: VerdictIn):
        if verdict == "accept":
            return ctx.labs.accept("user", lab_id, tid, body.text)
        if verdict == "reject":
            return ctx.labs.reject("user", lab_id, tid, body.text)
        if verdict == "resend":
            ctx.labs.resend(lab_id, tid)
            return {"text": f"任务 #{tid} 已重新派发。"}
        if verdict in ("archive", "transfer", "pause", "resume", "remind", "handover", "check"):
            return ctx.labs.manage(lab_id, tid, verdict, body.revision, body.target, body.text)
        raise HTTPException(404, "没有这个任务操作")

    @app.post("/api/labs/{lab_id}/protect", dependencies=[Depends(auth)])
    async def lab_protect(lab_id: str, body: ProtectIn):
        return await (ctx.labs.protect.add if body.on else ctx.labs.protect.remove)(lab_id, body.path)

    # ---- Codex's stdio server. Recheck the role against the live roster on every call. ----
    @app.post("/api/codex/lab", dependencies=[Depends(auth)])
    async def codex_lab(call: CodexLabCall):
        L, c = ctx.labs, call.caller
        spec = session_or_404(c)
        if spec.get("provider") != "codex":
            raise LabError("岗位已更换，请使用当前会话。")
        lab, _ = L._who(c)
        access = principal_mcp.access(c, spec.get("permission"))
        try:
            principal_mcp.validate(principal_mcp.tools_for(access), call.tool, call.arguments)
        except ValueError as exc:
            raise LabError(str(exc)) from None
        cmd = call.tool.removeprefix("lab_")
        body = LabCmd(caller=c, **call.arguments)
        if cmd in ("assign", "ask", "tell", "accept", "reject"):
            target_lab, _, ref = body.target.strip().rpartition("/")
            if lab is None:
                if not target_lab:
                    raise LabError("秘书请指定实验室 ID 和岗位或任务编号。")
                lab = L.get(target_lab)
            elif target_lab and target_lab != lab["id"]:
                raise LabError("请通过秘书联系其他实验室。")
            if cmd in ("assign", "ask", "tell"):
                L.role(lab, ref)  # no fallback to another lab or to a device
            elif not re.fullmatch(r"#?[0-9]{1,12}", ref):
                raise LabError("请填写任务编号。")
            body.target = f"{lab['id']}/{ref}"
        if cmd == "ask":
            return await L.ask(c, body.target, body.text, list(ctx.sessions.running_chain.get(c, ())), short=True)
        if cmd == "result":
            return await L.wait(body.ticket, c, short=True)
        return await lab_cmd(cmd, body)

    # ---- `lab` commands run by agents (bin/lab) ----
    @app.post("/api/lab/{cmd}", dependencies=[Depends(auth)])
    async def lab_cmd(cmd: str, body: LabCmd):
        L, c = ctx.labs, body.caller
        if not body.chain and c in ctx.sessions.running_chain:  # always-on terminals have no per-turn environment
            body.chain = [*ctx.sessions.running_chain[c], c]
        if cmd == "ask":
            return await L.ask(c, body.target, body.text, body.chain)
        if cmd == "result":
            return await L.wait(body.ticket, c)
        if cmd == "assign":
            return L.assign(c, body.target, body.text, body.chain, body.check)
        if cmd in ("accept", "reject"):  # target: <编号>, or <实验室>/<编号> for the secretary
            lab_part, _, num = body.target.rpartition("/")
            lab_id = lab_part if lab_part in L.labs else next(
                (l["id"] for l in L.labs.values() if lab_part == l["name"]), lab_part or None)
            if not num.lstrip("#").isdigit():
                raise HTTPException(400, f"用法：lab {cmd} <任务编号>")
            return (L.accept if cmd == "accept" else L.reject)(c, lab_id, int(num.lstrip("#")), body.text)
        if cmd == "tell":
            return L.tell(c, body.target, body.text)
        if cmd == "report":
            return L.report(c, body.text, body.options)
        if cmd == "run":
            return await ctx.runs.start(c, body.text, body.cwd, body.name)
        if cmd == "runs":
            return ctx.runs.summary(c)
        if cmd == "run-log":
            return {"text": ctx.runs.log_tail(ctx.runs.lab_of(c)["id"], body.run, body.lines) or "（还没有输出）"}
        if cmd == "run-stop":
            return ctx.runs.stop(ctx.runs.lab_of(c)["id"], body.run, L._title(c))
        if cmd == "note":
            return L.note(c, body.text)
        if cmd in ("status", "labs"):
            return await asyncio.to_thread(L.status, c)  # reads each role's history; a big one takes a moment
        if cmd.startswith("res"):  # lab res ...: the company's equipment (core/resources.py)
            R, what = ctx.resources, cmd[4:]
            if what == "":
                return {"text": R.summary()}
            if what == "use":
                return R.use(c, body.target, body.text or "未说明", body.heavy)
            if what == "done":
                return R.done(c, body.target)
            if what == "run":
                return await R.run_cmd(c, body.target, body.text, body.lines if body.lines != 60 else 120)
            if what in ("get", "put"):
                return await R.copy(c, body.target, body.path, body.dest, up=what == "put")
            if what == "photo":
                return await R.photo(c, body.target)
            if what == "priority":
                return R.set_priority(c, body.target, body.text)
        raise HTTPException(404, f"没有这个命令：lab {cmd}")

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        if not hmac.compare_digest(sock.query_params.get("token", ""), ctx.token):
            await sock.close(code=4401)
            return
        await sock.accept()
        q = ctx.bus.subscribe(private=False)
        # An APP that was away for a moment gets what it missed; one that was away too long, or knew another run
        # of core, is told to load everything again.
        since, missed = sock.query_params.get("since", ""), None
        if sock.query_params.get("boot") == ctx.bus.boot and since.isdigit():
            missed = ctx.bus.since(int(since))
        hello = {"type": "hello", "boot": ctx.bus.boot, "seq": ctx.bus.seq, "resync": missed is None}

        async def pump():
            await sock.send_json(hello)
            for event in missed or []:
                await sock.send_json(event)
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
