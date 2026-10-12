"""Codex adapter: `codex exec` for the first turn, `codex exec resume <thread>` afterwards.

Codex names the thread only after the first turn (thread.started), so the manager renames the session then.
Read-only roles run in the read-only sandbox; workers may write inside the lab folder only.
"""

import json
import shutil
from pathlib import Path

from core.agents.base import Adapter, TurnResult, clean_env, session_title, spawn
from core.config import BIN_DIR


class CodexAdapter(Adapter):
    provider = "codex"

    def __init__(self):
        self.exe = shutil.which("codex") or str(Path.home() / ".local/bin/codex")

    def list_sessions(self, cwd: str, limit: int = 30) -> list[dict]:
        home = Path.home() / ".codex"
        names = {}
        try:
            for line in (home / "session_index.jsonl").read_text(encoding="utf-8").splitlines():
                d = json.loads(line)
                names[d.get("id")] = d.get("thread_name")
        except (OSError, json.JSONDecodeError):
            pass
        files = sorted((home / "sessions").glob("*/*/*/rollout-*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
        out = []
        for f in files[:400]:  # the first line names the thread and its working folder
            try:
                meta = json.loads(f.open(encoding="utf-8").readline()).get("payload") or {}
            except (OSError, json.JSONDecodeError):
                continue
            # skip Codex's own helper threads (guardian reviews, sub-agents): they have a parent thread
            if meta.get("cwd") == cwd and meta.get("id") and not meta.get("parent_thread_id") \
                    and meta.get("thread_source", "user") == "user":
                title = names.get(meta["id"]) or _first_user_text(f)
                out.append({"id": meta["id"], "title": title, "updated": f.stat().st_mtime})
                if len(out) >= limit:
                    break
        return out

    def build_cmd(self, spec: dict) -> list[str]:
        sandbox = "read-only" if spec.get("permission") == "read" else "workspace-write"
        opts = ["--json", "--skip-git-repo-check", "-m", spec["model"],
                "-c", f'model_reasoning_effort="{spec["effort"]}"',
                "-c", f'sandbox_mode="{sandbox}"',
                "-c", 'approval_policy="never"']  # nobody can answer an approval prompt in exec mode
        if spec.get("started"):
            return [self.exe, "exec", "resume", spec["session_id"], *opts, "-"]
        return [self.exe, "exec", *opts, "-"]

    async def run_turn(self, spec, prompt, on_event, on_proc) -> TurnResult:
        env = clean_env({"LAB_SESSION_KEY": spec["key"], "LAB_CALL_CHAIN": ",".join(spec.get("call_chain", ())),
                         "PATH": f"{BIN_DIR}:{clean_env().get('PATH', '')}"})
        proc = await spawn(self.build_cmd(spec), spec["cwd"], env, stdin_text=prompt)
        on_proc(proc)
        thread, messages, error, done, actions = None, [], None, False, []
        async for raw in proc.stdout:
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            on_event(ev)
            t = ev.get("type")
            if t == "thread.started":
                thread = ev.get("thread_id")
            elif t == "item.completed" and (ev.get("item") or {}).get("type") == "agent_message":
                messages.append(ev["item"].get("text", ""))
            elif t == "item.completed" and (ev.get("item") or {}).get("type") == "command_execution":
                it = ev["item"]
                actions.append({"text": f"运行：{(it.get('command') or '')[:300]}", "ok": it.get("exit_code") == 0})
            elif t == "item.completed" and (ev.get("item") or {}).get("type") == "file_change":
                for ch in ev["item"].get("changes") or []:
                    actions.append({"text": f"修改：{ch.get('path', '')}", "ok": True})
            elif t == "turn.completed":
                done = True
            elif t in ("turn.failed", "error"):
                error = (ev.get("error") or {}).get("message") or ev.get("message") or "Codex 出错"
        stderr = (await proc.stderr.read()).decode(errors="replace")[-2000:]
        await proc.wait()
        record = {"texts": [m for m in messages if m.strip()], "actions": actions, "progressed": bool(messages or actions)}
        if done and messages:
            return TurnResult(True, messages[-1], thread, extra=record)  # earlier agent messages are progress notes
        return TurnResult(False, "", thread, error=_short(error) or stderr.strip() or f"codex 退出码 {proc.returncode}",
                          extra=record)


def _first_user_text(path: Path) -> str:
    """Exec-mode threads have no name; use the first real prompt (skipping injected <context> blocks)."""
    try:
        with path.open(encoding="utf-8") as f:
            for i, line in enumerate(f):
                if i > 60:
                    break
                p = json.loads(line).get("payload") or {}
                if p.get("type") == "message" and p.get("role") == "user":
                    for c in p.get("content") or []:
                        text = (c.get("text") or "").strip()
                        if c.get("type") in ("input_text", "text") and text and not text.startswith("<") \
                                and (title := session_title(text)):
                            return title
    except (OSError, json.JSONDecodeError):
        pass
    return "（无标题）"


def _short(err: str | None) -> str | None:
    """Codex wraps API errors as JSON strings; surface the human message."""
    if not err:
        return None
    try:
        return json.loads(err).get("error", {}).get("message") or err
    except (json.JSONDecodeError, AttributeError):
        return err
