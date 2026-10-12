"""Feishu (飞书) channel: talk to the secretary from Feishu, which works in China without a VPN.

Incoming messages and button clicks arrive over Feishu's long connection, kept by the official SDK (lark-oapi),
so no public address is needed. The SDK drives an event loop of its own, so it lives in its own thread and hands
each event to the core's loop. Sending (text, cards, images, files) is plain HTTPS to open.feishu.cn, always
direct, never through the proxy.

Only one person is listened to, and only in a one-to-one chat with the bot: the first person who writes to it
after it is set up. Their open_id is saved in config.json; the settings page can unbind it.
"""

import asyncio
import json
import logging
import os
import re
import secrets
import threading
import time
from collections import deque
from pathlib import Path

import httpx

from core import tgformat
from core.config import load_config, save_config
from core.relay import INBOX, Channel, Progress, Relay

log = logging.getLogger("feishu")

BASE = "https://open.feishu.cn/open-apis"
CHUNK = 6000            # a card holds 30 KB; Chinese is 3 bytes a character
IMAGE_MAX = 10 << 20    # Feishu's limits for an uploaded image / file
FILE_MAX = 30 << 20
FILE_TYPES = {".pdf": "pdf", ".doc": "doc", ".docx": "doc", ".xls": "xls", ".xlsx": "xls", ".ppt": "ppt",
              ".pptx": "ppt", ".mp4": "mp4", ".opus": "opus"}
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
MARKDOWN = re.compile(r"(^|\n)\s*(#{1,6} |[-*+] |\d+[.)] |> |```|\|.*\|)|\*\*|`[^`\n]+`|\[[^\]\n]+\]\(https?://")
FENCE = re.compile(r"^\s*```")


class FeishuError(Exception):
    pass


def direct():
    """Feishu is reachable without the proxy, from China and abroad. The SDK's own HTTP call reads these."""
    for k in ("NO_PROXY", "no_proxy"):
        cur = [x for x in os.environ.get(k, "").split(",") if x]
        if "feishu.cn" not in cur:
            os.environ[k] = ",".join(cur + ["feishu.cn"])


def verify(app_id: str, app_secret: str) -> str | None:
    """For the settings page: None if Feishu accepts this App ID and Secret, else why not.
    A network problem is not the credentials' fault, so it does not count against them."""
    try:
        r = httpx.post(f"{BASE}/auth/v3/tenant_access_token/internal", json={"app_id": app_id, "app_secret": app_secret},
                       timeout=10, trust_env=False)
        d = r.json()
    except (httpx.HTTPError, ValueError):
        return None
    return None if d.get("code") == 0 else f"飞书不认这组 App ID 和 App Secret：{d.get('msg')}（{d.get('code')}）"


