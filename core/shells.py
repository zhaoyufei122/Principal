"""Direct terminals (直连): you at a robot's own shell, with no agent in between.

An agent drives a robot one slow turn at a time; for a quick test by hand you want the device itself. This is ssh to
the robot (a shell on this computer, for one plugged in here, opened in its development folder), run by core in a
pseudo-terminal like the roles' terminals (core/console.py). It stays connected while you look at other pages, until
you leave it (exit, 断开) or core stops; after that, Enter in the tab connects again. What you type here is yours:
no danger rules, no approvals, no lease, and nothing of it goes to the keeper.
"""

import asyncio
import json
import logging
import os
import signal

from core.agents.base import clean_env
from core.console import ANSWERS, COLS, ROWS, Pty
from core.resources import ssh_base

log = logging.getLogger("shells")


class Shells:
    def __init__(self, resources):
        self.resources = resources
        self.live: dict[str, Pty] = {}  # by device id; one that ended stays, so its last output still shows
        self.clients: dict[str, set[asyncio.Queue]] = {}

    def _cmd(self, r: dict) -> tuple[list[str], str]:
        host = self.resources.host_of(r)
        if host.get("ssh"):
            return ssh_base(host, timeout=15, batch=False), os.path.expanduser("~")
        home = self.resources.labs.labs.get(r.get("agent") or "", {}).get("path")
        return [os.environ.get("SHELL") or "/bin/bash"], home if home and os.path.isdir(home) else os.path.expanduser("~")

    def _state(self, rid: str) -> dict:
        p = self.live.get(rid)
        return {"type": "state", "up": bool(p and p.alive)}

    def start(self, rid: str):
        old = self.live.get(rid)
        if old and old.alive:
            return
        r = self.resources.get(rid)
        cmd, cwd = self._cmd(r)
        p = Pty(rid, self._broadcast, self._exited)
        if old:
            p.resize(old.cols, old.rows)  # the tab's size, from before
        env = clean_env({"TERM": "xterm-256color", "COLORTERM": "truecolor"})
        if "UTF-8" not in env.get("LANG", "").upper():
            env["LANG"] = "C.UTF-8"
        self._broadcast(rid, b"\x1bc")
        try:
            p.start(cmd, env, cwd)
            self.live[rid] = p
            log.info("%s: direct terminal opened (pid %s): %s", r["name"], p.pid, " ".join(cmd))
        except OSError as e:
            self._broadcast(rid, f"\x1b[2m[Principal] 没能打开终端：{e}\x1b[0m\r\n".encode())
        self._broadcast(rid, self._state(rid))

    @staticmethod
    def hang_up(p: Pty):
        """As closing a terminal window does: a hangup, which an interactive shell heeds (it ignores SIGTERM)."""
        p.terminate(signal.SIGHUP)
        asyncio.get_running_loop().call_later(3, p.kill)

    def _exited(self, p: Pty, code: int):
        if self.live.get(p.key) is not p:
            return
        why = "已断开" if code in (0, 130) or p.stopping else f"连接结束（退出码 {code}）"
        self._broadcast(p.key, f"\r\n\x1b[2m[Principal] {why}。按回车重新连接。\x1b[0m\r\n".encode())
        self._broadcast(p.key, self._state(p.key))

    def _broadcast(self, rid: str, data: bytes | dict):
        for q in list(self.clients.get(rid, ())):
            try:
                q.put_nowait(data)
            except asyncio.QueueFull:
                pass

    async def attach(self, rid: str, sock):
        """One 直连 tab: opening it connects; output out, keystrokes, size, 断开 and 重新连接 in."""
        q: asyncio.Queue = asyncio.Queue(maxsize=5000)
        self.clients.setdefault(rid, set()).add(q)
        if (p := self.live.get(rid)) is not None:
            await sock.send_bytes(p.replay())
            await sock.send_text(json.dumps({"type": "size", "cols": p.cols, "rows": p.rows}))
        if p and p.alive:
            await sock.send_text(json.dumps(self._state(rid)))
        else:  # opening the tab is asking to be connected
            self.start(rid)

        async def pump():
            while True:
                item = await q.get()
                await (sock.send_bytes(item) if isinstance(item, bytes) else sock.send_text(json.dumps(item)))

        async def listen():
            while True:
                msg = await sock.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                try:
                    m = json.loads(msg.get("text") or "{}")
                except ValueError:
                    continue
                p = self.live.get(rid)
                if m.get("type") == "input":
                    data = ANSWERS.sub(b"", str(m.get("data", "")).encode())
                    if p and p.alive:
                        p.write(data)
                    elif b"\r" in data:
                        self.start(rid)
                elif m.get("type") == "resize" and p:
                    if not p.resize(m.get("cols", COLS), m.get("rows", ROWS)) and m.get("redraw") and p.alive:
                        p.resize(p.cols, p.rows - 1)  # same size: nudge it so a full-screen program redraws
                        await asyncio.sleep(0.08)
                        p.resize(p.cols, p.rows + 1)
                    self._broadcast(rid, {"type": "size", "cols": p.cols, "rows": p.rows})
                elif m.get("type") == "stop" and p and p.alive:
                    self.hang_up(p)
                elif m.get("type") == "start":
                    self.start(rid)

        tasks = [asyncio.create_task(pump()), asyncio.create_task(listen())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            pass
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.clients.get(rid, set()).discard(q)

    async def shutdown(self):
        for p in self.live.values():
            p.terminate(signal.SIGHUP)
