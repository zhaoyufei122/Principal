"""Minimal async Telegram Bot API client (long polling)."""

import asyncio
import logging
import os
from pathlib import Path

import httpx

from core import tgformat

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