class FeishuAPI:
    def __init__(self, app_id: str, app_secret: str):
        self.app_id, self.app_secret = app_id, app_secret
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10), trust_env=False)
        self._token, self._expires = "", 0.0

    async def close(self):
        await self._http.aclose()

    async def _auth(self) -> dict:
        if time.time() > self._expires - 300:
            r = await self._http.post(f"{BASE}/auth/v3/tenant_access_token/internal",
                                      json={"app_id": self.app_id, "app_secret": self.app_secret})
            d = r.json()
            if d.get("code"):
                raise FeishuError(f"tenant_access_token: {d.get('msg')} ({d.get('code')})")
            self._token, self._expires = d["tenant_access_token"], time.time() + int(d.get("expire", 7200))
        return {"Authorization": f"Bearer {self._token}"}

    async def call(self, method: str, path: str, **kw) -> dict:
        r = await self._http.request(method, BASE + path, headers=await self._auth(), **kw)
        try:
            d = r.json()
        except ValueError:
            raise FeishuError(f"{path}: HTTP {r.status_code}")
        if d.get("code"):
            raise FeishuError(f"{path}: {d.get('msg')} ({d.get('code')})")
        return d.get("data") or {}

    async def send(self, open_id: str, msg_type: str, content: dict) -> str:
        d = await self.call("POST", "/im/v1/messages", params={"receive_id_type": "open_id"},
                            json={"receive_id": open_id, "msg_type": msg_type,
                                  "content": json.dumps(content, ensure_ascii=False)})
        return d.get("message_id", "")

    async def patch_card(self, message_id: str, card: dict):
        await self.call("PATCH", f"/im/v1/messages/{message_id}", json={"content": json.dumps(card, ensure_ascii=False)})

    async def react(self, message_id: str, emoji: str) -> str | None:
        try:
            d = await self.call("POST", f"/im/v1/messages/{message_id}/reactions", json={"reaction_type": {"emoji_type": emoji}})
            return d.get("reaction_id")
        except (FeishuError, httpx.HTTPError) as e:
            log.info("reaction failed: %s", e)
            return None

    async def unreact(self, message_id: str, reaction_id: str):
        try:
            await self.call("DELETE", f"/im/v1/messages/{message_id}/reactions/{reaction_id}")
        except (FeishuError, httpx.HTTPError) as e:
            log.info("removing reaction failed: %s", e)

    async def upload_image(self, path: Path) -> str:
        with path.open("rb") as f:
            d = await self.call("POST", "/im/v1/images", data={"image_type": "message"}, files={"image": (path.name, f)})
        return d["image_key"]

    async def upload_file(self, path: Path) -> str:
        with path.open("rb") as f:
            d = await self.call("POST", "/im/v1/files", data={"file_type": FILE_TYPES.get(path.suffix.lower(), "stream"),
                                                              "file_name": path.name}, files={"file": (path.name, f)})
        return d["file_key"]

    async def download(self, message_id: str, key: str, kind: str, dest: Path) -> Path:
        r = await self._http.get(f"{BASE}/im/v1/messages/{message_id}/resources/{key}", params={"type": kind},
                                 headers=await self._auth(), timeout=120)
        if r.status_code != 200 or r.headers.get("content-type", "").startswith("application/json"):
            raise FeishuError(f"download {kind}: HTTP {r.status_code} {r.text[:200]}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(r.content)
        return dest


# ---- how messages look ----
def _tame_headings(md: str) -> str:
    """A card's # is 26 px, far too loud in a chat: headings come down to 18 / 17 / 14 px (body is 14, bold)."""
    out, fence = [], False
    for line in md.split("\n"):
        if FENCE.match(line):
            fence = not fence
        elif not fence and (m := re.match(r"(#{1,6})\s", line)):
            line = {1: "####", 2: "####", 3: "#####"}.get(len(m.group(1)), "######") + line[len(m.group(1)):]
        out.append(line)
    return "\n".join(out)


def _summary(md: str) -> str:
    """What the chat list and the phone's notification show for a card (otherwise just "[卡片]")."""
    for line in md.split("\n"):
        line = re.sub(r"[#>*`|_~\[\]]|\(https?://\S*\)", "", line).strip(" -")
        if line:
            return line[:60]
    return "新消息"


def md_card(md: str) -> dict:
    return {"schema": "2.0", "config": {"update_multi": True, "summary": {"content": _summary(md)}},
            "body": {"elements": [{"tag": "markdown", "content": _tame_headings(md)}]}}


def _took(seconds: float) -> str:
    s = int(seconds)
    return f"{s} 秒" if s < 60 else f"{s // 60} 分 {s % 60} 秒"


def activity_card(lines: list[str], since: float, running: bool) -> dict:
    """The commands it runs between two things it says, in small grey lines, like the CLI; ⏳ and how long while
    they run."""
    shown = ([f"…前面还有 {len(lines) - 8} 条"] if len(lines) > 8 else []) + [f"▸ {line}" for line in lines[-8:]]
    if running:
        shown.append(f"⏳ {_took(time.time() - since)}")
    return {"schema": "2.0", "config": {"update_multi": True, "summary": {"content": f"运行 {lines[-1]}"[:60]}},
            "body": {"padding": "8px 12px 8px 12px", "elements": [{"tag": "div", "text": {
                "tag": "plain_text", "content": "\n".join(shown), "text_size": "notation", "text_color": "grey"}}]}}


def covered(final: str, sent: list[str]) -> bool:
    """Has the final answer already gone out piece by piece?"""
    norm = lambda s: re.sub(r"[\s*_`#>|-]+", "", s)
    rest = norm(final)
    for t in sent:
        rest = rest.replace(norm(t), "")
    return len(rest) <= max(8, len(norm(final)) // 20)


def approval_card(aid: str, ask: dict, verdict: str = "", ok: bool = False) -> dict:
    why = f"\n它的说明：{ask['why']}" if ask["why"] else ""
    elements = [{"tag": "markdown", "content": f"**{ask['who']}** 想执行（{ask['label']}）{why}\n```bash\n{ask['command']}\n```"}]
    if not verdict:
        button = lambda text, kind, yes: {
            "tag": "button", "text": {"tag": "plain_text", "content": text}, "type": kind, "width": "default",
            "behaviors": [{"type": "callback", "value": {"ap": aid, "ok": yes}}]}
        elements.append({"tag": "column_set", "horizontal_spacing": "8px", "columns": [
            {"tag": "column", "width": "auto", "elements": [button("确认", "primary_filled", True)]},
            {"tag": "column", "width": "auto", "elements": [button("拒绝", "danger", False)]}]})
    return {"schema": "2.0", "config": {"update_multi": True, "summary": {"content": verdict or f"{ask['who']} 需要你确认"}},
            "header": {"title": {"tag": "plain_text", "content": verdict or "需要你确认"},
                       "template": "orange" if not verdict else "green" if ok else "grey"},
            "body": {"elements": elements}}


def _post_text(content: dict) -> tuple[str, list[str]]:
    """A rich-text (post) message: its text as Markdown-ish lines, and its pictures."""
    if "content" not in content:  # some clients wrap it in a language key
        content = next((v for v in content.values() if isinstance(v, dict) and "content" in v), {"content": []})
    lines, images = [content.get("title", "")] if content.get("title") else [], []
    for para in content.get("content") or []:
        parts = []
        for el in para:
            tag = el.get("tag")
            if tag in ("text", "md"):
                parts.append(el.get("text", ""))
            elif tag == "a":
                parts.append(f"[{el.get('text', '')}]({el.get('href', '')})")
            elif tag == "code_block":
                parts.append(f"\n```{(el.get('language') or '').lower()}\n{el.get('text', '')}\n```\n")
            elif tag == "img" and el.get("image_key"):
                images.append(el["image_key"])
        lines.append("".join(parts))
    return "\n".join(lines).strip(), images


class FeishuChannel(Channel):
    name, label = "feishu", "飞书"

    def __init__(self, app_id: str, app_secret: str, owner: str, relay: Relay):
        self.app_id, self.app_secret, self.owner, self.relay = app_id, app_secret, owner, relay
        self.api = FeishuAPI(app_id, app_secret)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.started = int(time.time() * 1000) - 5000  # a little slack for clock differences
        self._ws = None
        self._seen: deque[str] = deque(maxlen=300)  # Feishu may deliver an event twice
        self._typing: list[tuple[str, str]] = []    # (message, reaction) shown while the secretary works
        self._asks: dict[str, tuple[str, dict]] = {}  # approval id -> (card message, what was asked)
        self._st: dict | None = None                 # the turn being shown: how far, its open command card, its words
        self._streamed: list[str] = []               # what of the last turn already went out piece by piece
        self._rlock = asyncio.Lock()
        self._timer: asyncio.Task | None = None

    def _set(self, connected: bool):
        if self.connected != connected:
            self.connected = connected
            log.info("Feishu %s", "online" if connected else "offline")
            self.relay.publish(self)

    async def run_forever(self):
        self.loop = asyncio.get_running_loop()
        direct()
        threading.Thread(target=self._ws_thread, name="feishu-ws", daemon=True).start()
        while True:  # mirror the SDK's connection into the APP
            ws = self._ws
            self._set(bool(ws and getattr(ws, "_conn", None) is not None))
            await asyncio.sleep(3)

    def _ws_thread(self):
        import lark_oapi as lark
        import lark_oapi.ws.client as wsc
        logging.getLogger("Lark").handlers.clear()  # into core.log like everything else, not onto stdout
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        wsc.loop = loop  # the SDK runs on a module-level loop: make it this thread's
        handler = (lark.EventDispatcherHandler.builder("", "")
                   .register_p2_im_message_receive_v1(self._on_message)
                   .register_p2_card_action_trigger(self._on_card)
                   .build())
        while True:
            self._ws = lark.ws.Client(self.app_id, self.app_secret, event_handler=handler,
                                      log_level=lark.LogLevel.WARNING)
            try:
                self._ws.start()  # returns only if it gives up; it reconnects by itself
            except Exception as e:
                log.warning("long connection failed: %s (retry in 60s)", e)
            self._ws = None
            time.sleep(60)

    # ---- in (called on the SDK's thread: hand over to the core's loop at once) ----
    def _on_message(self, data):
        ev, m = data.event, data.event.message
        msg = {"id": m.message_id, "chat_type": m.chat_type, "type": m.message_type, "content": m.content or "{}",
               "time": int(m.create_time or 0),
               "open_id": ev.sender.sender_id.open_id if ev.sender and ev.sender.sender_id else ""}
        log.info("message event: %s in a %s chat", msg["type"], msg["chat_type"])  # proof that Feishu delivers at all
        asyncio.run_coroutine_threadsafe(self._handle(msg), self.loop)

    def _on_card(self, data):
        from lark_oapi.event.callback.model.p2_card_action_trigger import P2CardActionTriggerResponse as Resp
        ev = data.event
        if not self.owner or not ev.operator or ev.operator.open_id != self.owner:
            return Resp({"toast": {"type": "error", "content": "只有绑定的用户能确认"}})
        value = (ev.action.value if ev.action else None) or {}
        try:  # Feishu waits at most 3 s for the answer
            card = asyncio.run_coroutine_threadsafe(self._decide(str(value.get("ap", "")), bool(value.get("ok"))),
                                                    self.loop).result(timeout=2.5)
        except Exception as e:
            log.warning("card action failed: %s", e)
            card = None
        if card is None:
            return Resp({"toast": {"type": "info", "content": "这个请求已经结束了"}})
        return Resp({"toast": {"type": "success", "content": "已确认" if value.get("ok") else "已拒绝"},
                     "card": {"type": "raw", "data": card}})

    async def _decide(self, aid: str, ok: bool) -> dict | None:
        entry = self._asks.get(aid)
        if not entry or not self.relay.resolve(aid, ok, self.name):
            return None
        return approval_card(aid, entry[1], "✅ 已确认" if ok else "❌ 已拒绝", ok)

    async def _handle(self, m: dict):
        try:
            if m["id"] in self._seen:
                return
            self._seen.append(m["id"])
            if m["chat_type"] != "p2p":
                log.info("ignored a group message: only one-to-one chats with the bot count")
                return
            if m["time"] and m["time"] < self.started:  # sent while the APP was closed: dropped, like Telegram
                log.info("dropped a message sent before start")
                return
            if not self.owner:
                self._bind(m["open_id"])
                await self.send_text("已绑定。这个机器人以后只听你一个人的；要换人，在 Principal 的设置里解绑。")
            elif m["open_id"] != self.owner:
                log.warning("ignored a Feishu message from %s", m["open_id"])
                return
            text = await self._read(m)
            if text is None:
                await self.send_text(f"这种消息（{m['type']}）还转不过去，请发文字、图片或文件。")
                return
            if not text.strip():
                return
            if rid := await self.api.react(m["id"], "Typing"):
                self._typing.append((m["id"], rid))
            self.relay.inbound(self, text)
        except Exception:
            log.exception("failed to handle Feishu message %s", m.get("id"))

    def _bind(self, open_id: str):
        self.owner = open_id
        cfg = load_config()
        cfg.setdefault("feishu", {})["owner_open_id"] = open_id
        save_config(cfg)
        log.info("bound to the first Feishu user who wrote")

    async def _read(self, m: dict) -> str | None:
        """The message as text for the secretary, attachments saved to data/inbox; None if it cannot be passed on."""
        try:
            content = json.loads(m["content"])
        except ValueError:
            content = {}
        kind = m["type"]
        text, files = "", []  # files: (key, resource type, file name)
        if kind == "text":
            text = content.get("text", "")
        elif kind == "post":
            text, images = _post_text(content)
            files = [(k, "image", "photo.jpg") for k in images]
        elif kind == "image":
            files = [(content.get("image_key", ""), "image", "photo.jpg")]
        elif kind in ("file", "audio", "media"):
            name = content.get("file_name") or f"{kind}.{'opus' if kind == 'audio' else 'mp4' if kind == 'media' else 'bin'}"
            files = [(content.get("file_key", ""), "file", name)]
        else:
            return None
        saved = []
        for key, rtype, name in files:
            try:
                name = f"{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(2)}_{Path(name).name}"  # like APP uploads
                saved.append(str(await self.api.download(m["id"], key, rtype, INBOX / name)))
            except Exception as e:
                log.warning("download failed: %s", e)
        if saved:
            text = (text + "\n" if text else "") + "\n".join(f"[附件已保存：{p}]" for p in saved)
        return text

    # ---- out ----
    async def _clear_typing(self):
        typing, self._typing = self._typing, []
        for mid, rid in typing:
            await self.api.unreact(mid, rid)

    async def reply(self, text: str):
        await self._clear_typing()
        sent, self._streamed = self._streamed, []
        if text and not covered(text, sent):  # usually its last words already went out as it said them
            await self.send_text(text)

    def _owner(self) -> str:
        if not self.owner:
            raise FeishuError("飞书还没绑定：先在飞书里给机器人发一句话")
        return self.owner

    async def send_text(self, text: str):
        owner = self._owner()
        for chunk in tgformat.split_markdown(text or "（空回复）", CHUNK):
            if MARKDOWN.search(chunk):
                try:
                    await self.api.send(owner, "interactive", md_card(chunk))
                    continue
                except FeishuError as e:
                    log.info("card rejected (%s), sending plain text", e)
            await self.api.send(owner, "text", {"text": chunk})

    async def send_file(self, path: str, caption: str = "", as_photo: bool = False):
        owner, p = self._owner(), Path(path)
        size = p.stat().st_size
        if as_photo and p.suffix.lower() in IMAGES and size <= IMAGE_MAX:
            await self.api.send(owner, "image", {"image_key": await self.api.upload_image(p)})
        elif size <= FILE_MAX:
            await self.api.send(owner, "file", {"file_key": await self.api.upload_file(p)})
        else:
            await self.send_text(f"文件太大（{size / 2**20:.0f} MB，飞书最多 30 MB），没有发：{p}")
            return
        if caption:
            await self.send_text(caption)

    # ---- the turn as it happens, like the CLI: what it says as messages, its commands as small grey lines ----
    async def progress(self, prog: Progress):
        if not self.owner:
            return
        if self._st is None or self._st["prog"] is not prog:  # joining mid-turn: from the newest step on
            self._st = {"prog": prog, "done": max(0, len(prog.items) - 1), "card": None, "texts": []}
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
                    await self._close_card(st)
                    await self.send_text(item["text"])
                    st["texts"].append(item["text"])
                else:
                    st["card"] = st["card"] or {"mid": None, "lines": [], "shown": 0.0, "since": time.time()}
                    st["card"]["lines"].append(item["text"])
            card = st["card"]
            if final:
                await self._close_card(st)
            elif card and (card["mid"] is None or time.time() - card["shown"] >= 1.5):
                await self._show_card(card, prog, running=True)
            elif card:
                self._later(card["shown"] + 1.5 - time.time())  # at most one update per 1.5 s
            if not final and upto < len(prog.items):
                self._later(Progress.SETTLE)

    def _later(self, delay: float):
        if self._timer is None or self._timer.done():
            async def again():
                await asyncio.sleep(max(delay, 0.1))
                await self._render()
            self._timer = asyncio.create_task(again())

    async def _show_card(self, card: dict, prog: Progress, running: bool):
        body = activity_card(card["lines"], card["since"], running)
        try:
            if card["mid"] is None:
                card["mid"] = await self.api.send(self.owner, "interactive", body)
            else:
                await self.api.patch_card(card["mid"], body)
        except (FeishuError, httpx.HTTPError) as e:
            log.info("activity card failed: %s", e)
        card["shown"] = time.time()

    async def _close_card(self, st: dict):
        if card := st["card"]:
            st["card"] = None
            await self._show_card(card, st["prog"], running=False)

    async def progress_end(self, prog: Progress, final: str):
        if self._st and self._st["prog"] is prog:
            if self._timer and not self._timer.done():
                self._timer.cancel()
            await self._render(final=True)
            self._streamed = self._st["texts"]
            self._st = None

    # ---- approvals ----
    async def ask(self, aid: str, ask: dict):
        if not self.owner:
            return
        mid = await self.api.send(self.owner, "interactive", approval_card(aid, ask))
        self._asks[aid] = (mid, ask)

    async def asked_done(self, aid: str, ok: bool, via: str, verdict: str):
        entry = self._asks.pop(aid, None)
        if entry and via != self.name:  # a click here already changed the card in its answer
            await self.api.patch_card(entry[0], approval_card(aid, entry[1], verdict, ok))

    async def close(self):
        await self.api.close()
