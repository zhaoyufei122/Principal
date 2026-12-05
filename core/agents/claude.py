"""Claude Code adapter: `claude -p` with --session-id on the first turn and --resume afterwards."""

import json
import re
import shutil
import time
from pathlib import Path

from core import sandbox
from core.agents.base import Adapter, TurnResult, clean_env, session_title, spawn
from core.config import BIN_DIR, DATA, ROOT

WRITE_TOOLS = "Bash,Monitor,Read,Glob,Grep,WebFetch,WebSearch"  # Monitor: a shell command watched in the background
READ_TOOLS = "Read,Glob,Grep,WebFetch,WebSearch"


def session_file(cwd: str, session_id: str) -> Path:
    return Path.home() / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd) / f"{session_id}.jsonl"


_MESSAGE = re.compile(rb'"type"\s*:\s*"(?:user|assistant)"')  # however the JSON is spaced


def has_conversation(path: Path) -> bool:
    """Interactive Claude Code writes a title into a new session's file before any message; only a file with
    messages can be resumed ("No conversation found" otherwise)."""
    try:
        with path.open("rb") as f:
            return any(_MESSAGE.search(line) for line in f)
    except OSError:
        return False


def hook_settings() -> str:
    """Settings file that routes every shell command (Bash, and Monitor's watcher) through the guard (dangerous ones
    need approval)."""
    path = DATA / "claude_guard_settings.json"
    guard = ROOT / "core/hooks/guard.py"
    settings = {"hooks": {"PreToolUse": [{"matcher": "Bash|Monitor", "hooks": [
        {"type": "command", "command": f"/usr/bin/python3 {guard}", "timeout": 900}]}]}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2))
    return str(path)


def _first_user_text(path: Path) -> str:
    """Claude Code's own AI title if it wrote one early on, else the first real prompt."""
    first = None
    try:
        with path.open(encoding="utf-8") as f:
            for i, line in enumerate(f):
                if i > 400:
                    break
                d = json.loads(line)
                if d.get("type") == "ai-title" and d.get("aiTitle"):
                    return d["aiTitle"][:80]
                if first:
                    continue
                if d.get("type") != "user":
                    continue
                c = (d.get("message") or {}).get("content")
                text = c if isinstance(c, str) else next((x.get("text") for x in c or [] if x.get("type") == "text"), None)
                if text and not text.startswith("<") and (title := session_title(text)):  # skip wrappers
                    first = title
    except (OSError, json.JSONDecodeError):
        pass
    return first or "（无标题）"


def _action(block: dict) -> dict | None:
    """What a tool call changed or ran, for the record handed to whoever asked (reads are left out)."""
    name, i = block.get("name", ""), block.get("input") or {}
    if name == "Bash":
        return {"text": f"运行：{i.get('command', '')[:300]}", "ok": None}
    if name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        return {"text": f"修改：{i.get('file_path') or i.get('notebook_path', '')}", "ok": None}
    return None


def record_event(ev: dict, texts: list[str], actions: dict) -> None:
    """Fold one event (stream-json, or a session-file line: same shape) into the turn's record for the asker."""
    t = ev.get("type")
    if t == "assistant":
        for c in (ev.get("message") or {}).get("content") or []:
            if c.get("type") == "text" and c.get("text", "").strip():
                texts.append(c["text"])
            elif c.get("type") == "tool_use" and (a := _action(c)):
                actions[c.get("id")] = a
    elif t == "user" and isinstance((ev.get("message") or {}).get("content"), list):
        for c in ev["message"]["content"]:
            if c.get("type") == "tool_result" and c.get("tool_use_id") in actions:
                actions[c["tool_use_id"]]["ok"] = not c.get("is_error")


class ClaudeAdapter(Adapter):
    provider = "claude"

    def __init__(self):
        self.exe = shutil.which("claude") or str(Path.home() / ".local/bin/claude")

    def list_sessions(self, cwd: str, limit: int = 30) -> list[dict]:
        folder = session_file(cwd, "x").parent
        files = sorted(folder.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:limit]
        return [{"id": f.stem, "title": _first_user_text(f), "updated": f.stat().st_mtime} for f in files]

    def build_cmd(self, spec: dict, interactive: bool = False, settings: str | None = None) -> list[str]:
        """`claude -p` for one turn, or (interactive) the always-on terminal of core/console.py."""
        read_only = spec.get("permission") == "read"
        cmd = [self.exe] if interactive else [
            self.exe, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages"]
        cmd += ["--model", spec["model"], "--effort", spec["effort"],
                "--permission-mode", "plan" if read_only else "acceptEdits",
                "--allowedTools", READ_TOOLS if read_only else WRITE_TOOLS,
                "--settings", settings or hook_settings()]
        for d in spec.get("add_dirs", []):
            cmd += ["--add-dir", d]
        sid = spec["session_id"]
        path = session_file(spec["cwd"], sid)
        if has_conversation(path):
            cmd += ["--resume", sid]
        else:
            if path.exists() and path.stat().st_size < 65536:  # a title-only stub (a session that never got a
                # message): its id would count as "already in use". Set aside, never deleted: should this check
                # ever misjudge a file, the conversation in it is still there.
                path.replace(path.with_name(f"{path.name}.{int(time.time())}.stub"))
            cmd += ["--session-id", sid]
        return cmd

    def extra_env(self, spec: dict) -> dict:
        """Environment that points Claude Code at another model service (see DeepSeekAdapter)."""
        return {}

    async def run_turn(self, spec, prompt, on_event, on_proc) -> TurnResult:
        env = clean_env({"LAB_SESSION_KEY": spec["key"], "LAB_CALL_CHAIN": ",".join(spec.get("call_chain", ())),
                         "PATH": f"{BIN_DIR}:{clean_env().get('PATH', '')}", **self.extra_env(spec)})
        proc = await spawn(sandbox.wrap(self.build_cmd(spec), spec), spec["cwd"], env, stdin_text=prompt)
        on_proc(proc)
        result, texts, usage, actions = None, [], None, {}
        async for raw in proc.stdout:
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            on_event(ev)
            record_event(ev, texts, actions)
            t = ev.get("type")
            if t == "rate_limit_event":
                usage = ev.get("rate_limit_info")
            elif t == "result":
                result = ev
        stderr = (await proc.stderr.read()).decode(errors="replace")[-2000:]
        await proc.wait()

        record = {"texts": texts, "actions": list(actions.values()), "progressed": bool(texts or actions)}
        if result and not result.get("is_error"):
            return TurnResult(True, result.get("result") or "\n\n".join(texts), result.get("session_id"), usage=usage,
                              extra={"cost_usd": result.get("total_cost_usd"),
                                     "duration_ms": result.get("duration_ms"), **record})
        err = (result or {}).get("result") or stderr.strip() or f"claude 退出码 {proc.returncode}"
        return TurnResult(False, "", spec["session_id"], error=err, usage=usage, extra=record)
