"""Chat apps <-> secretary relay. Fixed code, no AI: messages go in verbatim, replies come out verbatim.

Each chat app is a channel (core/telegram.py, core/feishu.py); any number may be on at once. A reply goes back
to the channel the message came from. Things the secretary sends on its own (lab reports, `lab send`) go to the
channel you used last; approvals go to every channel, and whichever you answer first counts.

While the secretary works on your message, Telegram and Feishu show it like the CLI does (Streaming): what it says
goes out as it says it, the commands it runs in small lines between (Progress). Only its own words and real steps.
"""

import asyncio
import logging
import re
import time

from core.approvals import Approvals
from core.bus import EventBus
from core.config import DATA, read_json, write_json
from core.sessions import SessionManager

log = logging.getLogger("relay")

SECRETARY = "secretary"
INBOX = DATA / "inbox"
LAST = DATA / "channel.json"  # which channel you used last, so a restart still knows where to reach you


def tool_line(name: str, inp: dict) -> str:
    """One step in a line: a command as it was typed (like the CLI), other tools in a few words."""
    inp = inp if isinstance(inp, dict) else {}
    base = lambda p: str(p or "").rstrip("/").split("/")[-1]
    line = {
        "Bash": lambda: str(inp.get("command") or "").strip().split("\n")[0] or inp.get("description", ""),  # as typed
        "Read": lambda: f"读取 {base(inp.get('file_path'))}",
        "Write": lambda: f"修改 {base(inp.get('file_path'))}",
        "Edit": lambda: f"修改 {base(inp.get('file_path'))}",
        "Grep": lambda: f"搜索 {inp.get('pattern', '')}",
        "Glob": lambda: f"查找 {inp.get('pattern', '')}",
        "WebSearch": lambda: f"搜索网页 {inp.get('query', '')}",
        "WebFetch": lambda: f"打开网页 {inp.get('url', '')}",
        "Task": lambda: f"派出子任务 {inp.get('description', '')}",
    }.get(name, lambda: f"使用 {name}")()
    line = " ".join(line.split())
    return line if len(line) <= 120 else line[:119] + "…"


class Progress:
    """One secretary turn as it happens: its words along the way and the steps it takes, in order.

    An always-on terminal reports each tool the moment it starts (principal_tool, with the tool's id); its session
    file brings the words and the same tools a little later. Words then go in before the first tool the file has
    not caught up with, so the order is what the CLI shows. A channel shows items only up to such a tool (ready()),
    and a tool the file has not reached within SETTLE seconds is shown anyway."""

    SETTLE = 3.0  # the session file is usually 0.5 s behind the hook, sometimes 2-3 s

    def __init__(self):
        self.items: list[dict] = []   # {"kind": "text" | "tool", "text": ..., "id": tool id or ""}
        self.started = time.time()
        self.live = False             # tools come from the terminal's hook
        self._filed: set[str] = set()  # tool ids the session file has reached

    def tools(self) -> int:
        return sum(i["kind"] == "tool" for i in self.items)

    def _text(self, text: str) -> bool:
        text = text.strip()
        if not text or any(i["kind"] == "text" and i["text"] == text for i in self.items):
            return False
        at = next((n for n, i in enumerate(self.items) if i["kind"] == "tool" and i["id"] and i["id"] not in self._filed),
                  len(self.items)) if self.live else len(self.items)
        self.items.insert(at, {"kind": "text", "text": text, "id": "", "at": time.time()})
        return True

    def _tool(self, name: str, inp, tid: str = "") -> bool:
        if tid and any(i["id"] == tid for i in self.items):
            return False
        self.items.append({"kind": "tool", "text": tool_line(name, inp), "id": tid, "at": time.time()})
        return True

    def ready(self, now: float, everything: bool = False) -> int:
        """How many items can be shown in order now: up to a tool whose words may still be on their way."""
        for n, i in enumerate(self.items):
            if i["kind"] == "tool" and self.live and i["id"] and i["id"] not in self._filed:
                if not everything and now - i["at"] < self.SETTLE:
                    return n
                self._filed.add(i["id"])  # waited long enough: words that come now go after it
        return len(self.items)

    def add(self, ev: dict) -> bool:
        """Take one agent event; True if there is something new to show."""
        t = ev.get("type")
        if t == "principal_tool":
            self.live = True
            return self._tool(ev.get("name", ""), ev.get("input"), ev.get("id", ""))
        if t == "assistant":  # Claude (the terminal's session file, or a one-off run's stream)
            changed = False
            for c in (ev.get("message") or {}).get("content") or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "text":
                    changed |= self._text(c.get("text", ""))
                elif c.get("type") == "tool_use":
                    tid = c.get("id", "")
                    if self.live:
                        changed |= tid not in self._filed  # the tool held back for its words can show now
                        self._filed.add(tid)
                    else:
                        self._filed.add(tid)
                        changed |= self._tool(c.get("name", ""), c.get("input"), tid)
            return changed
        item = ev.get("item") or {}
        if t == "item.completed" and item.get("type") == "agent_message":  # Codex
            return self._text(item.get("text", ""))
        if t == "item.started" and item.get("type") == "command_execution":
            return self._tool("Bash", {"command": item.get("command", "")}, item.get("id", ""))
        if t == "item.started" and item.get("type") == "web_search":
            return self._tool("WebSearch", {"query": item.get("query", "")}, item.get("id", ""))
        if ev.get("event") == "step_update":  # Gemini (agy)
            b = ev.get("step_update") or {}
            if b.get("step_type") == "tool" and not self.live:  # a terminal reported it as it started
                cmd = (b.get("tool_info") or {}).get("parameters", {}).get("CommandLine")
                return self._tool("Bash" if cmd else b.get("tool_name", ""), {"command": cmd} if cmd else {})
        return False


