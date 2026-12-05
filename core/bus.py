"""In-process pub/sub that feeds the APP's WebSocket.

Events the APP gets are numbered (seq). The last few thousand are kept, so an APP that lost its connection for a
moment asks for what it missed (since) instead of loading everything again; when it has been away too long, or
this is another core than the one it knew (boot), it is told to start over from /api/state.

Raw CLI events (agent_event) stay inside core: the APP gets the same turn in one format (core/live.py).
"""

import asyncio
import secrets
import time
from collections import deque

PRIVATE = {"agent_event"}  # for subscribers inside core only (the chat-app relay follows the secretary's raw events)
KEEP = 4000


class EventBus:
    def __init__(self):
        self._subs: dict[asyncio.Queue, bool] = {}  # queue -> also wants the private events
        self.seq = 0
        self.boot = secrets.token_hex(4)  # this run of core: sequence numbers of another run mean nothing here
        self.recent: deque[dict] = deque(maxlen=KEEP)

    def subscribe(self, private: bool = True) -> asyncio.Queue:
        q = asyncio.Queue(maxsize=2000)
        self._subs[q] = private
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.pop(q, None)

    def publish(self, type_: str, **data) -> None:
        event = {"type": type_, "ts": time.time(), **data}
        public = type_ not in PRIVATE
        if public:
            self.seq += 1
            event["seq"] = self.seq
            self.recent.append(event)
        for q, private in list(self._subs.items()):
            if not public and not private:
                continue
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass  # a stalled client must not block agents; it sees the gap in seq and starts over

    def since(self, seq: int) -> list[dict] | None:
        """The public events after `seq`, or None when they are no longer all kept."""
        if seq >= self.seq:
            return []
        if not self.recent or self.recent[0]["seq"] > seq + 1:
            return None
        return [e for e in self.recent if e["seq"] > seq]
