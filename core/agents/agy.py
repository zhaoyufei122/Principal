"""Antigravity CLI (agy) adapter: Gemini models, plus the Claude and GPT models agy offers.

Each role keeps one agy process running (`agy -p= --input-format stream-json --output-format stream-json`):
a message goes in as one line on stdin, the turn ends with a "result" event. Starting agy costs about 5 seconds
before the model is even asked, so a fresh process per message made every reply ~3x slower. The process is
started again (with `--conversation <id>`, so the context is kept) after a change of model, effort or session,
after a stop, and after half an hour unused.

agy's print mode cannot ask for permission and does not run hooks, so it runs with --dangerously-skip-permissions
and every dangerous command goes through the command gate on PATH. Its stream has no thinking, so only the reply
text and tool steps are shown.
"""

import asyncio
import json
import shutil
import time
from pathlib import Path

from core.agents.base import Adapter, TurnResult, clean_env, die_with_parent
from core.config import BIN_DIR, DATA

GATE_DIR = DATA / "gate"
IDLE_LIMIT = 1800  # seconds an unused process is kept


def tool_summary(name: str, params: dict) -> tuple[str, str]:
    """(one-line summary, input shown when unfolded) for an agy tool step."""
    p = params or {}
    if name == "run_command":
        cmd = p.get("CommandLine", "")
        return f"运行：{cmd[:200]}", cmd
    path = p.get("AbsolutePath") or p.get("TargetFile") or p.get("FilePath") or p.get("Path") or ""
    base = Path(path).name if path else ""
    if name in ("view_file", "view_file_outline", "read_file"):
        return f"读取：{base}", path
    if name.startswith(("write_to_file", "replace_file_content", "multi_replace", "edit")):
        return f"修改：{base}", path
    if name in ("grep_search", "find_by_name", "codebase_search", "list_dir"):
        q = p.get("Query") or p.get("Pattern") or p.get("SearchPath") or p.get("DirectoryPath") or ""
        return f"搜索：{q}", json.dumps(p, ensure_ascii=False, indent=1)
    if name.startswith("search_web") or name == "read_url_content":
        return f"搜索网页：{p.get('query') or p.get('Url') or ''}", json.dumps(p, ensure_ascii=False, indent=1)
    return f"使用 {name}", json.dumps(p, ensure_ascii=False, indent=1)


class _Warm:
    """A running agy process of one role, and what it was started with."""

    def __init__(self, proc, sig: tuple, conv: str | None):
        self.proc, self.sig, self.conv, self.used = proc, sig, conv, time.time()


class AgyAdapter(Adapter):
    provider = "agy"

    def __init__(self):
        self.exe = shutil.which("agy") or str(Path.home() / ".local/bin/agy")
        self.warm: dict[str, _Warm] = {}

    def build_cmd(self, spec: dict) -> list[str]:
        cmd = [self.exe, "--output-format", "stream-json", "--input-format", "stream-json",
               "--dangerously-skip-permissions", "--model", f"{spec['model']}-{spec['effort']}"]
        if spec.get("permission") == "read":
            cmd += ["--mode", "plan"]
        if spec.get("started"):
            cmd += ["--conversation", spec["session_id"]]
        return cmd + ["-p="]  # messages arrive on stdin

    @staticmethod
    def _sig(spec: dict) -> tuple:
        return spec["model"], spec["effort"], spec.get("permission"), spec["cwd"]

    def _reap(self):
        for key, w in list(self.warm.items()):
            if w.proc.returncode is not None or time.time() - w.used > IDLE_LIMIT:
                if w.proc.returncode is None:
                    w.proc.kill()
                del self.warm[key]

    async def _process(self, spec: dict):
        """The role's running agy, started (or restarted) when needed."""
        self._reap()
        key = spec["key"]
        w = self.warm.get(key)
        same_session = w and (not spec.get("started") or spec["session_id"] == w.conv)
        if w and w.proc.returncode is None and w.sig == self._sig(spec) and same_session:
            return w
        if w and w.proc.returncode is None:
            w.proc.kill()
        path = clean_env().get("PATH", "")
        env = clean_env({"LAB_SESSION_KEY": key, "PATH": f"{GATE_DIR}:{BIN_DIR}:{path}"})
        env.pop("LAB_CALL_CHAIN", None)  # one process serves many turns: core knows who waits on whom
        proc = await asyncio.create_subprocess_exec(
            *self.build_cmd(spec), cwd=spec["cwd"], env=env, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, limit=16 * 1024 * 1024,
            preexec_fn=die_with_parent)
        w = self.warm[key] = _Warm(proc, self._sig(spec), spec["session_id"] if spec.get("started") else None)
        return w

    async def run_turn(self, spec, prompt, on_event, on_proc) -> TurnResult:
        w = await self._process(spec)
        proc = w.proc
        on_proc(proc)  # stopping a turn ends the process; the next message starts it again
        try:
            proc.stdin.write((json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n").encode())
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            self.warm.pop(spec["key"], None)
            return TurnResult(False, "", spec["session_id"], error="agy 进程已经退出，下一条消息会重新启动它。")
        conv, result, steps, texts, noise = w.conv, None, {}, {}, []
        while result is None:
            raw = await proc.stdout.readline()
            if not raw:  # the process ended mid-turn (stopped, or it crashed)
                break
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                noise = (noise + [raw.decode(errors="replace").strip()])[-10:]
                continue
            on_event(ev)
            kind = ev.get("event")
            body = ev.get(kind) or {}
            if kind == "init":
                conv = body.get("conversation_id") or ev.get("conversation_id") or conv
            elif kind == "step_update" and body.get("step_type") == "agent_response" and body.get("text_delta"):
                texts[body.get("step_index")] = texts.get(body.get("step_index"), "") + body["text_delta"]
            elif kind == "step_update" and body.get("step_type") == "tool":
                info = body.get("tool_info") or {}
                text, shown = tool_summary(info.get("name", body.get("tool_name", "")), info.get("parameters"))
                row = steps.setdefault(body.get("step_index"), {"role": "tool", "text": text, "detail": {"input": shown}})
                if body.get("state") == "DONE":
                    row["detail"]["output"] = str(info.get("output", ""))[:8000]
                    row["detail"]["ok"] = not info.get("error")
            elif kind == "result":
                result = body
        conv = conv or (result or {}).get("conversation_id")
        w.conv, w.used = conv, time.time()
        if result is None:
            self.warm.pop(spec["key"], None)
        # agy keeps no history file the APP can read: the steps go into Principal's own transcript
        ordered = [steps[k] for k in sorted(steps)]
        extra = {"steps": ordered, "texts": [texts[k] for k in sorted(texts) if texts[k].strip()],
                 "actions": [{"text": s["text"], "ok": s["detail"].get("ok")} for s in ordered
                             if s["text"].startswith(("运行：", "修改："))],
                 "progressed": bool(steps or texts)}
        if result and result.get("status") == "SUCCESS":
            return TurnResult(True, (result.get("response") or "").strip() or "（这一轮没有文字回复）", conv, extra=extra)
        err = (result or {}).get("error") or "\n".join(noise).strip() or f"agy 退出码 {proc.returncode}"
        if result and result.get("denied_actions"):
            err += "（agy 拒绝了需要权限的操作）"
        return TurnResult(False, "", conv, error=err, extra=extra)
