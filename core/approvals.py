"""Pending approvals for dangerous agent actions (answered from Telegram or the APP)."""

import asyncio
import time
import uuid

from core.bus import EventBus

TIMEOUT = 600  # unanswered requests are denied after 10 minutes


class Approvals:
    def __init__(self, bus: EventBus):
        self.bus = bus
        self.pending: dict[str, dict] = {}
        self.notifier = None  # TelegramRelay, set in main

    def any_pending(self) -> bool:
        return bool(self.pending)

    async def request(self, info: dict) -> tuple[bool, str]:
        aid = uuid.uuid4().hex[:8]
        fut = asyncio.get_running_loop().create_future()
        self.pending[aid] = {"id": aid, "info": info, "ts": time.time(), "future": fut}
        self.bus.publish("approval", id=aid, info=info, status="pending")
        if self.notifier:
            await self.notifier.on_approval_request(aid, info)
        try:
            ok, via = await asyncio.wait_for(fut, min(TIMEOUT, info.get("timeout") or TIMEOUT))
        except asyncio.TimeoutError:
            ok, via = False, "timeout"
        finally:
            self.pending.pop(aid, None)
        self.bus.publish("approval", id=aid, info=info, status="approved" if ok else "denied", via=via)
        if self.notifier:
            await self.notifier.on_approval_done(aid, ok, via)
        return ok, via

    def resolve(self, aid: str, ok: bool, via: str) -> bool:
        entry = self.pending.get(aid)
        if not entry or entry["future"].done():
            return False
        entry["future"].set_result((ok, via))
        return True

    def listing(self) -> list[dict]:
        return [{"id": e["id"], "info": e["info"], "ts": e["ts"]} for e in self.pending.values()]
