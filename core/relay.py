"""Telegram <-> secretary relay. Fixed code, no AI: messages go in verbatim, replies come out verbatim."""

import asyncio
import logging
import time

from core.approvals import Approvals
from core.bus import EventBus
from core.config import DATA
from core.sessions import SessionManager
from core.telegram import Telegram, retry_forever

log = logging.getLogger("relay")

SECRETARY = "secretary"
INBOX = DATA / "inbox"


class TelegramRelay:
    def __init__(self, tg: Telegram, admin_id: int, sessions: SessionManager, approvals: Approvals, bus: EventBus):
        self.tg, self.admin, self.sessions, self.approvals, self.bus = tg, admin_id, sessions, approvals, bus
        self.offset = None
        self.connected = False
        self._waiting = 0            # Telegram messages whose reply has not been sent yet
        self._approval_msgs: dict[str, int] = {}
        sessions.on_turn.append(self._on_turn)

    async def run_forever(self):
        """Keep the relay alive: an unexpected bug is logged and the loop restarts instead of dying silently."""
        while True:
            try:
                await self.run()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("relay crashed, restarting in 5s")
                self.connected = False
                self.bus.publish("telegram", status="error")
                await asyncio.sleep(5)

    async def run(self):
        if self.offset is None:  # only on first start: messages sent while the APP was closed are dropped
            self.offset = await retry_forever(self.tg.drop_backlog, "drop backlog")
        self.connected = True
        self.bus.publish("telegram", status="connected")
        log.info("Telegram relay online (offline backlog dropped)")
        typing = asyncio.create_task(self._typing_loop())
        try:
            while True:
                updates = await retry_forever(lambda: self.tg.get_updates(self.offset), "getUpdates")
                for u in updates:
                    log.info("update %s: %s", u["update_id"], "callback" if "callback_query" in u else "message")
                    self.offset = u["update_id"] + 1
                    try:
                        await self._handle(u)
                    except Exception:
                        log.exception("failed to handle update %s", u.get("update_id"))
        finally:
            typing.cancel()
            self.connected = False

    async def _handle(self, u: dict):
        if cq := u.get("callback_query"):
            await self._on_callback(cq)
            return
        msg = u.get("message")
        if not msg:
            return
        if msg["chat"]["id"] != self.admin:
            log.warning("ignored message from chat_id=%s (@%s)", msg["chat"]["id"], msg.get("from", {}).get("username"))
            return

        text = msg.get("text") or msg.get("caption") or ""
        saved = await self._save_attachments(msg)
        if saved:
            text = (text + "\n" if text else "") + "\n".join(f"[附件已保存：{p}]" for p in saved)
        if not text.strip():
            return
        self._waiting += 1
        self.sessions.submit(SECRETARY, text, via="telegram")

    async def _save_attachments(self, msg: dict) -> list[str]:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        targets = []
        if msg.get("photo"):
            targets.append((msg["photo"][-1]["file_id"], f"{stamp}_photo.jpg"))
        for kind in ("document", "video", "audio", "voice"):
            if f := msg.get(kind):
                name = f.get("file_name") or f"{stamp}_{kind}.{'ogg' if kind == 'voice' else 'bin'}"
                targets.append((f["file_id"], f"{stamp}_{name}" if f.get("file_name") else name))
        saved = []
        for file_id, name in targets:
            try:
                saved.append(str(await self.tg.download(file_id, INBOX / name)))
            except Exception as e:
                log.warning("download failed: %s", e)
        return saved

    async def _on_turn(self, key, batch, result):
        """After each secretary turn: answer on Telegram if the turn came from there (or from a lab report)."""
        if key != SECRETARY:
            return
        from_tg = sum(it.via == "telegram" for it in batch)
        self._waiting -= from_tg
        if not (from_tg or any(it.telegram for it in batch)):
            return
        if result.ok:
            if result.text.strip():
                await self.send_text(result.text)
        elif result.extra.get("cancelled"):
            await self.send_text("⏹ 这一轮已叫停。")
        else:
            await self.send_text(f"⚠️ 秘书这一轮出错了：\n```\n{(result.error or '')[:1500]}\n```")

    async def _typing_loop(self):
        while True:
            if self._waiting > 0 and self.sessions.state.get(SECRETARY) == "working" \
                    and not self.approvals.any_pending():
                await self.tg.typing(self.admin)
            await asyncio.sleep(4)

    # ---- outgoing (also used by bin/lab via the HTTP API) ----
    async def send_text(self, text: str, reply_markup: dict | None = None):
        return await self.tg.send_text(self.admin, text, reply_markup)

    async def send_file(self, path: str, caption: str = "", as_photo: bool = False):
        return await self.tg.send_file(self.admin, path, caption, as_photo)

    # ---- approvals ----
    async def on_approval_request(self, aid: str, info: dict):
        key = info.get("session_key", "")
        who = "秘书" if key == SECRETARY else self.sessions.specs.get(key, {}).get("label", key)
        why = f"\n它的说明：{info['why']}" if info.get("why") else ""
        text = (f"⚠️ **需要你确认**\n{who} 想执行（{info.get('label', '危险操作')}）{why}\n"
                f"```\n{info.get('command', '')[:1500]}\n```")
        markup = {"inline_keyboard": [[{"text": "✅ 确认", "callback_data": f"ap:{aid}:y"},
                                       {"text": "❌ 拒绝", "callback_data": f"ap:{aid}:n"}]]}
        try:
            sent = await self.send_text(text, reply_markup=markup)
            self._approval_msgs[aid] = sent[-1]["message_id"]
        except Exception as e:
            log.warning("could not send approval request: %s", e)

    async def on_approval_done(self, aid: str, ok: bool, via: str):
        mid = self._approval_msgs.pop(aid, None)
        if mid is None:
            return
        verdict = "✅ 已确认" if ok else ("⏱ 超时未答，已拒绝" if via == "timeout" else "❌ 已拒绝")
        if via == "terminal":
            verdict = "已在终端里处理"
        elif via == "app":
            verdict += "（在 APP 上）"
        await self.tg.edit_text(self.admin, mid, verdict)

    async def _on_callback(self, cq: dict):
        if cq.get("from", {}).get("id") != self.admin:
            return
        parts = (cq.get("data") or "").split(":")
        if len(parts) == 3 and parts[0] == "ap":
            done = self.approvals.resolve(parts[1], parts[2] == "y", "telegram")
            await self.tg.answer_callback(cq["id"], "" if done else "这个请求已经结束了")