class Channel:
    """What every chat app provides to the relay."""
    name = ""             # telegram | feishu: also the message's `via`
    label = ""            # shown in the APP and in the message tag the secretary reads
    connected = False

    async def run_forever(self): ...
    async def reply(self, text: str): ...                  # the answer to what you sent; "" only clears "typing"
    async def send_text(self, text: str): ...
    async def send_file(self, path: str, caption: str = "", as_photo: bool = False): ...
    async def ask(self, aid: str, ask: dict): ...          # an approval: who, label, why, command
    async def asked_done(self, aid: str, ok: bool, via: str, verdict: str): ...
    async def progress(self, prog: Progress): ...                 # the turn so far (called on every change)
    async def progress_end(self, prog: Progress, final: str): ...  # the turn is over; `final` is its answer
    async def close(self): ...


def covered(final: str, sent: list[str]) -> bool:
    """Has the final answer already gone out piece by piece? Only what was sent counts: a short answer ("已完成")
    nothing of which went out is not covered, however little is left of it."""
    norm = lambda s: re.sub(r"[\s*_`#>|-]+", "", s)
    whole = rest = norm(final)
    for t in sent:
        if norm(t):
            rest = rest.replace(norm(t), "")
    return not rest or (len(rest) < len(whole) and len(rest) <= max(8, len(whole) // 20))


class Streaming(Channel):
    """A channel that shows a turn like the CLI: what it says goes out as messages as it says them; the commands
    it runs between two things it says gather in one small block, updated in place at most every 1.5 s and left
    as it is once it speaks again. The final answer is not sent again if it already went out this way.
    A subclass says how: words(text), steps(handle, lines, since, running) -> handle, can_stream()."""

    def __init__(self):
        self._st: dict | None = None    # the turn being shown: how far, its open block of commands, its words
        self._streamed: list[str] = []  # what of the last turn already went out piece by piece
        self._rlock = asyncio.Lock()
        self._timer: asyncio.Task | None = None

    def can_stream(self) -> bool:
        return True

    async def words(self, text: str): ...

    async def steps(self, handle, lines: list[str], since: float, running: bool): ...

    def already_sent(self, final: str) -> bool:
        sent, self._streamed = self._streamed, []
        return covered(final, sent)

    async def progress(self, prog: Progress):
        if not self.can_stream():
            return
        if self._st is None or self._st["prog"] is not prog:  # joining mid-turn: from the newest step on
            self._st = {"prog": prog, "done": max(0, len(prog.items) - 1), "block": None, "texts": []}
        await self._render()

    async def _render(self, final: bool = False):
        st = self._st
        if not st:
            return
        async with self._rlock:
            prog = st["prog"]
            upto = prog.ready(time.time(), everything=final)
            while st["done"] < upto:
                item = prog.items[st["done"]]
                st["done"] += 1
                if item["kind"] == "text":  # it speaks: the commands so far stay as they are, the words go out
                    await self._close_block(st)
                    await self.words(item["text"])
                    st["texts"].append(item["text"])
                else:
                    st["block"] = st["block"] or {"handle": None, "lines": [], "shown": 0.0, "since": time.time()}
                    st["block"]["lines"].append(item["text"])
            block = st["block"]
            if final:
                await self._close_block(st)
            elif block and (block["handle"] is None or time.time() - block["shown"] >= 1.5):
                await self._show_block(block, running=True)
            elif block:
                self._later(block["shown"] + 1.5 - time.time())
            if not final and upto < len(prog.items):
                self._later(Progress.SETTLE)

    def _later(self, delay: float):
        if self._timer is None or self._timer.done():
            async def again():
                await asyncio.sleep(max(delay, 0.1))
                await self._render()
            self._timer = asyncio.create_task(again())

    async def _show_block(self, block: dict, running: bool):
        try:
            block["handle"] = await self.steps(block["handle"], block["lines"], block["since"], running)
        except Exception as e:
            log.info("%s: commands block failed: %s", self.name, e)
        block["shown"] = time.time()

    async def _close_block(self, st: dict):
        if block := st["block"]:
            st["block"] = None
            await self._show_block(block, running=False)

    async def progress_end(self, prog: Progress, final: str):
        if self._st and self._st["prog"] is prog:
            if self._timer and not self._timer.done():
                self._timer.cancel()
            await self._render(final=True)
            self._streamed = self._st["texts"]
            self._st = None


class Relay:
    def __init__(self, sessions: SessionManager, approvals: Approvals, bus: EventBus):
        self.sessions, self.approvals, self.bus = sessions, approvals, bus
        self.channels: dict[str, Channel] = {}
        self.waiting: dict[str, int] = {}  # messages per channel whose reply has not been sent yet
        self.last = (read_json(LAST, {}) or {}).get("last")
        self._prog: Progress | None = None          # the secretary's turn in progress
        self._showing: set[str] = set()             # channels showing it
        self._events: asyncio.Queue | None = None
        sessions.on_turn.append(self._on_turn)

    def add(self, ch: Channel):
        self.channels[ch.name] = ch
        self.waiting[ch.name] = 0

    def status(self) -> dict:
        return {n: {"label": c.label, "connected": c.connected} for n, c in self.channels.items()}

    def publish(self, ch: Channel):
        self.bus.publish("channel", name=ch.name, label=ch.label, connected=ch.connected)

    # ---- in ----
    def inbound(self, ch: Channel, text: str):
        self.waiting[ch.name] += 1
        if self.last != ch.name:
            self.last = ch.name
            write_json(LAST, {"last": ch.name})
        self.sessions.submit(SECRETARY, text, via=ch.name)

    def resolve(self, aid: str, ok: bool, via: str) -> bool:
        return self.approvals.resolve(aid, ok, via)

    # ---- the turn as it happens ----
    async def watch(self):
        """Follow the secretary's turns on the event bus, for channels whose message it is working on."""
        self._events = q = self.bus.subscribe()
        while True:
            ev = await q.get()
            try:
                if ev.get("type") == "_turn_over":  # queued behind the turn's last events, so none is missed
                    await self._finish(ev["final"])
                    ev["done"].set_result(None)
                elif ev.get("key") != SECRETARY:
                    continue
                elif ev["type"] == "session_state" and ev.get("state") == "working":
                    self._prog, self._showing = Progress(), set()
                elif ev["type"] == "agent_event" and self._prog and self._prog.add(ev.get("event") or {}):
                    for ch in self.channels.values():
                        if ch.name in self._showing or self.waiting[ch.name] > 0:
                            self._showing.add(ch.name)
                            await ch.progress(self._prog)
            except Exception:
                log.exception("progress: could not handle %s", ev.get("type"))
                if ev.get("type") == "_turn_over" and not ev["done"].done():
                    ev["done"].set_result(None)

    async def _finish(self, final: str):
        prog, showing, self._prog, self._showing = self._prog, self._showing, None, set()
        for name in showing:
            try:
                await self.channels[name].progress_end(prog, final)
            except Exception as e:
                log.warning("%s: could not close the progress: %s", name, e)

    async def _turn_over(self, final: str):
        """Close the progress shown for this turn, after every event it published has been handled."""
        if self._events is None:
            return
        done = asyncio.get_running_loop().create_future()
        self._events.put_nowait({"type": "_turn_over", "final": final, "done": done})
        try:
            await asyncio.wait_for(done, 15)
        except asyncio.TimeoutError:
            log.warning("progress: the turn's end was not handled in time")

    async def _on_turn(self, key, batch, result):
        """After each secretary turn: answer where the message came from; a lab report goes where you are."""
        if key != SECRETARY:
            return
        await self._turn_over(result.text if result.ok else "")
        asked = {it.via for it in batch if it.via in self.channels}
        for name in asked:
            self.waiting[name] -= sum(it.via == name for it in batch)
        targets = [self.channels[n] for n in asked]
        if any(it.notify for it in batch):
            targets += [c for c in self._reach() if c.name not in asked]
        if not targets:
            return
        if result.ok:
            text = result.text.strip()
        elif result.extra.get("cancelled"):
            text = "⏹ 这一轮已叫停。"
        else:
            text = f"⚠️ 秘书这一轮出错了：\n```\n{(result.error or '')[:1500]}\n```"
        for ch in targets:
            try:
                await ch.reply(text)
            except Exception as e:
                log.warning("%s: could not deliver the reply: %s", ch.name, e)

    # ---- out (also bin/lab send / send-photo / send-file through the HTTP API) ----
    def _reach(self) -> list[Channel]:
        """Where to reach you unasked: the channel you used last, else every one that is up."""
        last = self.channels.get(self.last or "")
        if last and last.connected:
            return [last]
        return [c for c in self.channels.values() if c.connected] or list(self.channels.values())

    async def send_text(self, text: str) -> str:
        return await self._each(lambda ch: ch.send_text(text))

    async def send_file(self, path: str, caption: str = "", as_photo: bool = False) -> str:
        return await self._each(lambda ch: ch.send_file(path, caption, as_photo))

    async def _each(self, send) -> str:
        """Send through the first channel that works; the name of the chat app it went to."""
        errors = []
        for ch in self._reach():
            try:
                await send(ch)
                return ch.label
            except Exception as e:
                log.warning("%s: send failed: %s", ch.name, e)
                errors.append(f"{ch.label}：{e}")
        raise RuntimeError("；".join(errors) or "没有可用的聊天工具")

    # ---- approvals (Approvals.notifier) ----
    async def on_approval_request(self, aid: str, info: dict):
        key = info.get("session_key", "")
        ask = {"who": "秘书" if key == SECRETARY else self.sessions.specs.get(key, {}).get("label", key),
               "label": info.get("label") or "危险操作", "why": info.get("why") or "",
               "command": (info.get("command") or "")[:1500]}
        for ch in self.channels.values():
            try:
                await ch.ask(aid, ask)
            except Exception as e:
                log.warning("%s: could not send approval request: %s", ch.name, e)

    async def on_approval_done(self, aid: str, ok: bool, via: str):
        verdict = "✅ 已确认" if ok else ("⏱ 超时未答，已拒绝" if via == "timeout" else "❌ 已拒绝")
        if via == "terminal":
            verdict = "已在终端里处理"
        elif via == "app":
            verdict += "（在 APP 上）"
        elif via in self.channels and len(self.channels) > 1:
            verdict += f"（在{self.channels[via].label}上）"
        for ch in self.channels.values():
            try:
                await ch.asked_done(aid, ok, via, verdict)
            except Exception as e:
                log.warning("%s: could not update approval message: %s", ch.name, e)

    async def close(self):
        for ch in self.channels.values():
            try:
                await ch.close()
            except Exception:
                pass
