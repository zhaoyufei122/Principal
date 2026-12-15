"""Persistent agent sessions: one queue per session, one turn at a time."""

import asyncio
import inspect
import json
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from core.agents.base import Adapter, TurnResult
from core.agents.deepseek import upgrade as upgrade_model
from core.agents.kimi import upgrade as upgrade_kimi
from core.bus import EventBus
from core.config import DATA, read_json, write_json
from core.history import busy_elsewhere, driven_by, native, native_path
from core.live import LiveTurn
from core.task_review import quota_error

log = logging.getLogger("sessions")

SPECS_PATH = DATA / "sessions.json"
TRANSCRIPTS = DATA / "transcripts"
USAGE_DIR = DATA / "usage"
OWED_PATH = DATA / "owed.json"  # the roles this run of core still owes a turn (SessionManager._owe)

VIA_LABEL = {"telegram": "Telegram", "feishu": "飞书", "app": "APP"}
INTERJECT = {"app", "telegram", "feishu"}  # messages from you go into a running turn; other roles' wait their turn

# Errors that mean the network or the vendor hiccupped, not that the request was wrong: worth retrying.
TRANSIENT = re.compile(r"EOF\b|ECONNRESET|ECONNREFUSED|ETIMEDOUT|Connection (dropped|reset|refused|closed|aborted|error)"
                       r"|connection reset|Server disconnected|socket hang up|timed? ?out|overloaded|Eligibility check failed"
                       r"|\b(429|500|502|503|504|529)\b|network|getaddrinfo|TLS handshake", re.I)
RETRY_WAIT = [10, 30]  # seconds before the 1st and 2nd retry
CONTINUE = "[系统 · 网络恢复] 上一轮因为网络中断没有做完。请检查刚才哪些已经完成，从中断处继续，不要重复已经做过的操作。"
VENDOR = {"claude": "Anthropic", "codex": "OpenAI", "agy": "Google", "deepseek": "DeepSeek", "kimi": "Kimi"}
# A session is a person in a role: a new session is a new person, who never saw the old one's conversation
HANDOFF = ("你马上要离开这个岗位，接下来由{to}接替你的工作，它看不到我们之前的对话。"
           "请写一份交接摘要，不超过 15 条：用户是谁、在做哪些事、还没完成的待办、和用户的约定与偏好、需要注意的风险。"
           "只输出摘要本身。")


@dataclass
class Item:
    text: str
    via: str                  # telegram | feishu | app | lab
    label: str | None = None  # e.g. "DOA · PI 上报" for via=lab
    chain: tuple[str, ...] = ()  # sessions waiting (lab ask) on this turn, to refuse ask-back deadlocks
    notify: bool = False      # send this turn's reply to your chat app even though it did not come from there
    typed: str = ""           # an interjection: typed into the running turn (its id in the terminal), see Consoles.inject
    task: int | None = None   # the lab task this message hands over (so a restart knows which task was cut off)
    ts: float = field(default_factory=time.time)
    future: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())

    def as_prompt(self) -> str:
        tag = self.label or VIA_LABEL.get(self.via, self.via)
        return f"[{tag} · {time.strftime('%m-%d %H:%M', time.localtime(self.ts))}]\n{self.text}"


TurnHook = Callable[[str, list[Item], TurnResult], Awaitable[None] | None]


def _safe(key: str) -> str:
    return re.sub(r"[^\w.-]", "_", key)


