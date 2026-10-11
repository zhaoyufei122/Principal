"""Persistent agent sessions: one queue per session, one turn at a time."""

import asyncio
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field

from core.agents.base import Adapter, TurnResult
from core.bus import EventBus
from core.config import DATA, read_json, write_json

log = logging.getLogger("sessions")

SPECS_PATH = DATA / "sessions.json"
TRANSCRIPTS = DATA / "transcripts"
USAGE_DIR = DATA / "usage"

VIA_LABEL = {"telegram": "Telegram", "app": "APP"}


@dataclass
class Item:
    text: str
    via: str                  # telegram | app | lab
    label: str | None = None  # e.g. "DOA · PI 上报" for via=lab
    ts: float = field(default_factory=time.time)
    future: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())

    def as_prompt(self) -> str:
        tag = self.label or VIA_LABEL.get(self.via, self.via)
        return f"[{tag} · {time.strftime('%m-%d %H:%M', time.localtime(self.ts))}]\n{self.text}"


def _safe(key: str) -> str:
    return re.sub(r"[^\w.-]", "_", key)


class SessionManager:
    def __init__(self, bus: EventBus, adapters: dict[str, Adapter]):
        self.bus = bus
        self.adapters = adapters
        self.specs: dict[str, dict] = read_json(SPECS_PATH, {})
        self.queues: dict[str, list[Item]] = {}
        self.wake: dict[str, asyncio.Event] = {}
        self.workers: dict[str, asyncio.Task] = {}
        self.procs: dict[str, asyncio.subprocess.Process] = {}
        self.state: dict[str, str] = {}
        self.cancelled: set[str] = set()

    # ---- specs ----
    def _save(self):
        write_json(SPECS_PATH, self.specs)

    def ensure(self, key: str, **defaults) -> dict:
        if key not in self.specs:
            self.specs[key] = {"key": key, "session_id": str(uuid.uuid4()), "created": time.time(), **defaults}
            self._save()
        return self.specs[key]

    def update(self, key: str, **changes) -> dict:
        spec = self.specs[key]
        if "provider" in changes and changes["provider"] != spec.get("provider"):
            # A session cannot move between vendors; start a fresh one.
            spec["previous_session_id"] = spec["session_id"]
            spec["session_id"] = str(uuid.uuid4())
        spec.update({k: v for k, v in changes.items() if v is not None})
        self._save()
        self.bus.publish("session_updated", key=key, spec=spec)
        return spec

    def busy(self, key: str) -> bool:
        return self.state.get(key) == "working" or bool(self.queues.get(key))

    # ---- turns ----
    def submit(self, key: str, text: str, via: str, label: str | None = None) -> asyncio.Future:
        if key not in self.specs:
            raise KeyError(key)
        item = Item(text, via, label)
        self.queues.setdefault(key, []).append(item)
        self._append(key, {"role": "user", "text": text, "via": via, "label": label, "ts": item.ts})
        self.bus.publish("message", key=key, role="user", text=text, via=via, label=label)
        if key not in self.workers or self.workers[key].done():
            self.wake[key] = asyncio.Event()
            self.workers[key] = asyncio.create_task(self._worker(key))
        self.wake[key].set()
        return item.future

    async def _worker(self, key: str):
        while True:
            await self.wake[key].wait()
            self.wake[key].clear()
            batch, self.queues[key] = self.queues.get(key, []), []
            if not batch:
                continue
            result = await self._run(key, batch)
            for it in batch:
                if not it.future.done():
                    it.future.set_result(result)

    async def _run(self, key: str, batch: list[Item]) -> TurnResult:
        spec = self.specs[key]
        adapter = self.adapters.get(spec["provider"])
        turn_id = uuid.uuid4().hex[:12]
        self._set_state(key, "working")
        prompt = "\n\n".join(it.as_prompt() for it in batch)
        try:
            if adapter is None:
                result = TurnResult(False, "", error=f"暂不支持的厂商：{spec['provider']}")
            else:
                result = await adapter.run_turn(
                    spec, prompt,
                    on_event=lambda ev: self.bus.publish("agent_event", key=key, turn_id=turn_id, event=ev),
                    on_proc=lambda p: self.procs.__setitem__(key, p))
        except Exception as e:  # never let one bad turn kill the worker
            log.exception("turn failed for %s", key)
            result = TurnResult(False, "", error=f"{type(e).__name__}: {e}")
        finally:
            self.procs.pop(key, None)
            self._set_state(key, "idle")
        if key in self.cancelled:
            self.cancelled.discard(key)
            result = TurnResult(False, "", spec["session_id"], error="你叫停了这一轮。", extra={"cancelled": True})
        result.extra["turn_id"] = turn_id
        role, text = ("assistant", result.text) if result.ok else (
            ("cancelled" if result.extra.get("cancelled") else "error"), result.error)
        self._append(key, {"role": role, "text": text, "ts": time.time(), "turn_id": turn_id, **{
            k: v for k, v in result.extra.items() if k in ("cost_usd", "duration_ms")}})
        self.bus.publish("message", key=key, role=role, text=text, turn_id=turn_id)
        if result.usage:
            write_json(USAGE_DIR / f"{spec['provider']}.json", {"ts": time.time(), "info": result.usage})
            self.bus.publish("usage", provider=spec["provider"], info=result.usage)
        return result

    def _set_state(self, key: str, state: str):
        self.state[key] = state
        self.bus.publish("session_state", key=key, state=state)

    def cancel(self, key: str) -> bool:
        proc = self.procs.get(key)
        if proc and proc.returncode is None:
            self.cancelled.add(key)
            proc.terminate()
            return True
        return False

    async def shutdown(self):
        for key in list(self.procs):
            self.cancel(key)
        for t in self.workers.values():
            t.cancel()

    # ---- transcript (what the APP shows as history) ----
    def _append(self, key: str, row: dict):
        TRANSCRIPTS.mkdir(parents=True, exist_ok=True)
        with open(TRANSCRIPTS / f"{_safe(key)}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def history(self, key: str, limit: int = 200) -> list[dict]:
        path = TRANSCRIPTS / f"{_safe(key)}.jsonl"
        if not path.exists():
            return []
        rows = path.read_text(encoding="utf-8").splitlines()[-limit:]
        return [json.loads(r) for r in rows if r.strip()]
