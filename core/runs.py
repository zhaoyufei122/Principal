"""Long jobs (`lab run`): training, evaluation, data processing, run apart from any agent turn.

A command started with `lab run` lives in a process session of its own, so it keeps going when the agent's turn
ends, the network drops, the agent errs, or the APP is closed. Each run has a folder <lab>/.lab/runs/<n>/:
    run.json     the command, who started it, status
    output.log   everything it printed
    exit_code    written when it ends
When a run ends, the role that started it gets a new message with the exit code and the end of the log.
Commands that match a danger rule (torchrun, lerobot-train, rm, ...) need your approval first: core checks the
command itself, whatever the agent's CLI did or did not check.
"""

import asyncio
import json
import logging
import os
import signal
import subprocess
import time
from pathlib import Path

from core import sandbox
from core.agents.base import clean_env
from core.config import read_json, write_json
from core.hooks.guard import matches
from core.labs import LabError

log = logging.getLogger("runs")

TAIL_LINES = 40
STOP_GRACE = 15  # seconds between SIGTERM and SIGKILL
STATUS_WORD = {"running": "运行中", "done": "完成", "failed": "失败", "stopped": "已停止", "lost": "状态不明"}


def _start_ticks(pid: int) -> str | None:
    """When a process started (clock ticks since boot): tells a live run from a new process that reused its pid."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def tail(path: Path, lines: int) -> str:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 200_000))
            data = f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    data = data.replace("\r\n", "\n").rstrip("\n")
    # progress bars redraw one line with \r: keep only what is left on screen
    rows = [row.rsplit("\r", 1)[-1] for row in data.split("\n")]
    return "\n".join(rows[-lines:]).strip("\n")


def _duration(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60} 小时 {m % 60} 分" if m >= 60 else f"{m} 分 {int(seconds % 60)} 秒" if m else f"{int(seconds)} 秒"


class Runs:
    def __init__(self, bus, sessions, labs, approvals):
        self.bus = bus
        self.sessions = sessions
        self.labs = labs
        self.approvals = approvals
        self.procs: dict[tuple[str, int], subprocess.Popen] = {}  # runs started by this core (it must reap them)
        self.active: dict[tuple[str, int], dict] = {}             # running, possibly from before a restart
        labs.runs = self
        for lab in labs.labs.values():
            for run in self.listing(lab["id"]):
                if run["status"] == "running":
                    self.active[(lab["id"], run["id"])] = run

    # ---- storage ----
    def _dir(self, lab: dict) -> Path:
        return Path(lab["path"]) / ".lab/runs"

    def listing(self, lab_id: str) -> list[dict]:
        d = self._dir(self.labs.get(lab_id))
        runs = [read_json(p / "run.json", None) for p in d.iterdir() if p.is_dir()] if d.is_dir() else []
        return sorted((r for r in runs if r), key=lambda r: r["id"], reverse=True)

    def _save(self, lab: dict, run: dict):
        write_json(self._dir(lab) / str(run["id"]) / "run.json", run)
        self.bus.publish("lab_runs", lab=lab["id"], runs=self.listing(lab["id"]))

    def get(self, lab: dict, rid: int) -> dict:
        run = read_json(self._dir(lab) / str(rid) / "run.json", None)
        if not run:
            raise LabError(f"「{lab['name']}」没有运行 #{rid}")
        return run

    def log_tail(self, lab_id: str, rid: int, lines: int = 60) -> str:
        lab = self.labs.get(lab_id)
        self.get(lab, rid)
        return tail(self._dir(lab) / str(rid) / "output.log", max(1, min(lines, 2000)))

    def lab_of(self, caller: str) -> dict:
        lab, _ = self.labs._who(caller)
        if lab is None:
            raise LabError("lab run 只能在实验室里用")
        return lab

    def summary(self, caller: str) -> dict:
        lab = self.lab_of(caller)
        runs = self.listing(lab["id"])[:15]
        if not runs:
            return {"text": "这个实验室还没有运行过 lab run。"}
        word = STATUS_WORD
        rows = []
        for r in runs:
            took = _duration((r.get("finished") or time.time()) - r["started"])
            code = f"（退出码 {r['exit_code']}）" if r["status"] == "failed" else ""
            rows.append(f"#{r['id']} {word.get(r['status'], r['status'])}{code} · {r['name']} · {r['by_label']} · "
                        f"{time.strftime('%m-%d %H:%M', time.localtime(r['started']))} 开始 · 用时 {took}\n    {r['command'][:200]}")
        return {"text": "\n".join(rows)}

    # ---- start / stop ----
    async def start(self, caller: str, command: str, cwd: str, name: str) -> dict:
        lab, who = self.labs._who(caller)
        if lab is None:
            raise LabError("lab run 只能在实验室里用")
        command = command.strip()
        if not command:
            raise LabError('用法：lab run "<命令>" [--name 名字]')
        folder = Path(cwd or lab["path"])
        if not folder.is_dir():
            folder = Path(lab["path"])
        if hits := matches(command):
            ok, via = await self.approvals.request({
                "session_key": caller, "label": "、".join(hits), "command": command, "cwd": str(folder), "timeout": 600,
                "why": f"后台长任务（lab run）{('：' + name) if name else ''}"})
            if not ok:
                raise LabError("用户没有同意这次运行。" if via != "timeout" else "10 分钟内没人回应，没有运行。")
        d = self._dir(lab)
        d.mkdir(parents=True, exist_ok=True)
        rid = max((int(p.name) for p in d.iterdir() if p.name.isdigit()), default=0) + 1
        rd = d / str(rid)
        rd.mkdir()
        with open(rd / "output.log", "ab") as out:
            # the inner shell runs the command; the outer one writes its exit code, even after a restart of core
            # a read-only role's run cannot write its lab folder either (core/sandbox.py); the log, opened here, can
            inner = sandbox.wrap(["bash", "-c", command], self.sessions.specs.get(caller) or {}, cwd=str(folder), whoever=True)
            proc = subprocess.Popen(["bash", "-c", '"$@"; echo $? > "$0"', str(rd / "exit_code"), *inner],
                                    cwd=folder, env=clean_env(), stdin=subprocess.DEVNULL, stdout=out,
                                    stderr=subprocess.STDOUT, start_new_session=True)
        run = {"id": rid, "name": name.strip() or command.split()[0], "command": command, "cwd": str(folder),
               "by": caller, "by_label": who, "started": time.time(), "status": "running",
               "pid": proc.pid, "ticks": _start_ticks(proc.pid)}
        self.procs[(lab["id"], rid)] = proc
        self.active[(lab["id"], rid)] = run
        self._save(lab, run)
        self.labs.log(lab, {"kind": "run", "from": self.labs._title(caller), "run": rid, "text": command})
        log.info("%s: run #%s started (pid %s): %s", lab["id"], rid, proc.pid, command[:200])
        return {"run": rid, "text": f"运行 #{rid} 已在后台开始（进程 {proc.pid}），日志在 {rd / 'output.log'}。"
                                    f"它结束后，结果会作为新消息交回给你；`lab run-log {rid}` 看进度，`lab run-stop {rid}` 停止。"}

    def stop(self, lab_id: str, rid: int, by: str) -> dict:
        lab = self.labs.get(lab_id)
        run = self.get(lab, rid)
        if run["status"] == "running" and (lab_id, rid) in self.active:
            # it may have ended since the last look (every 3 s): then it ended by itself, and is recorded as such
            self._check(lab_id, rid, self.active[(lab_id, rid)])
            run = self.get(lab, rid)
        if run["status"] != "running":
            return {"text": f"运行 #{rid} 已经结束了（{STATUS_WORD.get(run['status'], run['status'])}）。"}
        run.update(stopping=True, stopped_by=by)
        self._save(lab, run)
        self.active[(lab_id, rid)] = run
        try:
            os.killpg(run["pid"], signal.SIGTERM)
        except ProcessLookupError:
            pass

        def force():
            if self.active.get((lab_id, rid)) is not None and _start_ticks(run["pid"]) == run.get("ticks"):
                try:
                    os.killpg(run["pid"], signal.SIGKILL)
                except ProcessLookupError:
                    pass
        asyncio.get_running_loop().call_later(STOP_GRACE, force)
        self.labs.log(lab, {"kind": "run_stop", "from": by, "run": rid, "text": run["command"]})
        return {"text": f"已让运行 #{rid} 停下（{STOP_GRACE} 秒内不退出就强制结束）。"}

    # ---- watching ----
    async def run_forever(self):
        while True:
            for (lab_id, rid), run in list(self.active.items()):
                try:
                    self._check(lab_id, rid, run)
                except Exception:
                    log.exception("checking run #%s of %s failed", rid, lab_id)
            await asyncio.sleep(3)

    def _check(self, lab_id: str, rid: int, run: dict):
        lab = self.labs.labs.get(lab_id)
        if lab is None:  # the lab was removed; its runs go on unwatched
            self.active.pop((lab_id, rid), None)
            return
        rd = self._dir(lab) / str(rid)
        proc = self.procs.get((lab_id, rid))
        if proc is not None:
            if proc.poll() is None:
                return
            code = proc.returncode
        elif _start_ticks(run["pid"]) == run.get("ticks") and run.get("ticks"):
            return  # still running, started before core restarted
        else:
            code = None
        try:
            code = int((rd / "exit_code").read_text().strip())
        except (OSError, ValueError):
            pass
        self._finish(lab, run, code)

    def _finish(self, lab: dict, run: dict, code: int | None):
        key = (lab["id"], run["id"])
        self.active.pop(key, None)
        self.procs.pop(key, None)
        status = "stopped" if run.get("stopping") else "done" if code == 0 else "lost" if code is None else "failed"
        run.update(status=status, exit_code=code, finished=time.time())
        run.pop("stopping", None)
        self._save(lab, run)
        took = _duration(run["finished"] - run["started"])
        word = {"done": "完成", "failed": f"失败（退出码 {code}）", "stopped": "已停止",
                "lost": "状态不明（进程不在了，也没留下退出码）"}[status]
        self.labs.log(lab, {"kind": "run_done", "run": run["id"], "ok": status == "done",
                            "text": f"{run['name']} · {word} · 用时 {took}"})
        log.info("%s: run #%s %s (exit %s)", lab["id"], run["id"], status, code)
        out = tail(self._dir(lab) / str(run["id"]) / "output.log", TAIL_LINES)
        if len(out) > 3000:
            out = "…" + out[-3000:]
        text = (f"运行 #{run['id']}（{run['name']}）{word}，用时 {took}。\n命令：{run['command']}\n"
                f"完整日志：{self._dir(lab) / str(run['id']) / 'output.log'}\n\n日志最后 {TAIL_LINES} 行：\n{out or '（没有输出）'}")
        if status == "stopped" and run.get("stopped_by") == self.labs._title(run["by"]):
            return  # it stopped its own run: nothing to tell it
        to = run["by"] if run["by"] in self.sessions.specs else f"lab:{lab['id']}:pi"
        if to in self.sessions.specs:
            self.sessions.submit(to, text, via="lab", label=f"运行 #{run['id']} {'完成' if status == 'done' else '结束'}")