class SessionManager:
    def __init__(self, bus: EventBus, adapters: dict[str, Adapter]):
        self.bus = bus
        self.adapters = adapters
        self.specs: dict[str, dict] = read_json(SPECS_PATH, {})
        # a retired DeepSeek model name, a Kimi session migrated from the legacy CLI (see core/agents)
        if sum(upgrade_model(s) + upgrade_kimi(s) for s in self.specs.values()):
            self._save()
        self.queues: dict[str, list[Item]] = {}
        self.injected: dict[str, list[Item]] = {}       # interjections typed into the running turn
        self.wake: dict[str, asyncio.Event] = {}
        self.workers: dict[str, asyncio.Task] = {}
        self.procs: dict[str, asyncio.subprocess.Process] = {}
        self.state: dict[str, str] = {}
        self.cancelled: set[str] = set()
        # system notices prepended to the next turn live in spec["notes"], so a restart does not lose them
        self.running_chain: dict[str, tuple[str, ...]] = {}
        self.turn_started: dict[str, float] = {}         # when the running turn began (APP de-duplicates live vs file)
        self.brief_for: Callable[[str], str | None] = lambda key: None  # role briefing for a fresh session
        self.on_turn: list[TurnHook] = []                 # called after every turn (relay, labs)
        self.on_external: list[Callable[[str, bool, str], None]] = []  # a turn from outside began / ended (labs)
        self.network_check: Callable[[], None] = lambda: None  # set by main: restart the proxy if it is down
        self.external: dict[str, bool] = {}   # a turn is running outside Principal (you, in a terminal)
        self.external_by: dict[str, str] = {} # terminal (you) | auto (a scheduled task in an always-on terminal)
        self.consoles = None                  # core.console.Consoles: always-on terminals, set in main
        self.checkpoints = None               # core.checkpoints.Checkpoints: what each turn changed, set in main
        self.attention = None                 # core.attention.Attention: what waits for you, set in main
        self.lives: dict[str, LiveTurn] = {}  # the turn each working role is in, as the APP draws it (core/live.py)
        self._ops: dict[str, list[dict]] = {}  # changes to it not sent yet: streamed words go out together
        self._flush: dict[str, asyncio.TimerHandle] = {}
        self._own: dict[str, dict] = {}       # transcript file -> {"size", "rows"}: read once, then only what was added
        self._found: dict[str, tuple[str, str]] = {}  # an old session's (vendor, folder), found by looking (_where)
        # What the last run of core still owed when it ended (you quit the APP while roles worked, or it crashed):
        # role -> {"since", "tasks", "asked"}. main hands it to Labs.reconcile, which tells you whose work was cut off.
        self.cut_off: dict[str, dict] = read_json(OWED_PATH, {})
        self.batches: dict[str, list[Item]] = {}  # the messages each running turn is answering
        self._owed: dict[str, dict] = dict(self.cut_off)
        self.stopping = False
        self._hist_lock = threading.Lock()    # history is read in a thread; the parsers' caches are not thread-safe
        self._sigs: dict[str, tuple] = {}
        self._paths: dict[tuple, object] = {}
        self._turn_end: dict[str, float] = {}

    # ---- specs ----
    def _save(self):
        write_json(SPECS_PATH, self.specs)

    def ensure(self, key: str, fresh: bool = False, **defaults) -> dict:
        """The session of a role. `fresh`: the role is new, so whatever is still kept under its key belongs to someone
        else (a member of a lab whose folder went away and was imported again) and goes."""
        if fresh and key in self.specs:
            log.info("%s: a new role under this id; the session left here by an earlier one goes", key)
            self.remove(key)
        if key not in self.specs:
            self.specs[key] = {"key": key, "session_id": str(uuid.uuid4()), "started": False,
                               "created": time.time(), **defaults}
            self._save()
        return self.specs[key]

    def update(self, key: str, **changes) -> dict:
        spec = self.specs[key]
        if key == "secretary" and any(changes.get(k) for k in ("provider", "model", "effort")):
            from core.providers import fit_effort
            changes["effort"] = fit_effort(changes.get("provider") or spec["provider"], changes.get("model") or spec["model"],
                                            changes.get("effort") or spec.get("effort", "high"))
        if "provider" in changes and changes["provider"] and changes["provider"] != spec.get("provider"):
            self._new_session(spec)  # a session cannot move between vendors
        spec.update({k: v for k, v in changes.items() if v is not None})
        self._save()
        self.bus.publish("session_updated", key=key, spec=spec)
        return spec

    def sync(self, key: str, **attrs) -> dict:
        """Bring a role's session in step with what its lab says the role is (vendor, model, read-only…): what the APP
        shows is what runs. Another vendor means another session, as in update()."""
        spec = self.specs[key]
        changed = {k: v for k, v in attrs.items() if spec.get(k) != v}
        if changed:
            log.info("%s: brought in step with its lab: %s", key,
                     ", ".join(f"{k} {spec.get(k)!r} -> {v!r}" for k, v in changed.items()))
            if "provider" in changed and spec.get("started"):
                self._new_session(spec)
            spec.update(changed)
            self._save()
            self.bus.publish("session_updated", key=key, spec=spec)
        return spec

    async def handover(self, key: str, to: str) -> str | None:
        """The person now in this role writes a handover for whoever comes next (one more turn of its session)."""
        if not self.specs[key].get("started"):
            return None
        r = await self.submit(key, HANDOFF.format(to=to), via="app", label="系统 · 交接")
        return r.text.strip() if r.ok and r.text.strip() else None

    async def replace(self, key: str, handoff: bool = True) -> dict:
        """A new person in the role: the current one writes a handover first (unless you say not to), then a new
        session starts; the handover is the first thing the newcomer reads. The old session stays readable."""
        n = len(self.specs[key].get("past_sessions", [])) + 1
        summary = await self.handover(key, "一位新同事（同一个岗位）") if handoff else None
        spec = self.rotate(key)
        if summary:
            self.add_note(key, f"你是这个岗位的第 {n + 1} 任，接替第 {n} 任。它留给你的交接摘要：\n{summary}")
        self._append(key, {"role": "system", "ts": time.time(), "session_id": spec["session_id"],
                           "text": f"第 {n} 任离岗，第 {n + 1} 任上岗。" + ("前任写了交接摘要，新人开工时会先读到。" if summary
                                                                       else "没有写交接。")})
        self.bus.publish("history_changed", key=key)
        return {"tenure": n + 1, "handoff": bool(summary)}

    def rotate(self, key: str) -> dict:
        """Start a fresh session for the same role (context full, new phase). The old one stays readable."""
        spec = self.specs[key]
        self._new_session(spec)
        self._save()
        self.bus.publish("session_updated", key=key, spec=spec)
        return spec

    def adopt(self, key: str, session_id: str, title: str = "") -> dict:
        """Continue an existing CLI session in this role (it keeps its own context); brief it on the next turn."""
        spec = self.specs[key]
        if session_id == spec["session_id"]:
            return spec
        if spec.get("started"):  # a role that never ran has no session worth keeping in its past
            self._new_session(spec)
        spec.update(session_id=session_id, started=True, brief_pending=True)
        self._save()
        self._append(key, {"role": "system", "text": f"接续了本机已有的会话：{title or session_id}。上面是它之前的对话。",
                           "ts": time.time(), "session_id": session_id})
        self.bus.publish("session_updated", key=key, spec=spec)
        return spec

    @staticmethod
    def _new_session(spec: dict):
        # which CLI it was in: after a change of vendor the old one is still read with its own parser
        spec.setdefault("past_sessions", []).append({"id": spec["session_id"], "ended": time.time(),
                                                     "provider": spec.get("provider"), "model": spec.get("model"),
                                                     "effort": spec.get("effort"), "cwd": spec.get("cwd")})
        spec["session_id"] = str(uuid.uuid4())
        spec["started"] = False

    def remove(self, key: str):
        self.cancel(key)
        self.specs.pop(key, None)
        self._save()
        if self.attention:
            self.attention.forget(key)

    def busy(self, key: str) -> bool:
        return self.state.get(key) == "working" or bool(self.queues.get(key))

    def add_note(self, key: str, text: str):
        if key in self.specs:
            self.specs[key].setdefault("notes", []).append(text)
            self._save()

    # ---- turns ----
    def _owe(self):
        """Keep on disk which roles are owed a turn right now: the messages of a running turn and those waiting.
        When core ends with some left, the file stays as it is, and the next run reads it (cut_off). So nothing is
        written while stopping: the turns that shutdown itself ends are exactly the ones to remember."""
        if self.stopping:
            return
        owed = {}
        for key in {*self.queues, *self.batches}:
            items = self.batches.get(key, []) + self.queues.get(key, [])
            if items and key in self.specs:
                owed[key] = {"since": min(it.ts for it in items), "tasks": [it.task for it in items if it.task is not None],
                             "asked": all(bool(it.chain) for it in items)}  # only `lab ask`s: whoever asked is owed too
        if owed != self._owed:
            self._owed = owed
            write_json(OWED_PATH, owed)

    def submit(self, key: str, text: str, via: str, label: str | None = None, *, priority: bool = False,
               chain: tuple[str, ...] = (), notify: bool = False, task: int | None = None) -> asyncio.Future:
        if key not in self.specs:
            raise KeyError(key)
        item = Item(text, via, label, chain=chain, notify=notify, task=task)
        # you, while it works: straight into the running turn, as in the CLI (it answers at its next step)
        if task is None and via in INTERJECT and self.state.get(key) == "working" and self.consoles:
            item.typed = self.consoles.inject(key, item.as_prompt()) or ""
        mid = {"mid": True} if item.typed else {}  # the row says it went into the turn (the APP marks it 插话)
        self._append(key, {"role": "user", "text": text, "via": via, "label": label, "ts": item.ts,
                           "session_id": self.specs[key]["session_id"], **mid})
        # what comes while a turn runs and does not go into it waits for the turn to end: the APP says so on the message
        waits = {"queued": True} if not item.typed and self.state.get(key) == "working" else {}
        self.bus.publish("message", key=key, role="user", text=text, via=via, label=label, **mid, **waits)
        if item.typed:
            self.injected.setdefault(key, []).append(item)
            return item.future
        q = self.queues.setdefault(key, [])
        q.insert(0, item) if priority else q.append(item)  # your direct instructions jump the queue
        self._owe()
        if key not in self.workers or self.workers[key].done():
            self.wake[key] = asyncio.Event()
            self.workers[key] = asyncio.create_task(self._worker(key))
        self.wake[key].set()
        return item.future

    async def _worker(self, key: str):
        while True:
            await self.wake[key].wait()
            self.wake[key].clear()
            while self.external.get(key):  # never write into a session while a terminal is mid-turn in it
                self.emit(key, {"type": "principal_wait_external"})
                await asyncio.sleep(2)
            queue = self.queues.get(key, [])
            if not queue:
                continue
            if any(it.typed for it in queue):  # interjections Claude Code is already running: follow those first
                batch = [it for it in queue if it.typed]
                self.queues[key] = [it for it in queue if not it.typed]
            else:
                # One turn has one reply. Batch ordinary messages up to the first assignment;
                # every assignment needs its own turn, even if two arrived in the same tick.
                count = next((i for i, it in enumerate(queue) if it.task is not None), len(queue)) or 1
                batch, self.queues[key] = queue[:count], queue[count:]
            if self.queues[key]:
                self.wake[key].set()  # Event coalesces multiple submits into a single wake
            self.batches[key] = batch
            result = await self._run(key, batch, attach=all(it.typed for it in batch))
            if injected := self.injected.pop(key, []):
                absorbed, carried = set(result.extra.get("absorbed") or ()), set(result.extra.get("carried") or ())
                batch += [it for it in injected if it.typed in absorbed]  # answered within this turn
                later = [it for it in injected if it.typed not in absorbed]
                for it in later:  # left over: Claude Code runs it next by itself; or it never got in, so type it
                    it.typed = it.typed if it.typed in carried else ""
                if later:
                    self.queues[key] = later + self.queues.get(key, [])
                    self.wake[key].set()
            for it in batch:
                if not it.future.done():
                    it.future.set_result(result)
            if not result.ok and not result.extra.get("cancelled") and quota_error(result.error):
                # The usage cache may not have caught up. Do not spend more turns trying
                # every pending assignment in this queue. Keep chat and interjections intact.
                for it in self.queues[key]:
                    if it.task is not None and not it.future.done():
                        it.future.set_result(TurnResult(False, "", error=f"成员额度不足，任务 #{it.task} 尚未开始。"))
                self.queues[key] = [it for it in self.queues[key] if it.task is None]
            self.batches.pop(key, None)
            self._owe()
            for hook in list(self.on_turn):
                try:
                    r = hook(key, batch, result)
                    if inspect.isawaitable(r):
                        await r
                except Exception:
                    log.exception("turn hook failed for %s", key)

    def _prompt(self, key: str, spec: dict, batch: list[Item]) -> str:
        parts = []
        if key == "secretary" and spec["provider"] == "codex":
            parts.append("[岗位说明 · 系统]\n请用 principal_lab MCP 工具替代 shell 中的 lab 命令。"
                         "先用 lab_status 查真实岗位，lab_ask / lab_tell / lab_assign 的 target 为 实验室ID/岗位ID，"
                         "lab_accept / lab_reject 的 target 为 实验室ID/任务编号。等待时用 lab_result 取回执。"
                         "不要用同名子代理代替成员，或直接写任务板。\n[/岗位说明]")
        if (not spec.get("started") or spec.get("brief_pending")) and (brief := self.brief_for(key)):
            parts.append(brief)
        if notes := spec.pop("notes", None):
            self._save()
            parts.append("[系统通知]\n" + "\n".join(f"- {n}" for n in notes))
        parts += [it.as_prompt() for it in batch]
        return "\n\n".join(parts)

    async def _run(self, key: str, batch: list[Item], attach: bool = False) -> TurnResult:
        spec = self.specs[key]
        adapter = self.adapters.get(spec["provider"])
        turn_id = uuid.uuid4().hex[:12]
        chain = tuple(dict.fromkeys(k for it in batch for k in it.chain))
        self.running_chain[key] = chain
        self._set_state(key, "working", turn_id)
        prompt = "\n\n".join(it.as_prompt() for it in batch) if attach else self._prompt(key, spec, batch)
        session_at_start = spec["session_id"]
        checkpoint = await self.checkpoints.begin(key) if self.checkpoints else None
        try:
            if adapter is None:
                result = TurnResult(False, "", error=f"暂不支持的厂商：{spec['provider']}")
            else:
                result = await self._run_with_retry(key, spec, adapter, prompt, chain, turn_id, attach)
        except FileNotFoundError as e:  # the CLI itself is gone: say that, not a Python error with a path in it
            log.warning("turn failed for %s: %s", key, e)
            from core.health import NAMES
            exe = str(e.filename or "").rsplit("/", 1)[-1] or spec["provider"]
            result = TurnResult(False, "", error=f"找不到 {exe} 命令：{NAMES.get(spec['provider'], spec['provider'])} 没有安装，"
                                                 "或者被卸载了。装好并登录后再让它接着做，或者给这个岗位换一家。")
        except Exception as e:  # never let one bad turn kill the worker
            log.exception("turn failed for %s", key)
            result = TurnResult(False, "", error=f"{type(e).__name__}: {e}")
        finally:
            self.procs.pop(key, None)
            self.running_chain.pop(key, None)
            self._set_state(key, "idle")
        # the session this turn was in: someone new may have taken the role meanwhile (a change of person or vendor
        # without a handover), and what this turn says belongs to the one who said it
        same = session_at_start in (spec["session_id"], spec.get("session_aliases", {}).get(spec["session_id"]))
        if key in self.cancelled:
            self.cancelled.discard(key)
            result = TurnResult(False, "", session_at_start, extra={"cancelled": True},
                                error="Principal 退出了，这一轮被打断。" if self.stopping else "你叫停了这一轮。")
        elif result.ok and same:
            # Some CLIs (Codex) only name the session after its first turn (a terminal's adopts the name mid-turn).
            if result.session_id and result.session_id != spec["session_id"]:
                spec.setdefault("session_aliases", {})[result.session_id] = spec["session_id"]
                spec["session_id"] = result.session_id
            spec["started"] = True
            spec.pop("brief_pending", None)
            self._save()
        result.extra["turn_id"] = turn_id
        sid = spec["session_id"] if same else session_at_start
        if checkpoint and (changes := await self.checkpoints.end(checkpoint)):
            result.extra["changes"] = changes
        for step in result.extra.pop("steps", None) or []:  # CLIs whose own history the APP cannot read
            self._append(key, {**step, "ts": time.time(), "turn_id": turn_id, "session_id": sid})
        if changes := result.extra.get("changes"):  # measured by Principal, not reported by the agent
            self._append(key, {"role": "changes", "text": f"改动了 {changes['count']} 个文件", "ts": time.time(),
                               "turn_id": turn_id, "session_id": sid, **changes})
        role, text = ("assistant", result.text) if result.ok else (
            ("cancelled" if result.extra.get("cancelled") else "error"), result.error)
        self._append(key, {"role": role, "text": text, "ts": time.time(), "turn_id": turn_id, "session_id": sid,
                           **{k: v for k, v in result.extra.items() if k in ("cost_usd", "duration_ms")}})
        self.bus.publish("message", key=key, role=role, text=text, turn_id=turn_id, **({} if same else {"former": True}))
        # A quota-paused assignment is resumed by ID on the board. A generic "continue"
        # would run it out of band and the result would never be attached to the task.
        if self.attention and not (batch[0].task is not None and not result.ok and quota_error(result.error)):
            self.attention.turn_ended(key, result)
        if result.usage:
            write_json(USAGE_DIR / f"{spec['provider']}.json", {"ts": time.time(), "info": result.usage})
            self.bus.publish("usage", provider=spec["provider"], info=result.usage)
        return result

    async def _run_with_retry(self, key, spec, adapter, prompt, chain, turn_id, attach=False) -> TurnResult:
        """Run a turn; on a network hiccup check the proxy and retry. A turn that never got going is sent again
        as is; one that was cut off midway gets "continue from where you stopped", so nothing is done twice."""
        emit = lambda ev: self.emit(key, ev, turn_id)
        for attempt in range(len(RETRY_WAIT) + 1):
            # roles whose CLI runs in a terminal get the message typed into it (opened if needed); the rest run one
            # CLI call per turn
            runner = self.consoles if self.consoles and self.consoles.capable(key) else adapter
            more = {"attach": True} if attach and runner is self.consoles else {}
            attach = False  # a retry types the message afresh
            result = await runner.run_turn({**spec, "call_chain": chain + (key,)}, prompt, on_event=emit,
                                           on_proc=lambda p: self.procs.__setitem__(key, p), **more)
            if result.ok or key in self.cancelled or quota_error(result.error) or not TRANSIENT.search(result.error or ""):
                return result
            if attempt == len(RETRY_WAIT):
                break
            wait = RETRY_WAIT[attempt]
            log.warning("%s: network error, retry %d in %ss: %s", key, attempt + 1, wait, (result.error or "")[:200])
            emit({"type": "principal_retry", "attempt": attempt + 1, "of": len(RETRY_WAIT), "wait": wait})
            await asyncio.to_thread(self.network_check)
            await asyncio.sleep(wait)
            if key in self.cancelled:
                return result
            if result.extra.get("progressed"):
                if result.session_id and result.session_id != spec["session_id"]:  # Codex/agy named it mid-turn
                    spec.setdefault("session_aliases", {})[result.session_id] = spec["session_id"]
                    spec["session_id"] = result.session_id
                spec["started"] = True
                self._save()
                prompt = CONTINUE
        vendor = VENDOR.get(spec.get("provider"), spec.get("provider"))
        result.error = (f"网络中断：连不上 {vendor} 的服务器，已自动重试 {len(RETRY_WAIT)} 次仍然失败。"
                        f"请检查代理（clash）是否正常，恢复后再发一次。\n原始错误：{(result.error or '')[:300]}")
        return result

    def _set_state(self, key: str, state: str, turn_id: str = ""):
        self.state[key] = state
        self._end_live(key)
        if state == "working":
            self.turn_started[key] = time.time()
            self.lives[key] = LiveTurn(turn_id, self.turn_started[key])
        else:
            self.turn_started.pop(key, None)
            self._turn_end[key] = time.time()
        self.bus.publish("session_state", key=key, state=state, started=self.turn_started.get(key), turn_id=turn_id)

    # ---- the running turn, for the APP (core/live.py) ----
    def emit(self, key: str, ev: dict, turn_id: str = ""):
        """One raw CLI event of the running turn: to the chat-app relay as it is, to the APP in one format."""
        self.bus.publish("agent_event", key=key, turn_id=turn_id, event=ev)
        live = self.lives.get(key)
        if live is None:
            if self.state.get(key) != "external":
                return
            live = self.lives[key] = LiveTurn(external=True)  # a turn Principal did not send: only its line is live
        was = (live.activity, live.phase)
        ops = live.feed(ev)
        if not ops and was == (live.activity, live.phase):
            return
        pending = self._ops.setdefault(key, [])
        for op in ops:
            last = pending[-1] if pending else None
            if last and last["op"] == op["op"] and last["i"] == op["i"]:
                if op["op"] == "put":
                    pending[-1] = op
                else:
                    last["text"] += op["text"]
            else:
                pending.append(op)
        if key not in self._flush:
            self._flush[key] = asyncio.get_running_loop().call_later(0.06, self._send_ops, key)

    def _send_ops(self, key: str):
        if (timer := self._flush.pop(key, None)) is not None:
            timer.cancel()
        ops, live = self._ops.pop(key, []), self.lives.get(key)
        if live is not None:
            self.bus.publish("turn", key=key, turn_id=live.turn_id, ops=ops, activity=live.activity, phase=live.phase)

    def _end_live(self, key: str):
        if key in self._flush or key in self._ops:
            self._send_ops(key)
        self.lives.pop(key, None)

    def live(self) -> dict:
        """Every running turn as far as it has got: what an APP that connects now draws at once. What was about to
        be sent is sent first: it is in the steps already, and whoever reads this would otherwise get it twice."""
        for key in list(self._ops):
            self._send_ops(key)
        return {key: live.snapshot() for key, live in self.lives.items()}

    # ---- sessions used outside Principal (the same session open in a terminal) ----
    async def watch_external(self):
        while True:
            await asyncio.sleep(2)
            for key, spec in list(self.specs.items()):
                try:
                    await self._check_external(key, spec)
                except Exception:
                    log.exception("external watch failed for %s", key)

    def adopt_id(self, key: str, session_id: str):
        """The id a CLI gave a new session itself (Codex names it with the first message): the old one stays an alias."""
        spec = self.specs[key]
        spec.setdefault("session_aliases", {})[session_id] = spec["session_id"]
        spec["session_id"] = session_id
        spec["started"] = True
        self._save()

    def console_busy(self, key: str, by: str):
        """An always-on terminal started a turn Principal did not send: you typed it there, or a scheduled task."""
        if self.state.get(key) == "working":
            return
        self.external[key], self.external_by[key] = True, by
        self.state[key] = "external"
        self.bus.publish("session_state", key=key, state="external", by=by, started=None)

    def console_idle(self, key: str):
        if not self.external.pop(key, None):
            return
        self.external_by.pop(key, None)
        if self.state.get(key) == "external":
            self.state[key] = "idle"
            self._end_live(key)
            self.bus.publish("session_state", key=key, state="idle", started=None)
        self.bus.publish("history_changed", key=key)

    def follow_console(self, key: str, session_id: str, source: str):
        """/clear or /resume typed in the always-on terminal moved it to another session: the role follows."""
        spec = self.specs.get(key)
        if not spec or spec["session_id"] == session_id:
            return
        old = spec["session_id"]
        self._new_session(spec)
        spec.update(session_id=session_id, started=True)
        if source in ("clear", "resume", "fork"):
            spec["brief_pending"] = True  # the role briefing is not in that context
        self._save()
        n = len(spec.get("past_sessions", []))
        what = {"clear": f"你在终端里 /clear：第 {n} 任离岗，第 {n + 1} 任上岗",
                "resume": f"你在终端里 /resume 换到了另一个会话（第 {n + 1} 任）"}.get(source, f"终端换了会话（第 {n + 1} 任）")
        self._append(key, {"role": "system", "text": f"{what}。前任的记录保留，可随时翻看。",
                           "ts": time.time(), "session_id": session_id})
        self.bus.publish("session_updated", key=key, spec=spec)

    async def _check_external(self, key: str, spec: dict):
        if self.state.get(key) == "working":  # our own turn is the one writing
            self._sigs.pop(key, None)
            return
        if self.consoles and self.consoles.running(key):  # its hooks report the turns; just follow the file
            path = native_path(spec.get("provider"), spec.get("cwd"), spec.get("session_id"))
            try:
                sig = path.stat().st_mtime if path else None
            except OSError:
                sig = None
            if sig and isinstance(prev := self._sigs.get(key), float) and prev != sig:
                self.bus.publish("history_changed", key=key)
            self._sigs[key] = sig
            return
        ident = (spec.get("provider"), spec.get("cwd"), spec.get("session_id"))
        path = self._paths.get(ident)
        if path is None:
            path = native_path(*ident)
            if path is None:
                return
            self._paths[ident] = path
        try:
            st = path.stat()
        except OSError:
            self._paths.pop(ident, None)
            return
        sig = (st.st_size, st.st_mtime)
        prev, self._sigs[key] = self._sigs.get(key), sig
        # what the branch above left (its terminal has just closed) is not a size to compare with: no change
        changed = isinstance(prev, tuple) and sig != prev
        if changed and time.time() - self._turn_end.get(key, 0) < 5:  # the tail of our own turn
            return
        if changed:
            self.bus.publish("history_changed", key=key)
        # Claude Code says itself whether a session open in your terminal is busy; a long think writes nothing
        # to the file for minutes, so the file alone would call it idle
        status = None
        if spec.get("provider") in ("claude", "deepseek"):
            from core.console import terminal_status
            ours = {c.pid for c in self.consoles.live.values()} if self.consoles else set()
            status = await asyncio.to_thread(terminal_status, spec["session_id"], ours)
        if status is not None:
            busy = status != "idle"
        elif not changed and not self.external.get(key):
            return
        else:
            busy = await asyncio.to_thread(busy_elsewhere, spec["provider"], path)
        if busy != self.external.get(key, False):
            by = self.external_by.get(key, "terminal")
            if busy:  # you in a terminal of your own, or another role driving this session with its CLI directly
                driver = await asyncio.to_thread(driven_by, spec["session_id"])
                by = f"role:{driver}" if driver and driver != key and driver in self.specs else "terminal"
            self.external[key] = busy
            self.external_by[key] = by
            self.state[key] = "external" if busy else "idle"
            if not busy:
                self._end_live(key)
            self.bus.publish("session_state", key=key, state=self.state[key], by=by, started=None)
            if not busy:
                self.bus.publish("history_changed", key=key)
                self.external_by.pop(key, None)
            for hook in list(self.on_external):
                try:
                    hook(key, busy, by)
                except Exception:
                    log.exception("external hook failed for %s", key)

    def cancel(self, key: str) -> bool:
        proc = self.procs.get(key)
        if proc and proc.returncode is None:
            self.cancelled.add(key)
            proc.terminate()
            return True
        return False

    async def shutdown(self):
        self.stopping = True  # what is running now is cut off by this: owed.json keeps saying so (see _owe)
        for key in list(self.procs):
            self.cancel(key)
        for t in self.workers.values():
            t.cancel()

    # ---- transcript (what the APP shows as history) ----
    def record_sent(self, key: str, text: str, where: str):
        """Something this role sent to your phone (`lab send`): in its conversation, so the APP shows it too."""
        row = {"role": "sent", "text": text, "label": where, "ts": time.time(),
               "session_id": self.specs.get(key, {}).get("session_id")}
        self._append(key, row)
        self.bus.publish("message", key=key, role="sent", text=text, label=where)

    def _append(self, key: str, row: dict):
        TRANSCRIPTS.mkdir(parents=True, exist_ok=True)
        with open(TRANSCRIPTS / f"{_safe(key)}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def has_delivery(self, key: str, task: dict) -> bool:
        """Corroborate an older board using the role's Principal log outside the lab folder."""
        end = task.get("finished")
        start = task.get("dispatched") or task.get("created")
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or not task.get("result"):
            return False
        label = re.compile(rf"^任务 #{int(task['id'])}(?!\d)")
        with self._hist_lock:
            sent = False
            for row in self._own_rows(key, None):
                ts = row.get("ts", 0)
                if not start - 1 <= ts <= end + 1:
                    continue
                if row.get("via") == "lab" and label.match(row.get("label") or ""):
                    sent = True
                if sent and row.get("role") == "assistant" and abs(end - ts) <= 2 and (row.get("text") or "")[:4000] == task["result"]:
                    return True
        return False

    def _own_rows(self, key: str, session_id: str | None) -> list[dict]:
        path = TRANSCRIPTS / f"{_safe(key)}.jsonl"
        try:
            size = path.stat().st_size
        except OSError:
            return []
        c = self._own.get(str(path))
        if c is None or size < c["size"]:  # first read, or the file was replaced
            c = self._own[str(path)] = {"size": 0, "rows": []}
        if size > c["size"]:  # only what was added since (the secretary's grows to tens of MB)
            with open(path, "rb") as f:
                f.seek(c["size"])
                chunk = f.read(size - c["size"])
            cut = chunk.rfind(b"\n") + 1  # a line still being written waits for the next read
            for line in chunk[:cut].decode("utf-8", "replace").splitlines():
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("role") == "system":  # notices written before the APP could show adopted history
                    r["text"] = str(r.get("text", "")).replace("之前的对话留在原来的 CLI 里，这里从现在开始记录。", "上面是它之前的对话。")
                c["rows"].append(r)
            c["size"] += cut
        rows = c["rows"]
        if session_id:
            # Codex names a session only after its first turn: its first prompt row has the placeholder id.
            ids = {session_id, self.specs.get(key, {}).get("session_aliases", {}).get(session_id)}
            rows = [r for r in rows if r.get("session_id") in ids]
        return rows

    def _where(self, spec: dict, sid: str) -> tuple[str, str]:
        """(vendor, folder) of a session of this role: the current one, or one in its past, which may have been with
        another vendor. Sessions put in the past before that was written down are looked for where each CLI keeps
        its files."""
        here = (spec.get("provider", ""), spec.get("cwd", ""))
        now, aliases = spec.get("session_id"), spec.get("session_aliases") or {}
        # another name of the current session (Codex's first placeholder; Kimi's ses_ prefix). The names of sessions
        # now in the past stay in this table too, and those are read as what they were, below.
        if sid == now or aliases.get(now) == sid or aliases.get(sid) == now:
            return here
        past = next((p for p in spec.get("past_sessions") or [] if p.get("id") == sid), None)
        if past is None:
            return here
        if past.get("provider"):
            return past["provider"], past.get("cwd") or here[1]
        if (found := self._found.get(sid)) is None:
            found = next(((p, here[1]) for p in dict.fromkeys((here[0], "claude", "codex", "kimi", "agy"))
                          if p and native_path(p, here[1], sid)), None)
            if found is None:
                return here
            self._found[sid] = found
        return found

    def _all_rows(self, key: str, session_id: str | None) -> list[dict]:
        """The CLI's own file is the full record (it includes everything before Principal adopted the
        session). Principal's transcript adds what the CLI never saw: errors, stops, notices, queued messages."""
        spec = self.specs.get(key, {})
        sid = session_id or spec.get("session_id")
        # only this session's rows, the secretary's too: since it can be replaced, what its predecessors said is in
        # their own sessions (once it was one long chat; only a few rows of October 2026 have no session at all)
        own = self._own_rows(key, sid)
        # your messages still in the queue say so. (Not "later than the turn began": the CLI writes down the very
        # message a turn is answering a moment after the turn began, and that one is not waiting for anything.)
        waiting = {it.ts for it in self.queues.get(key, [])}
        if waiting:
            own = [{**r, "queued": True} if r.get("role") == "user" and r.get("ts") in waiting else r for r in own]
        full = native(*self._where(spec, sid), sid) if spec else None
        if full is None:
            return own
        last = full[-1]["ts"] if full else 0
        # what the CLI never wrote down: errors, stops, notices, and your messages still waiting in the queue
        extra = [r for r in own if r.get("role") in ("error", "cancelled", "system", "changes", "command", "sent")
                 or (r.get("role") == "user" and (r.get("queued") or r.get("ts", 0) > last + 1))]
        return sorted(full + extra, key=lambda r: r.get("ts", 0)) if extra else full

    def page(self, key: str, limit: int = 120, session_id: str | None = None, before: float | None = None,
             after: float | None = None) -> dict:
        """A part of the history: the last `limit` rows, the `limit` rows before a time (scrolling up), or everything
        from a time on (catching up after a turn). `more`: there are older rows than these. A page never starts in
        the middle of rows with one timestamp (the steps of one message), so `before` its first row misses nothing."""
        with self._hist_lock:
            rows = self._all_rows(key, session_id)
            if after is not None:
                lo = next((i for i, r in enumerate(rows) if r.get("ts", 0) >= after), len(rows))
                return {"rows": rows[lo:], "more": lo > 0}
            if before is not None:
                hi = next((i for i, r in enumerate(rows) if r.get("ts", 0) >= before), len(rows))
                rows = rows[:hi]
            lo = max(0, len(rows) - limit)
            while 0 < lo < len(rows) and rows[lo - 1].get("ts") == rows[lo].get("ts"):
                lo -= 1
            return {"rows": rows[lo:], "more": lo > 0}

    def history(self, key: str, limit: int = 200, session_id: str | None = None) -> list[dict]:
        with self._hist_lock:
            return self._all_rows(key, session_id)[-limit:]
