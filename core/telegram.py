"""Telegram channel: a minimal async Bot API client (long polling) and the relay channel on top of it."""

import asyncio
import logging
import os
import time
from pathlib import Path

import httpx

from core import tgformat
from core.relay import INBOX, SECRETARY, Relay, Streaming

log = logging.getLogger("telegram")


class TelegramError(Exception):
    pass


def http_proxy_from_env() -> str | None:
    # httpx refuses ALL_PROXY=socks://..., so pick the http(s) proxy explicitly.
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        if os.environ.get(k, "").startswith(("http://", "https://")):
            return os.environ[k]
    return None


class Telegram:
    def __init__(self, token: str, proxy: str | None = None):  # proxy None = from env, "" = direct
        self._base = f"https://api.telegram.org/bot{token}"
        self._file_base = f"https://api.telegram.org/file/bot{token}"
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=15), trust_env=False,
                                       proxy=(proxy or None) if proxy is not None else http_proxy_from_env())

    async def close(self):
        await self._http.aclose()

    async def call(self, method: str, http_timeout: float | None = None, files=None, **params):
        """params go to Telegram as-is; http_timeout is only the local HTTP timeout."""
        kwargs = {"timeout": http_timeout} if http_timeout else {}
        if files:
            r = await self._http.post(f"{self._base}/{method}", data=params, files=files, **kwargs)
        else:
            r = await self._http.post(f"{self._base}/{method}", json=params, **kwargs)
        data = r.json()
        if not data.get("ok"):
            raise TelegramError(f"{method}: {data.get('description', r.status_code)}")
        return data["result"]

    async def drop_backlog(self) -> int | None:
        """Mark everything sent while the APP was closed as read; return the next offset."""
        last = await self.call("getUpdates", offset=-1, timeout=0)
        if not last:
            return None
        offset = last[-1]["update_id"] + 1
        await self.call("getUpdates", offset=offset, timeout=0)
        return offset

    async def get_updates(self, offset: int | None, poll: int = 30) -> list:
        params = {"timeout": poll, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            params["offset"] = offset
        return await self.call("getUpdates", http_timeout=poll + 15, **params)

    async def send_text(self, chat_id: int, text: str, reply_markup: dict | None = None) -> list[dict]:
        """Send Markdown text as HTML, split into chunks; fall back to plain text per chunk."""
        sent = []
        chunks = tgformat.split_markdown(text or "（空回复）")
        for n, chunk in enumerate(chunks):
            markup = reply_markup if n == len(chunks) - 1 else None
            extra = {"reply_markup": markup} if markup else {}
            try:
                sent.append(await self.call("sendMessage", chat_id=chat_id, text=tgformat.to_html(chunk),
                                            parse_mode="HTML", link_preview_options={"is_disabled": True}, **extra))
            except TelegramError as e:
                log.info("HTML rejected (%s), sending plain text", e)
                sent.append(await self.call("sendMessage", chat_id=chat_id, text=chunk, **extra))
        return sent

    async def edit_text(self, chat_id: int, message_id: int, text: str):
        try:
            await self.call("editMessageText", chat_id=chat_id, message_id=message_id,
                            text=tgformat.to_html(text), parse_mode="HTML")
        except TelegramError as e:
            log.warning("editMessageText failed: %s", e)

    async def typing(self, chat_id: int):
        try:
            await self.call("sendChatAction", chat_id=chat_id, action="typing")
        except (TelegramError, httpx.HTTPError):
            pass

    async def send_file(self, chat_id: int, path: str, caption: str = "", as_photo: bool = False):
        p = Path(path)
        method, field = ("sendPhoto", "photo") if as_photo else ("sendDocument", "document")
        with p.open("rb") as f:
            return await self.call(method, http_timeout=120, files={field: (p.name, f)},
                                   chat_id=str(chat_id), caption=caption[:1000])

    async def answer_callback(self, callback_id: str, text: str = ""):
        try:
            await self.call("answerCallbackQuery", callback_query_id=callback_id, text=text)
        except (TelegramError, httpx.HTTPError):
            pass

    async def download(self, file_id: str, dest: Path) -> Path:
        info = await self.call("getFile", file_id=file_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        r = await self._http.get(f"{self._file_base}/{info['file_path']}", timeout=120)
        r.raise_for_status()
        dest.write_bytes(r.content)
        return dest


async def retry_forever(coro_fn, what: str):
    """Run coro_fn with backoff on network errors (used by the poll loop)."""
    delay = 2
    while True:
        try:
            return await coro_fn()
        except (httpx.HTTPError, TelegramError) as e:
            log.warning("%s failed: %s (retry in %ss)", what, e, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)


class TelegramChannel(Streaming):
    name, label = "telegram", "Telegram"

    def __init__(self, tg: Telegram, admin_id: int, relay: Relay):
        super().__init__()
        self.tg, self.admin, self.relay = tg, admin_id, relay
        self.offset = None
        self._approval_msgs: dict[str, int] = {}

    def _set(self, connected: bool):
        if self.connected != connected:
            self.connected = connected
            self.relay.publish(self)

    async def run_forever(self):
        """Keep the channel alive: an unexpected bug is logged and the loop restarts instead of dying silently."""
        while True:
            try:
                await self.run()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("telegram channel crashed, restarting in 5s")
                self._set(False)
                await asyncio.sleep(5)

    async def run(self):
        if self.offset is None:  # only on first start: messages sent while the APP was closed are dropped
            self.offset = await retry_forever(self.tg.drop_backlog, "drop backlog")
        self._set(True)
        log.info("Telegram online (offline backlog dropped)")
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
            self._set(False)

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
        if text.strip():
            self.relay.inbound(self, text)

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

    async def _typing_loop(self):
        sessions, approvals = self.relay.sessions, self.relay.approvals
        while True:
            if self.relay.waiting[self.name] > 0 and sessions.state.get(SECRETARY) == "working" \
                    and not approvals.any_pending():
                await self.tg.typing(self.admin)
            await asyncio.sleep(4)

    # ---- out ----
    async def reply(self, text: str):
        if text and not self.already_sent(text):  # usually its last words already went out as it said them
            await self.send_text(text)

    # ---- the turn as it happens (relay.Streaming): words as messages, commands in monospace lines ----
    async def words(self, text: str):
        await self.send_text(text)

    async def steps(self, handle: int | None, lines: list[str], since: float, running: bool) -> int | None:
        shown = ([f"…前面还有 {len(lines) - 8} 条"] if len(lines) > 8 else []) + \
                [f"`▸ {line.replace('`', "'")}`" for line in lines[-8:]]
        if running:
            shown.append(f"⏳ {int(time.time() - since)} 秒")
        text = "\n".join(shown)
        if handle is None:
            return (await self.tg.send_text(self.admin, text))[-1]["message_id"]
        await self.tg.edit_text(self.admin, handle, text)
        return handle

    async def send_text(self, text: str, reply_markup: dict | None = None):
        return await self.tg.send_text(self.admin, text, reply_markup)

    async def send_file(self, path: str, caption: str = "", as_photo: bool = False):
        return await self.tg.send_file(self.admin, path, caption, as_photo)

    # ---- approvals ----
    async def ask(self, aid: str, ask: dict):
        why = f"\n它的说明：{ask['why']}" if ask["why"] else ""
        text = f"⚠️ **需要你确认**\n{ask['who']} 想执行（{ask['label']}）{why}\n```\n{ask['command']}\n```"
        markup = {"inline_keyboard": [[{"text": "✅ 确认", "callback_data": f"ap:{aid}:y"},
                                       {"text": "❌ 拒绝", "callback_data": f"ap:{aid}:n"}]]}
        sent = await self.send_text(text, reply_markup=markup)
        self._approval_msgs[aid] = sent[-1]["message_id"]

    async def asked_done(self, aid: str, ok: bool, via: str, verdict: str):
        mid = self._approval_msgs.pop(aid, None)
        if mid is not None:
            await self.tg.edit_text(self.admin, mid, verdict)

    async def _on_callback(self, cq: dict):
        if cq.get("from", {}).get("id") != self.admin:
            return
        parts = (cq.get("data") or "").split(":")
        if len(parts) == 3 and parts[0] == "ap":
            done = self.relay.resolve(parts[1], parts[2] == "y", self.name)
            await self.tg.answer_callback(cq["id"], "" if done else "这个请求已经结束了")

    async def close(self):
        await self.tg.close()
