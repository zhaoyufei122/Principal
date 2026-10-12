"""Chat apps <-> secretary relay. Fixed code, no AI: messages go in verbatim, replies come out verbatim.

Each chat app is a channel (core/telegram.py, core/feishu.py); any number may be on at once. A reply goes back
to the channel the message came from. Things the secretary sends on its own (lab reports, `lab send`) go to the
channel you used last; approvals go to every channel, and whichever you answer first counts.
"""

import logging

from core.approvals import Approvals
from core.bus import EventBus
from core.config import DATA, read_json, write_json
from core.sessions import SessionManager

log = logging.getLogger("relay")

SECRETARY = "secretary"
INBOX = DATA / "inbox"
LAST = DATA / "channel.json"  # which channel you used last, so a restart still knows where to reach you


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
    async def close(self): ...


class Relay:
    def __init__(self, sessions: SessionManager, approvals: Approvals, bus: EventBus):
        self.sessions, self.approvals, self.bus = sessions, approvals, bus
        self.channels: dict[str, Channel] = {}
        self.waiting: dict[str, int] = {}  # messages per channel whose reply has not been sent yet
        self.last = (read_json(LAST, {}) or {}).get("last")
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

    async def _on_turn(self, key, batch, result):
        """After each secretary turn: answer where the message came from; a lab report goes where you are."""
        if key != SECRETARY:
            return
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

    async def send_text(self, text: str):
        await self._each(lambda ch: ch.send_text(text))

    async def send_file(self, path: str, caption: str = "", as_photo: bool = False):
        await self._each(lambda ch: ch.send_file(path, caption, as_photo))

    async def _each(self, send):
        errors = []
        for ch in self._reach():
            try:
                await send(ch)
                return
            except Exception as e:
                log.warning("%s: send failed: %s", ch.name, e)
                errors.append(f"{ch.label}：{e}")
        if errors:
            raise RuntimeError("；".join(errors))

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
