"""Claude Code adapter: `claude -p` with --session-id on the first turn and --resume afterwards."""

import json
import re
import shutil
from pathlib import Path

from core.agents.base import Adapter, TurnResult, clean_env, spawn
from core.config import BIN_DIR, DATA, ROOT

WRITE_TOOLS = "Bash,Read,Glob,Grep,WebFetch,WebSearch"
READ_TOOLS = "Read,Glob,Grep,WebFetch,WebSearch"


def session_file(cwd: str, session_id: str) -> Path:
    return Path.home() / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd) / f"{session_id}.jsonl"


def hook_settings() -> str:
    """Settings file that routes every Bash call through the guard (dangerous ones need approval)."""
    path = DATA / "claude_guard_settings.json"
    guard = ROOT / "core/hooks/guard.py"
    settings = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": f"/usr/bin/python3 {guard}", "timeout": 900}]}]}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2))
    return str(path)


class ClaudeAdapter(Adapter):
    provider = "claude"

    def __init__(self):
        self.exe = shutil.which("claude") or str(Path.home() / ".local/bin/claude")

    def build_cmd(self, spec: dict) -> list[str]:
        read_only = spec.get("permission") == "read"
        cmd = [self.exe, "-p", "--output-format", "stream-json", "--verbose",
               "--model", spec["model"], "--effort", spec["effort"],
               "--permission-mode", "plan" if read_only else "acceptEdits",
               "--allowedTools", READ_TOOLS if read_only else WRITE_TOOLS,
               "--settings", hook_settings()]
        for d in spec.get("add_dirs", []):
            cmd += ["--add-dir", d]
        sid = spec["session_id"]
        if session_file(spec["cwd"], sid).exists():
            cmd += ["--resume", sid]
        else:
            cmd += ["--session-id", sid]
        return cmd

    async def run_turn(self, spec, prompt, on_event, on_proc) -> TurnResult:
        env = clean_env({"LAB_SESSION_KEY": spec["key"],
                         "PATH": f"{BIN_DIR}:{clean_env().get('PATH', '')}"})
        proc = await spawn(self.build_cmd(spec), spec["cwd"], env, stdin_text=prompt)
        on_proc(proc)
        result, texts, usage = None, [], None
        async for raw in proc.stdout:
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            on_event(ev)
            t = ev.get("type")
            if t == "assistant":
                texts += [c.get("text", "") for c in ev.get("message", {}).get("content", [])
                          if c.get("type") == "text"]
            elif t == "rate_limit_event":
                usage = ev.get("rate_limit_info")
            elif t == "result":
                result = ev
        stderr = (await proc.stderr.read()).decode(errors="replace")[-2000:]
        await proc.wait()

        if result and not result.get("is_error"):
            return TurnResult(True, result.get("result") or "\n\n".join(t for t in texts if t),
                              result.get("session_id"), usage=usage,
                              extra={"cost_usd": result.get("total_cost_usd"),
                                     "duration_ms": result.get("duration_ms")})
        err = (result or {}).get("result") or stderr.strip() or f"claude 退出码 {proc.returncode}"
        return TurnResult(False, "", spec["session_id"], error=err, usage=usage)
